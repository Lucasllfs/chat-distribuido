"use strict";

const HEARTBEAT_MS = 10000;
const $ = (id) => document.getElementById(id);

let current = null; // sala aberta: { id, source, messages, online, lastSeq, user }
let pending = null; // envio não confirmado: reaproveita a mesma Idempotency-Key

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error || `erro ${response.status}`);
  return body;
}

function showError(error) {
  $("error").textContent = error ? error.message || error : "";
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text; // textContent evita injeção de HTML
  if (className) node.className = className;
  return node;
}

async function loadRooms() {
  const { rooms } = await request("/rooms");
  $("rooms").replaceChildren(...rooms.map((room) => {
    const button = element("button", `${room.name} (${room.id})`);
    if (current?.id === room.id) button.className = "active";
    button.onclick = () => join(room).catch(showError);
    const item = document.createElement("li");
    item.append(button);
    return item;
  }));
}

async function join(room) {
  const user = $("user").value.trim();
  if (!user) {
    $("user").focus();
    throw new Error("informe seu nome antes de entrar");
  }
  leave();
  showError("");
  current = { id: room.id, user, messages: new Map(), online: new Set(), lastSeq: 0 };
  $("title").textContent = `${room.name} — você é ${user}`;
  $("text").disabled = $("message-form").querySelector("button").disabled = false;
  connect(current);
  heartbeat();
  await loadRooms();
}

function leave() {
  current?.source.close();
  current = null;
  pending = null;
  $("messages").replaceChildren();
  $("online").replaceChildren();
}

function connect(room) {
  const source = new EventSource(`/rooms/${room.id}/events?after_seq=${room.lastSeq}`);
  room.source = source;

  source.onopen = () => { $("status").textContent = "conectado"; };

  source.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.seq <= room.lastSeq) return; // já recebida
    room.lastSeq = message.seq;
    room.messages.set(message.id, message);
    renderMessage(message);
  });

  source.addEventListener("delete", (event) => {
    const message = JSON.parse(event.data);
    if (!room.messages.has(message.id)) return;
    room.messages.set(message.id, message);
    renderMessage(message);
  });

  source.addEventListener("presence", (event) => {
    const data = JSON.parse(event.data);
    if (data.users) room.online = new Set(data.users);
    else if (data.status === "online") room.online.add(data.user);
    else room.online.delete(data.user);
    $("online").replaceChildren(...[...room.online].sort().map((u) => element("li", u)));
  });

  source.onerror = () => {
    $("status").textContent = "reconectando…";
    // o navegador reconecta sozinho, exceto se o servidor respondeu com erro
    if (source.readyState === EventSource.CLOSED) {
      setTimeout(() => { if (current === room) connect(room); }, 2000);
    }
  };
}

function renderMessage(message) {
  const item = document.createElement("li");
  item.id = `msg-${message.id}`;
  item.append(element("strong", `${message.user}: `));
  if (message.deleted) {
    item.append(element("span", "mensagem apagada", "deleted"));
  } else {
    item.append(element("span", message.text));
    if (message.user === current.user) {
      const button = element("button", "excluir");
      button.onclick = () => remove(message.id).catch(showError);
      item.append(button);
    }
  }
  const existing = $(item.id);
  if (existing) {
    existing.replaceWith(item);
  } else {
    $("messages").append(item);
    $("messages").scrollTop = $("messages").scrollHeight;
  }
}

async function send(text) {
  const room = current;
  if (pending?.text !== text) {
    pending = { text, key: `${Date.now()}-${Math.random().toString(36).slice(2)}` };
  }
  await request(`/rooms/${room.id}/messages`, {
    method: "POST",
    headers: { "Idempotency-Key": pending.key },
    body: JSON.stringify({ user: room.user, text }),
  });
  pending = null;
}

function remove(id) {
  return request(`/rooms/${current.id}/messages/${id}`, {
    method: "DELETE",
    body: JSON.stringify({ user: current.user }),
  });
}

function heartbeat() {
  if (!current) return;
  request(`/rooms/${current.id}/heartbeat`, {
    method: "POST",
    body: JSON.stringify({ user: current.user }),
  }).catch(showError);
}

$("room-form").onsubmit = async (event) => {
  event.preventDefault();
  try {
    await request("/rooms", { method: "POST", body: JSON.stringify({ name: $("room-name").value }) });
    $("room-name").value = "";
    await loadRooms();
  } catch (error) {
    showError(error);
  }
};

$("message-form").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text) return;
  try {
    await send(text);
    $("text").value = "";
    showError("");
  } catch (error) {
    showError(error); // o texto fica no campo: reenviar é seguro
  }
};

$("refresh").onclick = () => loadRooms().catch(showError);

// o temporizador roda em um Worker porque abas em segundo plano atrasam setInterval
const timer = new Worker(URL.createObjectURL(
  new Blob([`setInterval(() => postMessage(0), ${HEARTBEAT_MS})`], { type: "text/javascript" })));
timer.onmessage = heartbeat;

loadRooms().catch(showError);
