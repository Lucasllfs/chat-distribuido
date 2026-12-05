"""Testes com duas réplicas reais apontando para o mesmo Redis."""
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

from .conftest import TEST_REDIS_URL
from .helpers import EventStream, start_replica

HISTORY = 200


@pytest.fixture
def replicas(redis):
    env = {"REDIS_URL": TEST_REDIS_URL, "HISTORY_SIZE": str(HISTORY),
           "PRESENCE_TIMEOUT": "2", "SWEEP_INTERVAL": "0.2", "KEEPALIVE_INTERVAL": "0.5"}
    started = [start_replica(f"replica-{i}", **env) for i in (1, 2)]
    yield [url for _, url in started]
    for process, _ in started:
        process.terminate()
    for process, _ in started:
        process.wait(timeout=20)


@pytest.fixture
def room(replicas):
    return requests.post(f"{replicas[0]}/rooms", json={"name": "sala"}).json()["id"]


@pytest.fixture
def listen(replicas, room):
    streams = []

    def open_stream(replica, query="", **kwargs):
        stream = EventStream(f"{replicas[replica]}/rooms/{room}/events{query}", **kwargs)
        stream.next("presence")  # estado inicial: a assinatura já está ativa
        streams.append(stream)
        return stream

    yield open_stream
    for stream in streams:
        stream.close()


def send(url, room, text, user="ana"):
    return requests.post(f"{url}/rooms/{room}/messages", json={"user": user, "text": text})


def test_message_and_delete_cross_replicas(replicas, room, listen):
    stream = listen(1)
    send(replicas[0], room, "olá")
    event = stream.next("message")
    assert (event["id"], event["data"]["text"]) == ("1", "olá")

    requests.delete(f"{replicas[0]}/rooms/{room}/messages/1", json={"user": "ana"})
    event = stream.next("delete")
    assert event["data"]["deleted"] and "id" not in event


def test_reconnect_replays_missed_messages_and_deletes(replicas, room):
    for text in ("a", "b", "c"):
        send(replicas[0], room, text)
    requests.delete(f"{replicas[0]}/rooms/{room}/messages/1", json={"user": "ana"})

    # Last-Event-ID prevalece sobre after_seq
    stream = EventStream(f"{replicas[1]}/rooms/{room}/events?after_seq=0",
                         headers={"Last-Event-ID": "2"})
    events = stream.drain(0.5)
    stream.close()
    assert [(e["event"], e["data"].get("seq")) for e in events] == [
        ("delete", 1), ("message", 3), ("presence", None)]


def test_presence_offline_is_notified_once(replicas, room, listen):
    stream = listen(1)
    url = f"{replicas[0]}/rooms/{room}"
    assert requests.post(f"{url}/heartbeat", json={"user": "bia"}).status_code == 204
    assert stream.next("presence")["data"] == {"user": "bia", "status": "online"}
    assert requests.get(f"{replicas[1]}/rooms/{room}/presence").json() == {"users": ["bia"]}

    assert stream.next("presence", timeout=6)["data"] == {"user": "bia", "status": "offline"}
    # as duas réplicas varrem a cada 0,2 s: não pode chegar um segundo "offline"
    assert [e for e in stream.drain(1.5) if e["event"] == "presence"] == []


def test_stream_ends_if_redis_subscription_drops(replicas, room, listen, redis):
    stream = listen(0)
    redis.execute_command("CLIENT", "KILL", "TYPE", "pubsub")
    # o servidor encerra o stream para forçar o cliente a reconectar com replay
    assert stream.closed.wait(8)


@pytest.mark.parametrize("total", [150, 600])  # abaixo e acima do limite do histórico
def test_load_across_replicas(replicas, room, listen, total):
    stream = listen(1)
    with ThreadPoolExecutor(max_workers=40) as pool:
        responses = list(pool.map(
            lambda i: send(replicas[i % 2], room, str(i)), range(total)))

    created = sorted(r.json()["seq"] for r in responses if r.status_code == 201)
    stored = requests.get(f"{replicas[0]}/rooms/{room}/messages").json()["messages"]
    kept = min(total, HISTORY)
    assert created == list(range(1, total + 1))  # sem lacunas nem duplicatas
    assert [m["seq"] for m in stored] == created[-kept:]
    # quem está ouvindo recebe tudo, em ordem
    assert [stream.next("message")["data"]["seq"] for _ in range(total)] == created
