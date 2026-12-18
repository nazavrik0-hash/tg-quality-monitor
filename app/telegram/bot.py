# -*- coding: utf-8 -*-
"""Сборка Telegram-бота: Bot, Dispatcher, подключение роутеров."""
from __future__ import annotations

import logging
from typing import Optional

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode

from app.analysis.pipeline import QualityPipeline
from app.analysis.yandex_gpt import YandexGPTClient
from app.config import Settings, get_settings
from app.telegram.admin import AdminRouter
from app.telegram.collector import Collector

logger = logging.getLogger(__name__)


def create_pipeline(settings: Settings) -> QualityPipeline:
    return QualityPipeline(settings, YandexGPTClient(settings))


def create_bot(settings: Optional[Settings] = None) -> Bot:
    settings = settings or get_settings()
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN не задан в .env")
    session = None
    if settings.telegram_proxy:
        session = AiohttpSession(proxy=settings.telegram_proxy)
    return Bot(
        token=settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


def create_dispatcher(
    settings: Optional[Settings] = None,
    *,
    pipeline: Optional[QualityPipeline] = None,
) -> Dispatcher:
    """Создаёт Dispatcher с роутерами сборщика и администратора."""
    settings = settings or get_settings()
    if pipeline is None:
        pipeline = create_pipeline(settings)

    dispatcher = Dispatcher()
    collector = Collector(pipeline=pipeline, analyze=settings.analysis_enabled)

    def run_analyze(message_id: int) -> None:
        from app.db import repository
        from app.db.base import session_scope

        with session_scope() as session:
            message = repository.get_message(session, message_id)
            if message is not None:
                pipeline.analyze_message(session, message)

    admin = AdminRouter(settings, pipeline=pipeline, analyzer=run_analyze)
    dispatcher.include_router(admin.router)
    dispatcher.include_router(collector.router)
    return dispatcher


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
