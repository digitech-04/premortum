#!/bin/sh
set -eu
umask 077
python -m premortem.cli migrate
python -m premortem.jobs &
worker=$!
python -m uvicorn premortem.app:app --host "${BIND_HOST:-127.0.0.1}" --port "${PORT:-8000}" --no-access-log --no-proxy-headers &
web=$!
cleanup() {
    kill "$worker" "$web" 2>/dev/null || true
    wait "$worker" "$web" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
while kill -0 "$web" 2>/dev/null && kill -0 "$worker" 2>/dev/null; do
    sleep 2
done
exit 1
