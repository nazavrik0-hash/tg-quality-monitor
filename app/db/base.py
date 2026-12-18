# -*- coding: utf-8 -*-
"""Подключение к PostgreSQL, сессии и инициализация схемы."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.models import Base

_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None


def create_db_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        future=True,
    )


def init_engine(settings: Optional[Settings] = None) -> Engine:
    """Создаёт (и запоминает) engine для работы с БД."""
    global _engine, _SessionLocal
    settings = settings or get_settings()
    _engine = create_db_engine(settings)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        return init_engine()
    return _engine


def get_session_factory() -> sessionmaker:
    if _SessionLocal is None:
        init_engine()
    return _SessionLocal  # type: ignore[return-value]


def get_session() -> Session:
    """Новая сессия SQLAlchemy (нужно закрывать вручную)."""
    return get_session_factory()()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Контекстный менеджер: сессия с commit/rollback и закрытием."""
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(engine: Optional[Engine] = None) -> None:
    """Создаёт все таблицы, если их ещё нет."""
    engine = engine or get_engine()
    Base.metadata.create_all(engine)


def drop_db(engine: Optional[Engine] = None) -> None:
    """Удаляет все таблицы (используется в тестах)."""
    engine = engine or get_engine()
    Base.metadata.drop_all(engine)


def check_connection(engine: Optional[Engine] = None) -> bool:
    """Проверяет доступность БД."""
    engine = engine or get_engine()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
