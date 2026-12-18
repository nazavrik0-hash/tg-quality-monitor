# -*- coding: utf-8 -*-
"""Сбор сообщений из Telegram-чатов: обработчики aiogram -> запись в БД."""
from __future__ import annotations

import asyncio
import logging
from datetime import timezone
from typing import Optional

from aiogram import F, Router
from aiogram.types import Message as TgMessage
from sqlalchemy import select

from app.analysis.pipeline import QualityPipeline
from app.db import repository
from app.db.base import session_scope
from app.db.models import Message as DbMessage

logger = logging.getLogger(__name__)

SUPPORTED_CHAT_TYPES = {"group", "supergroup"}


class Collector:
    """Слушает сообщения в групповых чатах и сохраняет их в PostgreSQL."""

    def __init__(self, *, pipeline: Optional[QualityPipeline] = None,
                 analyze: bool = True) -> None:
        self.router = Router(name="collector")
        self.pipeline = pipeline
        self.analyze = analyze
        self._semaphore: Optional[asyncio.Semaphore] = None
        if pipeline is not None:
            self._semaphore = asyncio.Semaphore(max(1, pipeline.settings.analysis_max_concurrency))
        self.router.message(F.chat.type.in_(SUPPORTED_CHAT_TYPES))(self.on_message)

    async def on_message(self, message: TgMessage) -> None:
        # не сохраняем сообщения от ботов (включая самого бота)
        if message.from_user is not None and message.from_user.is_bot:
            return
        text = message.text or message.caption
        if not text:
            return

        message_date = message.date
        if message_date.tzinfo is None:
            message_date = message_date.replace(tzinfo=timezone.utc)

        ids_to_analyze = []
        with session_scope() as session:
            chat = repository.upsert_chat(
                session,
                tg_chat_id=message.chat.id,
                title=message.chat.title,
                chat_type=message.chat.type,
            )
            user = None
            if message.from_user is not None:
                user = repository.upsert_user(
                    session,
                    tg_id=message.from_user.id,
                    username=message.from_user.username,
                    first_name=message.from_user.first_name,
                    last_name=message.from_user.last_name,
                    is_bot=message.from_user.is_bot,
                )
            reply_id = (
                message.reply_to_message.message_id
                if message.reply_to_message is not None else None
            )
            saved = repository.add_message(
                session,
                chat=chat,
                user=user,
                tg_message_id=message.message_id,
                text=text,
                message_date=message_date,
                reply_to_tg_message_id=reply_id,
            )
            # Время ответа: новое сообщение может быть ответом на предыдущее —
            # пересчитываем interaction для предыдущего сообщения чата
            prev = session.scalar(
                select(DbMessage)
                .where(DbMessage.chat_id == chat.id, DbMessage.id < saved.id)
                .order_by(DbMessage.id.desc())
                .limit(1)
            )
            repository.upsert_interaction(session, saved)
            if prev is not None:
                repository.upsert_interaction(session, prev)
                ids_to_analyze.append(prev.id)
            ids_to_analyze.append(saved.id)

        logger.info("Сохранено сообщение id=%s chat=%s", saved.id, message.chat.id)

        # анализ (LLM) выполняем в фоне, чтобы не блокировать обработку сообщений
        if self.analyze and self.pipeline is not None:
            for msg_id in ids_to_analyze:
                asyncio.create_task(self._analyze(msg_id))

    async def _analyze(self, message_id: int) -> None:
        assert self._semaphore is not None and self.pipeline is not None
        async with self._semaphore:
            await asyncio.to_thread(self._analyze_sync, message_id)

    def _analyze_sync(self, message_id: int) -> None:
        assert self.pipeline is not None
        try:
            with session_scope() as session:
                message = repository.get_message(session, message_id)
                if message is None:
                    return
                existing = repository.get_assessment(session, message.id)
                if existing is not None and existing.status == "done":
                    return
                self.pipeline.analyze_message(session, message)
        except Exception:  # noqa: BLE001
            logger.exception("Ошибка фонового анализа сообщения id=%s", message_id)
