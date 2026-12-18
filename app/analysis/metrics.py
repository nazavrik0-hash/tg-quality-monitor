# -*- coding: utf-8 -*-
"""Локальные метрики качества, не требующие LLM (скорость ответа и т. п.)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


@dataclass(frozen=True)
class LocalMetrics:
    response_time_seconds: Optional[float]
    message_length: int
    word_count: int


def compute_local_metrics(
    text: Optional[str],
    message_date: Optional[datetime],
    reply_date: Optional[datetime] = None,
) -> LocalMetrics:
    """Считает локальные метрики сообщения.

    * response_time_seconds — сколько секунд прошло до ответа другого
      пользователя (None, если ответа ещё нет);
    * message_length / word_count — длина сообщения в символах и словах.
    """
    response_time: Optional[float] = None
    if message_date is not None and reply_date is not None:
        response_time = max(0.0, (_as_utc(reply_date) - _as_utc(message_date)).total_seconds())
    text = text or ""
    words = [w for w in text.replace("\n", " ").split(" ") if w.strip()]
    return LocalMetrics(
        response_time_seconds=response_time,
        message_length=len(text),
        word_count=len(words),
    )


def format_duration(seconds: Optional[float]) -> str:
    """Человекочитаемая длительность: 45 с, 12 мин, 3 ч 5 мин."""
    if seconds is None:
        return "—"
    seconds = float(seconds)
    if seconds < 60:
        return f"{int(round(seconds))} с"
    minutes = seconds / 60
    if minutes < 60:
        return f"{int(round(minutes))} мин"
    hours = minutes / 60
    if hours < 24:
        return f"{int(round(hours))} ч"
    return f"{int(round(hours / 24))} дн"
