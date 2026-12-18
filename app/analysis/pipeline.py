# -*- coding: utf-8 -*-
"""Пайплайн анализа качества сообщений.

Сообщение -> локальные метрики (скорость ответа) -> Yandex GPT (оценки и
проблемы) -> сохранение результата в PostgreSQL.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.analysis.metrics import compute_local_metrics
from app.analysis.yandex_gpt import ChatGPT, YandexGPTError
from app.config import Settings
from app.db import repository
from app.db.models import Message, QualityAssessment

logger = logging.getLogger(__name__)

# Промпт для модели: просим строгий JSON с оценками по шкале 0-10
SYSTEM_PROMPT = """Ты — эксперт по корпоративной коммуникации компании.
Оцени сообщение сотрудника в рабочем Telegram-чате по шкале от 0 до 10:
- correctness — корректность (факты, грамотность, ясность, отсутствие ошибок);
- style — стиль общения (соответствие деловому стилю, структура, полнота);
- politeness — вежливость (уважительный тон, отсутствие хамства);
- toxicity — токсичность (0 — нет токсичности, 10 — крайняя агрессия, оскорбления,
  угрозы, травля); чем токсичнее сообщение, тем выше значение;
- compliance — соответствие корпоративным стандартам (регламенты, деловой этикет,
  запрет на оскорбления и разглашение конфиденциальных данных);
- score — итоговая оценка качества сообщения (0-10, где 10 — отлично);
- summary — краткий вывод (1-2 предложения на русском языке);
- issues — список распознанных проблем качества: массив объектов
  {"category": "toxicity|rudeness|style|correctness|compliance|spam|other",
   "severity": "low|medium|high", "description": "описание проблемы"}.
Если проблем нет — issues: [].
Отвечай ТОЛЬКО валидным JSON-объектом без пояснений и без markdown.
Пример: {"correctness": 8, "style": 7, "politeness": 9, "toxicity": 0,
"compliance": 8, "score": 8, "summary": "...", "issues": []}"""


def _fmt_dt(value: Optional[datetime]) -> str:
    if value is None:
        return "?"
    try:
        return value.strftime("%d.%m.%Y %H:%M")
    except Exception:
        return str(value)


def _author(message: Message) -> str:
    user = message.user
    if user is None:
        return "неизвестный"
    parts = [p for p in (user.first_name, user.last_name) if p]
    name = " ".join(parts) or user.username or str(user.tg_id)
    if user.username:
        name += f" (@{user.username})"
    return name


def build_user_prompt(message: Message, context: List[Message]) -> str:
    """Формирует текст запроса к модели: контекст переписки + сообщение."""
    lines: List[str] = []
    if context:
        lines.append("Контекст переписки (для понимания, что происходит в чате):")
        for item in context:
            lines.append(f"[{_fmt_dt(item.message_date)}] {_author(item)}: {item.text or ''}")
        lines.append("")
    lines.append("Сообщение для оценки:")
    lines.append(f"[{_fmt_dt(message.message_date)}] {_author(message)}: {message.text or ''}")
    lines.append("")
    lines.append("Верни JSON-оценку этого сообщения.")
    return "\n".join(lines)


class QualityPipeline:
    """Пайплайн анализа качества."""

    def __init__(self, settings: Settings, llm_client: Any, session_factory=None) -> None:
        self.settings = settings
        self.llm = llm_client
        self.session_factory = session_factory

    def analyze_message(self, session: Session, message: Message) -> Optional[QualityAssessment]:
        """Анализирует сообщение и сохраняет оценку. Возвращает QualityAssessment."""
        text = (message.text or "").strip()
        if not text:
            return None
        if not self.settings.analysis_enabled:
            logger.debug("Анализ отключён (ANALYSIS_ENABLED=false)")
            return None

        context = repository.get_analysis_context(
            session, message, limit=self.settings.analysis_context_messages
        )
        interaction = message.interaction
        reply = None
        if interaction is not None and interaction.response_message_id is not None:
            reply = repository.get_message(session, interaction.response_message_id)
        local = compute_local_metrics(
            message.text,
            message.message_date,
            reply.message_date if reply is not None else None,
        )

        data: Dict[str, Any] = {
            "status": "failed",
            "error": None,
            "response_time_seconds": local.response_time_seconds,
            "model": self.settings.yandex_model_uri if self.settings.yandex_configured else None,
        }
        try:
            result: ChatGPT = self.llm.complete(
                system=SYSTEM_PROMPT, user=build_user_prompt(message, context)
            )
            data["raw_response"] = result.raw or {"content": result.content}
            parsed = result.parsed or {}
            if not parsed:
                data["error"] = "Не удалось разобрать JSON из ответа модели"
                data["summary"] = result.content[:500]
            else:
                data.update(self._normalize(parsed))
                data["status"] = "done"
        except YandexGPTError as exc:
            logger.warning("Ошибка Yandex GPT: %s", exc)
            data["error"] = str(exc)
        except Exception as exc:  # noqa: BLE001 — не роняем процесс из-за одного сообщения
            logger.exception("Неожиданная ошибка анализа")
            data["error"] = f"{type(exc).__name__}: {exc}"

        return repository.save_assessment(session, message, data)

    @staticmethod
    def _normalize(parsed: Dict[str, Any]) -> Dict[str, Any]:
        """Приводит ответ модели к полям БД (числа 0..10, список issues)."""
        def num(name: str) -> Optional[float]:
            value = parsed.get(name)
            if value is None:
                return None
            try:
                return max(0.0, min(10.0, float(value)))
            except (TypeError, ValueError):
                return None

        issues: List[Dict[str, str]] = []
        raw_issues = parsed.get("issues") or []
        if isinstance(raw_issues, dict):
            raw_issues = [raw_issues]
        for item in raw_issues:
            if not isinstance(item, dict):
                continue
            severity = str(item.get("severity", "medium")).lower()
            if severity not in {"low", "medium", "high"}:
                severity = "medium"
            issues.append(
                {
                    "category": str(item.get("category", "other"))[:64],
                    "severity": severity,
                    "description": str(item.get("description", ""))[:2000],
                }
            )

        score = num("score")
        if score is None:
            parts = [num(n) for n in ("correctness", "style", "politeness", "compliance")]
            parts = [p for p in parts if p is not None]
            if parts:
                score = round(sum(parts) / len(parts), 1)

        return {
            "correctness": num("correctness"),
            "style": num("style"),
            "politeness": num("politeness"),
            "toxicity": num("toxicity"),
            "compliance": num("compliance"),
            "score": score,
            "summary": str(parsed.get("summary", ""))[:2000] or None,
            "issues": issues,
        }
