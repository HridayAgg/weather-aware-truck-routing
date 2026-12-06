#!/usr/bin/env bash
# Start (or restart) the dev server in the background; log to backend/.cache/dev.log.
cd "$(dirname "$0")/.." || exit 1
PORT="${1:-8000}"
pid=$(ss -ltnp 2>/dev/null | grep "127.0.0.1:${PORT} " | sed -n 's/.*pid=\([0-9]*\).*/\1/p')
[ -n "$pid" ] && kill "$pid" && sleep 1
mkdir -p .cache
nohup .venv/bin/python manage.py runserver "127.0.0.1:${PORT}" --noreload > .cache/dev.log 2>&1 &
