# -*- coding: utf-8 -*-
"""Точка входа: инициализация БД, бота и запуск long polling."""
from __future__ import annotations

import asyncio
import logging

from app.config import get_settings
from app.db.base import init_db, init_engine
from app.telegram.bot import create_bot, create_dispatcher, setup_logging

logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)

    # Подключение к PostgreSQL и создание таблиц (если их ещё нет)
    init_engine(settings)
    init_db()
    logger.info("БД готова: %s@%s:%s/%s", settings.db_user, settings.db_host,
                settings.db_port, settings.db_name)

    if not settings.telegram_configured:
        raise RuntimeError("BOT_TOKEN не задан в .env — заполните .env по примеру .env.example")
    if not settings.yandex_configured:
        logger.warning(
            "YANDEX_API_KEY / YANDEX_FOLDER_ID не заданы — анализ качества будет "
            "завершаться ошибкой (сообщения при этом сохраняются в БД)."
        )

    bot = create_bot(settings)
    dispatcher = create_dispatcher(settings)
    try:
        logger.info("Бот запущен, ожидаю сообщения…")
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
    except RuntimeError as exc:
        print(f"Ошибка запуска: {exc}")
