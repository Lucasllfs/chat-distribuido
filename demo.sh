#!/usr/bin/env bash
# Demonstração do fluxo completo pela linha de comando.
#   ./demo.sh                                              # tudo em http://127.0.0.1:5001 e :5002
#                                                          # (local, Compose ou scripts/two-ports.sh)
#   BASE_URL=http://127.0.0.1:8080 BASE_URL2=http://127.0.0.1:8080 ./demo.sh   # cluster
set -euo pipefail

A=${BASE_URL:-http://127.0.0.1:5001}
B=${BASE_URL2:-http://127.0.0.1:5002}
TMP=$(mktemp -d)
PIDS=()
cleanup() {
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do kill "$pid" 2>/dev/null || true; done
  rm -rf "$TMP"
}
trap cleanup EXIT

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
fail() { echo "FALHOU: $*" >&2; exit 1; }

# espera um trecho aparecer em um arquivo: wait_for arquivo regex segundos
wait_for() {
  for _ in $(seq 1 $(($3 * 5))); do
    grep -Eq "$2" "$1" && return 0
    sleep 0.2
  done
  fail "não recebi '$2' em $(basename "$1")"
}

post() { curl -fsS -X POST "$1" -H 'Content-Type: application/json' "${@:3}" -d "$2"; }
instance() { grep -i '^x-instance:' "$1" | awk '{print $2}' | tr -d '\r'; }

step "1. Criar uma sala (em $A)"
ROOM=$(post "$A/rooms" '{"name":"demo"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "sala: $ROOM"

step "2. Abrir duas conexões SSE simultâneas"
curl -sSN -D "$TMP/h1" "$A/rooms/$ROOM/events" >"$TMP/sse1" & PIDS+=($!)
wait_for "$TMP/sse1" '^event: presence' 10
# o Service escolhe o Pod por conexão: reabre a segunda até cair em outra réplica
for attempt in $(seq 1 15); do
  : >"$TMP/h2"; : >"$TMP/sse2"
  curl -sSN -D "$TMP/h2" "$B/rooms/$ROOM/events" >"$TMP/sse2" & SSE2=$!
  wait_for "$TMP/sse2" '^event: presence' 10
  [ "$(instance "$TMP/h1")" != "$(instance "$TMP/h2")" ] && break
  [ "$attempt" = 15 ] && fail "as duas conexões caíram sempre na mesma réplica"
  kill "$SSE2" 2>/dev/null || true
  wait "$SSE2" 2>/dev/null || true
done
PIDS+=("$SSE2")
echo "conexão 1 atendida por: $(instance "$TMP/h1")"
echo "conexão 2 atendida por: $(instance "$TMP/h2")"

step "3. Enviar mensagens pela primeira (com Idempotency-Key)"
post "$A/rooms/$ROOM/messages" '{"user":"ana","text":"ola"}' -H "Idempotency-Key: demo-$ROOM"; echo
echo "repetindo a mesma requisição:"
post "$A/rooms/$ROOM/messages" '{"user":"ana","text":"ola"}' -H "Idempotency-Key: demo-$ROOM" \
  -w '\nHTTP %{http_code} (mesma mensagem, sem duplicar)\n'
post "$A/rooms/$ROOM/messages" '{"user":"ana","text":"segunda mensagem"}'; echo

step "4. Verificar o recebimento pela segunda conexão"
wait_for "$TMP/sse2" 'segunda mensagem' 10
grep -A1 '^event: message' "$TMP/sse2" | grep '^data:'

step "5. Excluir a mensagem 1"
curl -fsS -X DELETE "$A/rooms/$ROOM/messages/1" -H 'Content-Type: application/json' -d '{"user":"ana"}'; echo
wait_for "$TMP/sse2" '^event: delete' 10
echo "exclusão recebida pela segunda conexão"
echo "histórico:"; curl -fsS "$B/rooms/$ROOM/messages?after_seq=0"; echo

step "6. Heartbeats: ana continua ativa, bia envia só um"
post "$A/rooms/$ROOM/heartbeat" '{"user":"bia"}'
post "$A/rooms/$ROOM/heartbeat" '{"user":"ana"}'
(while true; do sleep 10; post "$A/rooms/$ROOM/heartbeat" '{"user":"ana"}'; done) & PIDS+=($!)
wait_for "$TMP/sse2" '"status": "online", "user": "bia"' 10
echo "online: $(curl -fsS "$B/rooms/$ROOM/presence")"

step "7. Aguardar o evento de usuário offline (cerca de 30 s)"
wait_for "$TMP/sse2" '"status": "offline", "user": "bia"' 45
grep '"offline"' "$TMP/sse2"
sleep 3
[ "$(grep -c '"offline"' "$TMP/sse2")" = 1 ] || fail "'offline' emitido mais de uma vez"
echo "online: $(curl -fsS "$B/rooms/$ROOM/presence")"

printf '\nDemonstração concluída com sucesso.\n'
