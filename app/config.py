# -*- coding: utf-8 -*-
"""Настройки приложения.

Все «секретные» данные (токен бота, ключ Yandex Cloud, пароль БД и т. п.)
передаются через файл .env в корне проекта и загружаются функцией
``load_dotenv()`` из библиотеки python-dotenv.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

# .env лежит в корне проекта (рядом с папкой app)
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "да"}


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def _get_int_list(name: str) -> List[int]:
    raw = os.getenv(name, "")
    result = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            result.append(int(part))
    return result


@dataclass(frozen=True)
class Settings:
    """Настройки, прочитанные из переменных окружения (.env)."""

    # --- Telegram ---
    bot_token: str = ""
    admin_ids: List[int] = field(default_factory=list)
    # Прокси для запросов к api.telegram.org (если Telegram заблокирован):
    # например, http://127.0.0.1:40000 или socks5://127.0.0.1:1080
    telegram_proxy: str = ""

    # --- PostgreSQL ---
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "tg_quality_db"
    db_user: str = "tg_quality"
    db_password: str = ""

    # --- Yandex Cloud AI Studio (Yandex GPT) ---
    yandex_api_key: str = ""
    yandex_folder_id: str = ""
    yandex_model: str = "yandexgpt/latest"
    yandex_api_url: str = "https://llm.api.cloud.yandex.net/v1/chat/completions"
    yandex_timeout: float = 60.0

    # --- Пайплайн анализа ---
    analysis_enabled: bool = True
    analysis_context_messages: int = 6
    analysis_max_concurrency: int = 2

    # --- Прочее ---
    log_level: str = "INFO"

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.db_user}:{self.db_password}"
            f"@{self.db_host}:{self.db_port}/{self.db_name}"
        )

    @property
    def yandex_model_uri(self) -> str:
        """URI модели для API: gpt://<folder_id>/yandexgpt/latest."""
        model = self.yandex_model
        if model.startswith("gpt://"):
            return model
        return f"gpt://{self.yandex_folder_id}/{model}"

    @property
    def yandex_configured(self) -> bool:
        return bool(self.yandex_api_key and self.yandex_folder_id)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.bot_token)


def get_settings() -> Settings:
    """Собирает настройки из окружения (.env)."""
    return Settings(
        bot_token=os.getenv("BOT_TOKEN", "").strip(),
        admin_ids=_get_int_list("ADMIN_IDS"),
        telegram_proxy=os.getenv("TELEGRAM_PROXY", "").strip(),
        db_host=os.getenv("DB_HOST", "localhost"),
        db_port=_get_int("DB_PORT", 5432),
        db_name=os.getenv("DB_NAME", "tg_quality_db"),
        db_user=os.getenv("DB_USER", "tg_quality"),
        db_password=os.getenv("DB_PASSWORD", ""),
        yandex_api_key=os.getenv("YANDEX_API_KEY", "").strip(),
        yandex_folder_id=os.getenv("YANDEX_FOLDER_ID", "").strip(),
        yandex_model=os.getenv("YANDEX_MODEL", "yandexgpt/latest").strip() or "yandexgpt/latest",
        yandex_api_url=os.getenv(
            "YANDEX_API_URL", "https://llm.api.cloud.yandex.net/v1/chat/completions"
        ).strip(),
        yandex_timeout=float(os.getenv("YANDEX_TIMEOUT", "60")),
        analysis_enabled=_get_bool("ANALYSIS_ENABLED", True),
        analysis_context_messages=_get_int("ANALYSIS_CONTEXT_MESSAGES", 6),
        analysis_max_concurrency=_get_int("ANALYSIS_MAX_CONCURRENCY", 2),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
