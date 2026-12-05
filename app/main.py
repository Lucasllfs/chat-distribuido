"""Fábrica da aplicação."""
import os
import socket

from flask import Flask
from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from .config import Config
from .presence import start_sweeper
from .routes import api, error
from .store import Store


def create_app(config=None, sweeper=True):
    config = config or Config()
    app = Flask(__name__)
    redis = Redis.from_url(
        config.redis_url,
        decode_responses=True,
        socket_connect_timeout=2,
        socket_timeout=5,
        max_connections=2000,  # cada stream SSE usa uma conexão de Pub/Sub
        # sem repetição automática: reexecutar um envio poderia duplicar a mensagem.
        # Quem repete com segurança é o cliente, usando Idempotency-Key.
        retry=Retry(NoBackoff(), 0),
    )
    store = Store(redis, config)
    app.extensions["store"] = store
    app.register_blueprint(api)
    instance = os.getenv("INSTANCE_NAME") or socket.gethostname()

    @app.after_request
    def tag_instance(response):
        # mostra qual réplica atendeu: útil na demonstração
        response.headers["X-Instance"] = instance
        return response

    @app.errorhandler(RedisError)
    def redis_unavailable(_):
        return error(503, "redis indisponível")

    if sweeper:
        start_sweeper(store, config.sweep_interval)
    return app
