"""Varredura em segundo plano dos usuários sem heartbeat."""
import logging
import threading

from redis.exceptions import RedisError

log = logging.getLogger(__name__)


def start_sweeper(store, interval):
    stop = threading.Event()

    def run():
        while not stop.wait(interval):
            try:
                store.expire_users()
            except RedisError:
                log.warning("varredura de presença falhou: redis indisponível")

    threading.Thread(target=run, name="presence-sweeper", daemon=True).start()
    return stop
