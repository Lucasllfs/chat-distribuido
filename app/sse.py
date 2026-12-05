"""Stream Server-Sent Events de uma sala."""
import json
import logging

from redis.exceptions import RedisError

log = logging.getLogger(__name__)

RETRY_MS = 2000


def format_event(event, data, event_id=None):
    head = f"id: {event_id}\n" if event_id is not None else ""
    return f"{head}event: {event}\ndata: {json.dumps(data, sort_keys=True)}\n\n"


def room_stream(store, room_id, last_seq):
    """Envia o que o cliente perdeu e depois segue ao vivo.

    Só eventos `message` levam `id:` (a sequência). `delete` e `presence` não
    levam, para não fazer o Last-Event-ID andar para trás.
    """
    pubsub = store.redis.pubsub()
    try:
        # 1. assina ANTES de ler o histórico, para nada se perder no intervalo
        pubsub.subscribe(store.channel(room_id))
        confirmation = pubsub.get_message(timeout=5)
        if not confirmation or confirmation["type"] != "subscribe":
            return

        yield f"retry: {RETRY_MS}\n\n"

        # 2. replay: mensagens novas e exclusões de mensagens já recebidas
        seen_before = last_seq
        for message in store.history(room_id):
            if message["seq"] > last_seq:
                last_seq = message["seq"]
                yield format_event("message", message, last_seq)
            elif message["deleted"] and message["seq"] <= seen_before:
                yield format_event("delete", message)
        yield format_event("presence", {"users": store.online_users(room_id)})

        # 3. ao vivo
        while True:
            item = pubsub.get_message(timeout=store.config.keepalive_interval)
            if item is None:
                yield ": keepalive\n\n"
                continue
            if item["type"] == "subscribe":
                # a conexão com o Redis caiu e foi refeita: eventos podem ter
                # se perdido. Encerra para o cliente reconectar e fazer replay.
                return
            if item["type"] != "message":
                continue
            event = json.loads(item["data"])
            data = event["data"]
            if event["type"] == "message":
                if data["seq"] <= last_seq:
                    continue  # já veio no replay
                last_seq = data["seq"]
                yield format_event("message", data, last_seq)
            else:
                yield format_event(event["type"], data)
    except RedisError:
        log.warning("stream da sala %s encerrado: redis indisponível", room_id)
    finally:
        pubsub.close()
