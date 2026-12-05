import time

from .conftest import HISTORY_SIZE


def send(client, room, text="oi", user="ana", key=None):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(f"/rooms/{room}/messages", json={"user": user, "text": text}, headers=headers)


def messages(client, room, query=""):
    return client.get(f"/rooms/{room}/messages{query}").get_json()["messages"]


def test_create_and_list_rooms(client):
    created = client.post("/rooms", json={"name": "redes"})
    assert created.status_code == 201
    assert client.get("/rooms").get_json()["rooms"] == [created.get_json()]


def test_validation_and_unknown_room(client, room):
    assert client.post("/rooms", json={"name": "  "}).status_code == 400
    assert client.post(f"/rooms/{room}/messages", json={"user": "ana"}).status_code == 400
    assert send(client, "nao-existe").status_code == 404
    assert client.get("/rooms/nao-existe/messages").status_code == 404


def test_sequence_after_seq_and_limit(client, room):
    assert [send(client, room, t).get_json()["seq"] for t in "abc"] == [1, 2, 3]
    assert [m["text"] for m in messages(client, room, "?after_seq=1")] == ["b", "c"]
    assert [m["seq"] for m in messages(client, room, "?limit=2")] == [1, 2]
    assert client.get(f"/rooms/{room}/messages?after_seq=x").status_code == 400


def test_history_has_fixed_size(client, room):
    for i in range(HISTORY_SIZE + 3):
        send(client, room, str(i))
    assert [m["seq"] for m in messages(client, room)] == [4, 5, 6, 7, 8]


def test_idempotency(client, room):
    first = send(client, room, key="k1")
    again = send(client, room, key="k1")
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.get_json() == again.get_json()
    assert send(client, room, "outro corpo", key="k1").status_code == 422
    assert len(messages(client, room)) == 1


def test_idempotency_key_has_ttl(client, room, redis):
    send(client, room, key="k1")
    assert 0 < redis.ttl(f"room:{room}:idem:k1") <= 3600


def test_delete_is_tombstone(client, room):
    send(client, room, "a")
    send(client, room, "b")
    url = f"/rooms/{room}/messages/1"
    assert client.delete(url, json={"user": "bia"}).status_code == 403
    assert client.delete(url, json={"user": "ana"}).status_code == 200
    assert client.delete(url, json={"user": "ana"}).status_code == 200
    assert [(m["seq"], m["deleted"], m["text"]) for m in messages(client, room)] == [
        (1, True, ""), (2, False, "b")]
    assert client.delete(f"/rooms/{room}/messages/99", json={"user": "ana"}).status_code == 404


def test_send_publishes_once(client, room, redis):
    pubsub = redis.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(f"room:{room}:events")
    pubsub.get_message(timeout=1)
    send(client, room, key="k1")
    send(client, room, key="k1")
    received = [pubsub.get_message(timeout=0.5) for _ in range(3)]
    assert len([m for m in received if m]) == 1
    pubsub.close()


def test_presence(client, room):
    assert client.get(f"/rooms/{room}/presence").get_json() == {"users": []}
    assert client.post(f"/rooms/{room}/heartbeat", json={"user": "ana"}).status_code == 204
    assert client.get(f"/rooms/{room}/presence").get_json() == {"users": ["ana"]}
    assert client.post(f"/rooms/{room}/heartbeat", json={}).status_code == 400
    assert client.post("/rooms/x/heartbeat", json={"user": "ana"}).status_code == 404


def test_expired_user_is_removed_only_once(app, client, room):
    store = app.extensions["store"]
    client.post(f"/rooms/{room}/heartbeat", json={"user": "ana"})
    time.sleep(1.2)  # PRESENCE_TIMEOUT dos testes é 1 s
    pubsub = store.redis.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(store.channel(room))
    pubsub.get_message(timeout=1)
    store.expire_users()
    store.expire_users()
    received = [pubsub.get_message(timeout=0.5) for _ in range(3)]
    assert len([m for m in received if m]) == 1
    assert client.get(f"/rooms/{room}/presence").get_json() == {"users": []}
    pubsub.close()


def test_events_validation_and_web_page(client, room):
    assert client.get("/rooms/x/events").status_code == 404
    assert client.get(f"/rooms/{room}/events?after_seq=-1").status_code == 400
    page = client.get("/")
    assert page.status_code == 200 and b"Chat" in page.data
    page.close()
