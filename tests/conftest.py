# -*- coding: utf-8 -*-
"""Общие фикстуры тестов."""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.db.models import Base  # noqa: E402


@pytest.fixture()
def settings() -> Settings:
    """Настройки для тестов (без реальных секретов)."""
    return Settings(
        bot_token="test-token",
        admin_ids=[111],
        db_name="test_db",
        db_user="test",
        db_password="test",
        yandex_api_key="test-key",
        yandex_folder_id="test-folder",
        yandex_model="yandexgpt/latest",
        analysis_enabled=True,
        analysis_context_messages=3,
        analysis_max_concurrency=1,
        log_level="WARNING",
    )


@pytest.fixture()
def session():
    """Сессия SQLAlchemy на SQLite-в-памяти со всеми таблицами."""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    s = factory()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture()
def base_time() -> datetime:
    return datetime(2025, 12, 15, 10, 0, tzinfo=timezone.utc)


@pytest.fixture()
def make_message(session, base_time):
    """Фабрика сообщений: make_message(text=..., ...)."""
    from app.db import repository

    def _make(*, text="Привет, коллеги!", tg_chat_id=1001, tg_user_id=1,
              minutes=0, tg_message_id=None, username="user"):
        chat = repository.upsert_chat(session, tg_chat_id=tg_chat_id,
                                      title="Тестовый чат", chat_type="supergroup")
        user = repository.upsert_user(session, tg_id=tg_user_id, username=username,
                                      first_name="Иван", last_name="Иванов")
        msg = repository.add_message(
            session,
            chat=chat,
            user=user,
            tg_message_id=tg_message_id if tg_message_id is not None else int(minutes) + 1,
            text=text,
            message_date=base_time + timedelta(minutes=minutes),
        )
        session.commit()
        return msg

    return _make
