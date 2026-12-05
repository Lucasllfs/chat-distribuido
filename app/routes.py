"""Rotas HTTP."""
from flask import Blueprint, Response, current_app, jsonify, request

from .sse import room_stream

MAX_NAME = 50
MAX_TEXT = 2000
MAX_KEY = 128

api = Blueprint("api", __name__)


def error(status, message):
    return jsonify(error=message), status


def get_store():
    return current_app.extensions["store"]


def json_field(name, max_length):
    """Campo de texto do corpo JSON, ou None se ausente ou inválido."""
    body = request.get_json(silent=True)
    value = body.get(name) if isinstance(body, dict) else None
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        return None
    return value.strip()


def int_arg(value, default, minimum=0):
    """Converte parâmetro inteiro; levanta ValueError se inválido."""
    if value is None or value == "":
        return default
    number = int(value)
    if number < minimum:
        raise ValueError(value)
    return number


ROOM_NOT_FOUND = "sala não encontrada"


@api.get("/")
def index():
    return current_app.send_static_file("index.html")


@api.get("/healthz")
def liveness():
    return jsonify(status="ok")


@api.get("/readyz")
def readiness():
    get_store().redis.ping()
    return jsonify(status="ready")


@api.post("/rooms")
def create_room():
    name = json_field("name", MAX_NAME)
    if not name:
        return error(400, "campo 'name' obrigatório")
    return jsonify(get_store().create_room(name)), 201


@api.get("/rooms")
def list_rooms():
    return jsonify(rooms=get_store().list_rooms())


@api.post("/rooms/<room_id>/messages")
def send_message(room_id):
    user = json_field("user", MAX_NAME)
    text = json_field("text", MAX_TEXT)
    if not user or not text:
        return error(400, "campos 'user' e 'text' obrigatórios")
    key = request.headers.get("Idempotency-Key")
    if key and len(key) > MAX_KEY:
        return error(400, "Idempotency-Key muito longa")
    status, message = get_store().send_message(room_id, user, text, key)
    if status == "no_room":
        return error(404, ROOM_NOT_FOUND)
    if status == "conflict":
        return error(422, "Idempotency-Key já usada com outro corpo")
    # 201 só quando uma mensagem nova foi gravada; repetição devolve 200
    return jsonify(message), 201 if status == "created" else 200


@api.get("/rooms/<room_id>/messages")
def history(room_id):
    try:
        after_seq = int_arg(request.args.get("after_seq"), 0)
        limit = int_arg(request.args.get("limit"), None, minimum=1)
    except ValueError:
        return error(400, "after_seq ou limit inválido")
    if not get_store().room_exists(room_id):
        return error(404, ROOM_NOT_FOUND)
    return jsonify(messages=get_store().history(room_id, after_seq, limit))


@api.delete("/rooms/<room_id>/messages/<int:msg_id>")
def delete_message(room_id, msg_id):
    user = json_field("user", MAX_NAME)
    if not user:
        return error(400, "campo 'user' obrigatório")
    status, message = get_store().delete_message(room_id, msg_id, user)
    if status == "no_room":
        return error(404, ROOM_NOT_FOUND)
    if status == "no_message":
        return error(404, "mensagem não encontrada")
    if status == "forbidden":
        return error(403, "apenas o autor pode excluir a mensagem")
    return jsonify(message)


@api.post("/rooms/<room_id>/heartbeat")
def heartbeat(room_id):
    user = json_field("user", MAX_NAME)
    if not user:
        return error(400, "campo 'user' obrigatório")
    if get_store().heartbeat(room_id, user) == "no_room":
        return error(404, ROOM_NOT_FOUND)
    return "", 204


@api.get("/rooms/<room_id>/presence")
def presence(room_id):
    if not get_store().room_exists(room_id):
        return error(404, ROOM_NOT_FOUND)
    return jsonify(users=get_store().online_users(room_id))


@api.get("/rooms/<room_id>/events")
def events(room_id):
    # na reconexão o navegador envia Last-Event-ID, que prevalece sobre after_seq
    raw = request.headers.get("Last-Event-ID") or request.args.get("after_seq")
    try:
        last_seq = int_arg(raw, 0)
    except ValueError:
        return error(400, "after_seq ou Last-Event-ID inválido")
    store = get_store()
    if not store.room_exists(room_id):
        return error(404, ROOM_NOT_FOUND)
    return Response(
        room_stream(store, room_id, last_seq),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
