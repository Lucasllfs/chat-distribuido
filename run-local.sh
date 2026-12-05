#!/usr/bin/env bash
# Sobe duas cópias da aplicação (5001 e 5002) apontando para o mesmo Redis.
set -euo pipefail
cd "$(dirname "$0")"
redis-cli ping >/dev/null 2>&1 || redis-server --daemonize yes --save "" >/dev/null
trap 'kill 0' EXIT
PORT=5001 INSTANCE_NAME=copia-1 gunicorn -c gunicorn.conf.py &
PORT=5002 INSTANCE_NAME=copia-2 gunicorn -c gunicorn.conf.py &
wait
