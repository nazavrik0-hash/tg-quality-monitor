#!/usr/bin/env bash
# Остановка бота, запущенного через scripts/run_bot.sh
pkill -f "python -m app.main" 2>/dev/null && echo "Бот остановлен" || echo "Бот не запущен"
