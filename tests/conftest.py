import os

import pytest
from redis import Redis

from app.config import Config
from app.main import create_app

# banco 15 reservado para testes (é apagado a cada teste)
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15")
HISTORY_SIZE = 5


@pytest.fixture
def redis():
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    client.flushdb()
    yield client
    client.flushdb()


@pytest.fixture
def app(redis):
    config = Config(redis_url=TEST_REDIS_URL, history_size=HISTORY_SIZE, presence_timeout=1)
    return create_app(config, sweeper=False)


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def room(client):
    return client.post("/rooms", json={"name": "geral"}).get_json()["id"]
