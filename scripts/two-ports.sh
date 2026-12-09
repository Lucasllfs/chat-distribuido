#!/usr/bin/env bash
# Liga a porta 5001 a um Pod do chat e a 5002 a outro Pod, como no exemplo
# do enunciado: duas cópias em portas distintas, em Pods diferentes.
#   ./scripts/two-ports.sh        # inicia em segundo plano
#   ./scripts/two-ports.sh stop   # encerra
# Depois: ./demo.sh  (usa 5001 e 5002) ou abra as duas portas no navegador.
set -euo pipefail

PIDFILE=/tmp/chat-two-ports.pids
LOG=/tmp/chat-two-ports.log

stop() {
  [ -f "$PIDFILE" ] || return 0
  while read -r pid; do kill "$pid" 2>/dev/null || true; done <"$PIDFILE"
  rm -f "$PIDFILE"
}

if [ "${1:-}" = stop ]; then stop; echo "portas 5001 e 5002 liberadas"; exit 0; fi
stop

kubectl rollout status deploy/chat --timeout=180s >/dev/null
PODS=()
while read -r pod; do [ -n "$pod" ] && PODS+=("$pod"); done < <(
  kubectl get pods -l app=chat --field-selector=status.phase=Running \
    -o jsonpath='{range .items[*]}{.metadata.name}{"\n"}{end}' | head -n 2)
[ "${#PODS[@]}" -ge 2 ] || { echo "preciso de 2 Pods do chat rodando" >&2; exit 1; }

: >"$LOG"
port=5001
for pod in "${PODS[@]}"; do
  nohup kubectl port-forward "pod/$pod" "$port:5000" >>"$LOG" 2>&1 &
  echo $! >>"$PIDFILE"
  port=$((port + 1))
done

for port in 5001 5002; do
  curl -fsS --retry 30 --retry-delay 1 --retry-all-errors "http://127.0.0.1:$port/healthz" >/dev/null \
    || { cat "$LOG" >&2; exit 1; }
done
echo "http://127.0.0.1:5001 -> ${PODS[0]}"
echo "http://127.0.0.1:5002 -> ${PODS[1]}"
