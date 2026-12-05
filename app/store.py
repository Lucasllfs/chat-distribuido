"""Acesso ao Redis. Nenhum estado compartilhado fica na memória do Flask."""
import hashlib
import json
import secrets
import time

from . import scripts


class Store:
    def __init__(self, redis, config):
        self.redis = redis
        self.config = config
        self._send = redis.register_script(scripts.SEND_MESSAGE)
        self._delete = redis.register_script(scripts.DELETE_MESSAGE)
        self._heartbeat = redis.register_script(scripts.HEARTBEAT)
        self._online = redis.register_script(scripts.ONLINE_USERS)
        self._expire = redis.register_script(scripts.EXPIRE_USERS)

    @staticmethod
    def _key(room_id, suffix):
        return f"room:{room_id}:{suffix}"

    def channel(self, room_id):
        return self._key(room_id, "events")

    # salas

    def create_room(self, name):
        while True:
            room = {"id": secrets.token_hex(3), "name": name, "created_at": time.time()}
            # HSETNX só grava se o id ainda não existir
            if self.redis.hsetnx("rooms", room["id"], json.dumps(room)):
                return room

    def list_rooms(self):
        rooms = [json.loads(v) for v in self.redis.hvals("rooms")]
        return sorted(rooms, key=lambda r: r["created_at"])

    def room_exists(self, room_id):
        return self.redis.hexists("rooms", room_id)

    # mensagens

    def send_message(self, room_id, user, text, idempotency_key=None):
        """Retorna (status, mensagem)."""
        fingerprint = hashlib.sha256(json.dumps([user, text]).encode()).hexdigest()
        idem = self._key(room_id, f"idem:{idempotency_key}") if idempotency_key else ""
        result = self._send(
            keys=["rooms", self._key(room_id, "seq"), self._key(room_id, "messages"), idem],
            args=[room_id, user, text, time.time(), self.config.history_size,
                  self.channel(room_id), fingerprint, self.config.idempotency_ttl],
        )
        return self._parse(result)

    def delete_message(self, room_id, msg_id, user):
        """Retorna (status, mensagem)."""
        result = self._delete(
            keys=["rooms", self._key(room_id, "messages")],
            args=[room_id, msg_id, user, self.channel(room_id)],
        )
        return self._parse(result)

    @staticmethod
    def _parse(result):
        return result[0], json.loads(result[1]) if len(result) > 1 else None

    def history(self, room_id, after_seq=0, limit=None):
        values = self.redis.hvals(self._key(room_id, "messages"))
        messages = sorted((json.loads(v) for v in values), key=lambda m: m["seq"])
        messages = [m for m in messages if m["seq"] > after_seq]
        return messages[:limit] if limit else messages

    # presença

    def heartbeat(self, room_id, user):
        return self._heartbeat(
            keys=["rooms", self._key(room_id, "presence")],
            args=[room_id, user, self.channel(room_id)],
        )

    def online_users(self, room_id):
        users = self._online(keys=[self._key(room_id, "presence")],
                             args=[self.config.presence_timeout])
        return sorted(users)

    def expire_users(self):
        """Marca como offline quem passou do tempo limite, em todas as salas."""
        for room_id in self.redis.hkeys("rooms"):
            self._expire(keys=[self._key(room_id, "presence")],
                         args=[self.config.presence_timeout, self.channel(room_id)])
