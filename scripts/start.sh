#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python manage.py check_cloud
python manage.py migrate --noinput
python manage.py bootstrap_admin
if [ "${SEED_DEMO:-0}" = "1" ]; then python manage.py seed_demo; fi
python manage.py import_worker &
import_pid=$!
python manage.py forward_worker &
forward_pid=$!
gunicorn config.wsgi:application --bind "0.0.0.0:${PORT:-8000}" --workers 1 --threads 2 --timeout 120 --no-control-socket &
web_pid=$!
if [ "${TELEGRAM_CONFIGURE_BOT:-1}" = "1" ]; then
  python manage.py configure_telegram || echo 'Telegram setup incomplete; check the Telegram environment settings.'
fi
python manage.py configure_forward_bot || echo 'Forward bot setup incomplete; check its environment settings.'
trap 'kill "$import_pid" "$forward_pid" "$web_pid" 2>/dev/null || true' EXIT
trap 'exit 0' TERM INT
wait -n "$import_pid" "$forward_pid" "$web_pid"
