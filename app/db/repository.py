# -*- coding: utf-8 -*-
"""Репозиторий (функции работы с БД) для всех модулей приложения."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Chat, Interaction, Message, QualityAssessment, QualityIssue, User


# ------------------------------------------------------------------ users
def upsert_user(session: Session, *, tg_id: int, username: Optional[str] = None,
                first_name: Optional[str] = None, last_name: Optional[str] = None,
                is_bot: bool = False) -> User:
    user = session.scalar(select(User).where(User.tg_id == tg_id))
    if user is None:
        user = User(tg_id=tg_id)
        session.add(user)
    user.username = username
    user.first_name = first_name
    user.last_name = last_name
    user.is_bot = is_bot
    session.flush()
    return user


def get_user(session: Session, tg_id: int) -> Optional[User]:
    return session.scalar(select(User).where(User.tg_id == tg_id))


def set_user_admin(session: Session, tg_id: int, is_admin: bool = True) -> Optional[User]:
    user = get_user(session, tg_id)
    if user is not None:
        user.is_admin = is_admin
        session.flush()
    return user


def list_users(session: Session, limit: int = 100) -> List[User]:
    return list(session.scalars(select(User).order_by(User.id).limit(limit)))


# ------------------------------------------------------------------ chats
def upsert_chat(session: Session, *, tg_chat_id: int, title: Optional[str] = None,
                chat_type: Optional[str] = None) -> Chat:
    chat = session.scalar(select(Chat).where(Chat.tg_chat_id == tg_chat_id))
    if chat is None:
        chat = Chat(tg_chat_id=tg_chat_id)
        session.add(chat)
    if title is not None:
        chat.title = title
    if chat_type is not None:
        chat.chat_type = chat_type
    session.flush()
    return chat


def get_chat(session: Session, tg_chat_id: int) -> Optional[Chat]:
    return session.scalar(select(Chat).where(Chat.tg_chat_id == tg_chat_id))


def list_chats(session: Session) -> List[Chat]:
    return list(session.scalars(select(Chat).order_by(Chat.id)))


# ------------------------------------------------------------------ messages
def add_message(
    session: Session,
    *,
    chat: Chat,
    user: Optional[User],
    tg_message_id: int,
    text: Optional[str],
    message_date: datetime,
    reply_to_tg_message_id: Optional[int] = None,
) -> Message:
    existing = session.scalar(
        select(Message).where(
            Message.chat_id == chat.id, Message.tg_message_id == tg_message_id
        )
    )
    if existing is not None:
        return existing
    message = Message(
        chat=chat,
        user=user,
        tg_message_id=tg_message_id,
        text=text,
        message_date=message_date,
        reply_to_tg_message_id=reply_to_tg_message_id,
    )
    session.add(message)
    session.flush()
    return message


def get_message(session: Session, message_id: int) -> Optional[Message]:
    return session.get(Message, message_id)


def get_message_with_relations(session: Session, message_id: int) -> Optional[Message]:
    return session.scalar(
        select(Message)
        .where(Message.id == message_id)
        .options(
            selectinload(Message.assessment).selectinload(QualityAssessment.issues),
            selectinload(Message.interaction),
            selectinload(Message.user),
            selectinload(Message.chat),
        )
    )


def find_message_by_tg(session: Session, tg_chat_id: int, tg_message_id: int) -> Optional[Message]:
    chat = get_chat(session, tg_chat_id)
    if chat is None:
        return None
    return session.scalar(
        select(Message).where(
            Message.chat_id == chat.id, Message.tg_message_id == tg_message_id
        )
    )


def get_history(
    session: Session,
    chat_id: Optional[int] = None,
    user_id: Optional[int] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    limit: int = 50,
    offset: int = 0,
    from_end: bool = True,
) -> List[Message]:
    """История переписки с фильтрами (чат, пользователь, период).

    По умолчанию (``from_end=True``) возвращаются последние ``limit`` сообщений
    в хронологическом порядке (старые -> новые).
    """
    query = select(Message).options(
        selectinload(Message.user), selectinload(Message.chat)
    )
    if chat_id is not None:
        query = query.where(Message.chat_id == chat_id)
    if user_id is not None:
        query = query.where(Message.user_id == user_id)
    if date_from is not None:
        query = query.where(Message.message_date >= date_from)
    if date_to is not None:
        query = query.where(Message.message_date <= date_to)
    if from_end:
        query = query.order_by(Message.message_date.desc(), Message.id.desc())
        rows = list(session.scalars(query.offset(offset).limit(limit)))
        rows.reverse()
        return rows
    query = query.order_by(Message.message_date.asc(), Message.id.asc()).offset(offset).limit(limit)
    return list(session.scalars(query))


def get_analysis_context(session: Session, message: Message, limit: int = 6) -> List[Message]:
    """Последние сообщения чата до данного (для контекста анализа)."""
    query = (
        select(Message)
        .where(Message.chat_id == message.chat_id, Message.id < message.id)
        .options(selectinload(Message.user))
        .order_by(Message.message_date.desc(), Message.id.desc())
        .limit(limit)
    )
    rows = list(session.scalars(query))
    rows.reverse()
    return rows


def find_next_reply(session: Session, message: Message) -> Optional[Message]:
    """Следующее сообщение в чате от другого пользователя (ответ)."""
    query = (
        select(Message)
        .where(
            Message.chat_id == message.chat_id,
            Message.id > message.id,
            Message.user_id != message.user_id,
        )
        .order_by(Message.message_date.asc(), Message.id.asc())
        .limit(1)
    )
    return session.scalar(query)


def _ensure_utc(value: datetime) -> datetime:
    """SQLite возвращает naive datetime — считаем его UTC, чтобы вычитания работали."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


# ------------------------------------------------------------------ interactions
def upsert_interaction(session: Session, message: Message) -> Interaction:
    interaction = session.scalar(select(Interaction).where(Interaction.message_id == message.id))
    if interaction is None:
        interaction = Interaction(message_id=message.id)
        session.add(interaction)
    reply = find_next_reply(session, message)
    if reply is not None:
        interaction.response_message_id = reply.id
        delta = (
            _ensure_utc(reply.message_date) - _ensure_utc(message.message_date)
        ).total_seconds()
        interaction.response_time_seconds = max(0.0, float(delta))
    session.flush()
    return interaction


# ------------------------------------------------------------------ assessments
def save_assessment(session: Session, message: Message, data: Dict[str, Any]) -> QualityAssessment:
    """Сохраняет (или обновляет) оценку качества сообщения и её проблемы."""
    assessment = session.scalar(
        select(QualityAssessment).where(QualityAssessment.message_id == message.id)
    )
    if assessment is None:
        assessment = QualityAssessment(message_id=message.id)
        session.add(assessment)
    for field_name in (
        "correctness", "style", "politeness", "toxicity", "compliance",
        "score", "response_time_seconds", "summary", "raw_response", "model",
        "status", "error",
    ):
        if field_name in data:
            setattr(assessment, field_name, data[field_name])
    session.flush()

    # пересоздаём список проблем
    for issue in list(assessment.issues):
        session.delete(issue)
    session.flush()
    for issue_data in data.get("issues") or []:
        assessment.issues.append(
            QualityIssue(
                category=issue_data.get("category", "other"),
                severity=issue_data.get("severity", "medium"),
                description=issue_data.get("description", ""),
            )
        )
    session.flush()
    return assessment


def get_assessment(session: Session, message_id: int) -> Optional[QualityAssessment]:
    return session.scalar(
        select(QualityAssessment)
        .where(QualityAssessment.message_id == message_id)
        .options(selectinload(QualityAssessment.issues))
    )


def list_issues(
    session: Session,
    chat_id: Optional[int] = None,
    severity: Optional[str] = None,
    limit: int = 20,
) -> List[QualityIssue]:
    query = (
        select(QualityIssue)
        .join(QualityAssessment, QualityIssue.assessment_id == QualityAssessment.id)
        .join(Message, QualityAssessment.message_id == Message.id)
        .options(
            selectinload(QualityIssue.assessment).selectinload(QualityAssessment.message)
            .selectinload(Message.user)
        )
    )
    if chat_id is not None:
        query = query.where(Message.chat_id == chat_id)
    if severity is not None:
        query = query.where(QualityIssue.severity == severity)
    query = query.order_by(QualityIssue.id.desc()).limit(limit)
    return list(session.scalars(query))


def get_stats(session: Session, chat_id: Optional[int] = None) -> Dict[str, Any]:
    """Сводная статистика по сообщениям и оценкам качества."""
    q = select(
        func.count(Message.id),
        func.avg(QualityAssessment.score),
        func.avg(QualityAssessment.toxicity),
        func.avg(QualityAssessment.politeness),
        func.avg(QualityAssessment.correctness),
        func.avg(QualityAssessment.style),
        func.avg(QualityAssessment.compliance),
        func.avg(QualityAssessment.response_time_seconds),
    ).select_from(Message).outerjoin(
        QualityAssessment, QualityAssessment.message_id == Message.id
    )
    if chat_id is not None:
        q = q.where(Message.chat_id == chat_id)
    row = session.execute(q).one()
    total, avg_score, avg_tox, avg_pol, avg_corr, avg_style, avg_comp, avg_rt = row
    issues_q = select(func.count(QualityIssue.id)).join(
        QualityAssessment, QualityIssue.assessment_id == QualityAssessment.id
    ).join(Message, QualityAssessment.message_id == Message.id)
    if chat_id is not None:
        issues_q = issues_q.where(Message.chat_id == chat_id)
    issues_count = session.scalar(issues_q) or 0
    return {
        "total_messages": total or 0,
        "avg_score": avg_score,
        "avg_toxicity": avg_tox,
        "avg_politeness": avg_pol,
        "avg_correctness": avg_corr,
        "avg_style": avg_style,
        "avg_compliance": avg_comp,
        "avg_response_time_seconds": avg_rt,
        "issues_count": issues_count,
    }
