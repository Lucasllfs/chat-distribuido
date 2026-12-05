from concurrent.futures import ThreadPoolExecutor

from app.config import Config
from app.main import create_app

from .conftest import TEST_REDIS_URL


def make_app(history_size):
    return create_app(Config(redis_url=TEST_REDIS_URL, history_size=history_size), sweeper=False)


def test_parallel_sends_have_no_gaps_or_duplicates(redis):
    app = make_app(1000)
    room = app.test_client().post("/rooms", json={"name": "carga"}).get_json()["id"]

    def send(i):
        return app.test_client().post(
            f"/rooms/{room}/messages", json={"user": "u", "text": str(i)}).status_code

    with ThreadPoolExecutor(max_workers=32) as pool:
        statuses = list(pool.map(send, range(500)))

    stored = app.test_client().get(f"/rooms/{room}/messages").get_json()["messages"]
    assert statuses.count(201) == len(stored) == 500
    assert [m["seq"] for m in stored] == list(range(1, 501))


def test_parallel_retries_with_same_key_create_one_message(redis):
    app = make_app(100)
    room = app.test_client().post("/rooms", json={"name": "retry"}).get_json()["id"]

    def send(_):
        return app.test_client().post(
            f"/rooms/{room}/messages", json={"user": "u", "text": "x"},
            headers={"Idempotency-Key": "mesma"}).status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(send, range(50)))

    assert statuses.count(201) == 1 and statuses.count(200) == 49
