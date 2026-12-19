#!/usr/bin/env bash
# Запуск бота в фоне из WSL (для вызова из .bat).
# Останавливает старый процесс, запускает новый через setsid+nohup, ждёт старта и печатает лог.
cd "$(dirname "$0")/.." || exit 1
if [ -x venv/bin/python ]; then
  source venv/bin/activate
else
  echo "Нет venv" >&2; exit 1
fi
mkdir -p logs
pkill -f "python -m app.main" 2>/dev/null || true
sleep 1
setsid bash -c 'cd "'"$PWD"'" && source venv/bin/activate && exec nohup python -m app.main >> logs/bot.log 2>&1' < /dev/null &
sleep 8
echo "--- bot log ---"
tail -n 6 logs/bot.log
echo "--- process ---"
pgrep -af "python -m app.main" | head -2
