# -*- coding: utf-8 -*-
"""Административный интерфейс чат-бота (команды администратора в Telegram)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from html import escape
from typing import Dict, List, Optional, Tuple

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message as TgMessage
from sqlalchemy import select

from app.analysis.metrics import format_duration
from app.config import Settings
from app.db import repository
from app.db.base import session_scope
from app.db.models import Message as DbMessage, User

logger = logging.getLogger(__name__)

HELP_TEXT = """<b>Команды администратора</b>

<b>Сбор и история</b>
/history [chat_id] [ключи] — история переписки
   ключи: --from YYYY-MM-DD, --to YYYY-MM-DD,
          --user @username|tg_id, --limit N (по умолчанию 20)
/chats — список чатов, которые видит бот
/stats [chat_id] — сводная статистика качества

<b>Проблемы качества</b>
/issues [chat_id] [--severity low|medium|high] [--limit N] — распознанные проблемы
/assessment &lt;message_id&gt; — оценка конкретного сообщения
/analyze &lt;message_id&gt; — повторно проанализировать сообщение

<b>Прочее</b>
/id — показать ваш Telegram ID и ID этого чата
/help — эта справка
"""


def _parse_args(text: str) -> Tuple[List[str], Dict[str, str]]:
    """Разбирает аргументы команды: позиционные и --key value."""
    parts = (text or "").split()[1:]
    positional: List[str] = []
    options: Dict[str, str] = {}
    i = 0
    while i < len(parts):
        part = parts[i]
        if part.startswith("--"):
            key = part[2:].lower()
            if i + 1 < len(parts) and not parts[i + 1].startswith("--"):
                options[key] = parts[i + 1]
                i += 2
            else:
                options[key] = "1"
                i += 1
            continue
        positional.append(part)
        i += 1
    return positional, options


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _parse_int(value: Optional[str], default: Optional[int] = None) -> Optional[int]:
    """Преобразует строку в целое число, игнорируя обёртки вида <34>, #34, №34, [34]."""
    if value is None:
        return default
    cleaned = str(value).strip().strip("<>[](){}#№").strip()
    try:
        return int(cleaned)
    except ValueError:
        return default


def _author_name(message: DbMessage) -> str:
    user = message.user
    if user is None:
        return "—"
    name = " ".join(p for p in (user.first_name, user.last_name) if p) or (user.username or str(user.tg_id))
    if user.username:
        name += f" (@{user.username})"
    return name


class AdminRouter:
    """Роутер административных команд."""

    def __init__(self, settings: Settings, pipeline=None, analyzer=None) -> None:
        self.settings = settings
        self.pipeline = pipeline
        self.analyzer = analyzer  # callable(message_id) -> None (для /analyze)
        self.router = Router(name="admin")
        r = self.router
        r.message(Command("start"))(self.cmd_start)
        r.message(Command("help"))(self.cmd_help)
        r.message(Command("id"))(self.cmd_id)
        r.message(Command("chats"))(self.cmd_chats)
        r.message(Command("history"))(self.cmd_history)
        r.message(Command("issues"))(self.cmd_issues)
        r.message(Command("stats"))(self.cmd_stats)
        r.message(Command("assessment"))(self.cmd_assessment)
        r.message(Command("analyze"))(self.cmd_analyze)

    # ------------------------------------------------------------------ права
    def is_admin(self, tg_user_id: Optional[int]) -> bool:
        if tg_user_id is None:
            return False
        return tg_user_id in self.settings.admin_ids

    @staticmethod
    def _pick_chat(session, message: TgMessage, options: Dict[str, str],
                   positional: List[str]):
        """Чат: явно переданный chat_id -> (чат, True), иначе текущий -> (чат, False)."""
        chat_arg = options.get("chat") or (positional[0] if positional else None)
        if chat_arg is not None:
            tg_chat_id = _parse_int(chat_arg)
            if tg_chat_id is None:
                return None, True
            return repository.get_chat(session, tg_chat_id), True
        return repository.get_chat(session, message.chat.id), False

    async def _guard(self, message: TgMessage) -> bool:
        user_id = message.from_user.id if message.from_user else None
        if not self.is_admin(user_id):
            await message.reply("Нет доступа: команда только для администраторов.")
            return False
        return True

    # ------------------------------------------------------------------ команды
    async def cmd_start(self, message: TgMessage) -> None:
        await message.answer(
            "Бот-монитор качества корпоративных переписок.\n\n"
            "Добавьте бота в рабочую группу — все сообщения будут сохраняться "
            "в базу данных и анализироваться Yandex GPT.\n\n" + HELP_TEXT
        )

    async def cmd_help(self, message: TgMessage) -> None:
        await message.answer(HELP_TEXT)

    async def cmd_id(self, message: TgMessage) -> None:
        """Показывает ID отправителя и чата — чтобы заполнить ADMIN_IDS в .env."""
        user_id = message.from_user.id if message.from_user else "—"
        lines = [
            f"👤 Ваш Telegram ID: <code>{user_id}</code>",
            f"💬 ID этого чата: <code>{message.chat.id}</code>",
        ]
        if message.from_user is not None and message.from_user.id in self.settings.admin_ids:
            lines.append("✅ Вы в списке администраторов (ADMIN_IDS).")
        else:
            lines.append(
                "Добавьте этот ID в <code>ADMIN_IDS</code> в файле .env и перезапустите бота."
            )
        await message.answer("\n".join(lines))

    async def cmd_chats(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        with session_scope() as session:
            chats = repository.list_chats(session)
            if not chats:
                await message.answer("Чатов пока нет.")
                return
            lines = ["<b>Чаты:</b>"]
            for chat in chats:
                count = session.query(DbMessage).filter(DbMessage.chat_id == chat.id).count()
                lines.append(
                    f"• <code>{chat.tg_chat_id}</code> — {chat.title or 'без названия'} "
                    f"({chat.chat_type}), сообщений: {count}"
                )
            await message.answer("\n".join(lines))

    async def cmd_history(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        positional, options = _parse_args(message.text or "")
        with session_scope() as session:
            chat, explicit = self._pick_chat(session, message, options, positional)
            if explicit and chat is None:
                await message.answer("Чат не найден. /chats покажет список chat_id.")
                return
            if chat is None:
                await message.answer("Чат не найден. Укажите chat_id: /chats покажет список.")
                return

            date_from = _parse_date(options.get("from"))
            date_to = _parse_date(options.get("to"))
            limit = min(_parse_int(options.get("limit"), 20) or 20, 100)
            user = None
            if options.get("user"):
                user_arg = options["user"].lstrip("@")
                if user_arg.isdigit():
                    user = repository.get_user(session, int(user_arg))
                else:
                    user = session.scalar(select(User).where(User.username == user_arg))
                if user is None:
                    await message.answer("Пользователь не найден.")
                    return

            messages = repository.get_history(
                session,
                chat_id=chat.id,
                user_id=user.id if user is not None else None,
                date_from=date_from,
                date_to=date_to,
                limit=limit,
            )
            if not messages:
                await message.answer("Сообщений по заданным фильтрам не найдено.")
                return
            lines = [f"<b>История чата «{escape(str(chat.title or chat.tg_chat_id))}»</b> (посл. {len(messages)}):"]
            for m in messages:
                dt = m.message_date.strftime("%d.%m.%Y %H:%M") if m.message_date else "?"
                text = (m.text or "").replace("\n", " ")
                if len(text) > 200:
                    text = text[:200] + "…"
                lines.append(f"[{dt}] {escape(_author_name(m))}: {escape(text)} <i>(#{m.id})</i>")
            await message.answer("\n".join(lines))

    async def cmd_issues(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        positional, options = _parse_args(message.text or "")
        limit = min(_parse_int(options.get("limit"), 20) or 20, 100)
        severity = options.get("severity")
        if severity not in {None, "low", "medium", "high"}:
            severity = None
        with session_scope() as session:
            chat, explicit = self._pick_chat(session, message, options, positional)
            if explicit:
                if chat is None:
                    await message.answer("Чат не найден. /chats покажет список chat_id.")
                    return
                chat_id = chat.id
            else:
                # без явного chat_id — проблемы по всем чатам
                chat_id = None
            issues = repository.list_issues(session, chat_id=chat_id, severity=severity, limit=limit)
            if not issues:
                await message.answer("Проблем качества пока не найдено.")
                return
            lines = ["<b>Распознанные проблемы качества:</b>"]
            for issue in issues:
                assessment = issue.assessment
                msg = assessment.message if assessment is not None else None
                who = _author_name(msg) if msg is not None else "—"
                text = (msg.text or "")[:120] if msg is not None else ""
                msg_id = msg.id if msg is not None else "?"
                lines.append(
                    f"• <b>{escape(issue.severity)}</b> / {escape(issue.category)}: {escape(issue.description)}\n"
                    f"   {escape(who)}: «{escape(text)}» <i>(сообщение #{msg_id})</i>"
                )
            await message.answer("\n".join(lines))

    async def cmd_stats(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        positional, options = _parse_args(message.text or "")
        with session_scope() as session:
            chat, explicit = self._pick_chat(session, message, options, positional)
            if explicit and chat is None:
                await message.answer("Чат не найден. /chats покажет список chat_id.")
                return
            chat_id = chat.id if chat is not None else None
            stats = repository.get_stats(session, chat_id=chat_id)
            def f(v):
                return "—" if v is None else f"{float(v):.1f}"
            lines = ["<b>Статистика качества</b>"]
            if chat is not None:
                lines.append(f"Чат: {escape(str(chat.title or chat.tg_chat_id))}")
            lines += [
                f"Сообщений: {stats['total_messages']}",
                f"Средняя оценка: {f(stats['avg_score'])}",
                f"Средняя токсичность: {f(stats['avg_toxicity'])}",
                f"Средняя вежливость: {f(stats['avg_politeness'])}",
                f"Средняя корректность: {f(stats['avg_correctness'])}",
                f"Средний стиль: {f(stats['avg_style'])}",
                f"Соответствие стандартам: {f(stats['avg_compliance'])}",
                f"Среднее время ответа: {format_duration(stats['avg_response_time_seconds'])}",
                f"Проблем качества: {stats['issues_count']}",
            ]
            await message.answer("\n".join(lines))

    async def cmd_assessment(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        positional, options = _parse_args(message.text or "")
        msg_id = _parse_int(positional[0] if positional else None)
        if msg_id is None:
            await message.answer(
                "Использование: /assessment 34\n"
                "34 — ID сообщения из /history (в скобках #34) или /issues (сообщение #34). "
                "Скобки не нужны."
            )
            return
        with session_scope() as session:
            db_msg = repository.get_message_with_relations(session, msg_id)
            if db_msg is None:
                await message.answer("Сообщение не найдено.")
                return
            assessment = repository.get_assessment(session, msg_id)
            if assessment is None:
                await message.answer("Анализ для этого сообщения ещё не выполнен. "
                                     f"Запустите /analyze {msg_id}")
                return
            def f(v):
                return "—" if v is None else f"{float(v):.1f}"
            lines = [
                f"<b>Оценка сообщения #{msg_id}</b> ({escape(assessment.status)})",
                f"Автор: {escape(_author_name(db_msg))}",
                f"Текст: {escape((db_msg.text or '')[:300])}",
                f"Оценка: {f(assessment.score)} | корректность {f(assessment.correctness)} | "
                f"стиль {f(assessment.style)} | вежливость {f(assessment.politeness)} | "
                f"токсичность {f(assessment.toxicity)} | стандарты {f(assessment.compliance)}",
                f"Время ответа: {format_duration(assessment.response_time_seconds)}",
                f"Вывод: {escape(assessment.summary or '—')}",
            ]
            if assessment.issues:
                lines.append("<b>Проблемы:</b>")
                for issue in assessment.issues:
                    lines.append(f"• {escape(issue.severity)} / {escape(issue.category)}: {escape(issue.description)}")
            await message.answer("\n".join(lines))

    async def cmd_analyze(self, message: TgMessage) -> None:
        if not await self._guard(message):
            return
        positional, options = _parse_args(message.text or "")
        msg_id = _parse_int(positional[0] if positional else None)
        if msg_id is None:
            await message.answer(
                "Использование: /analyze 34\n"
                "34 — ID сообщения из /history (в скобках #34). Скобки не нужны."
            )
            return
        if self.analyzer is None:
            await message.answer("Анализатор недоступен.")
            return
        await message.answer(f"Запускаю анализ сообщения #{msg_id}…")
        try:
            await asyncio.to_thread(self.analyzer, msg_id)
        except Exception as exc:  # noqa: BLE001
            await message.answer(f"Ошибка анализа: {escape(str(exc))}")
            return
        await message.answer(f"Анализ завершён: /assessment {msg_id}")
