#!/bin/sh
# Новая временная БД для каждого показа. Рабочая БД остаётся нетронутой.
set -eu
cd "$(dirname "$0")/.."
unset TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID
case_dir=$(mktemp -d)
printf 'Данные показа: %s\nОткройте http://127.0.0.1:8765/\n' "$case_dir"
exec sh scripts/start.sh --db "$case_dir/demo.sqlite3"
