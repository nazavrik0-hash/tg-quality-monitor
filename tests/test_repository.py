# -*- coding: utf-8 -*-
"""Тесты репозитория (CRUD и фильтры истории)."""
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import repository
from app.db.models import Message, QualityAssessment


def test_upsert_user_and_chat(session):
    u1 = repository.upsert_user(session, tg_id=10, username="alice", first_name="Алиса")
    u2 = repository.upsert_user(session, tg_id=10, username="alice2", first_name="Алиса")
    assert u1.id == u2.id
    assert u2.username == "alice2"
    c = repository.upsert_chat(session, tg_chat_id=-100123, title="Работа", chat_type="supergroup")
    assert c.title == "Работа"
    assert repository.get_chat(session, -100123).id == c.id


def test_history_filters(session, make_message):
    m1 = make_message(text="Сообщение 1", tg_user_id=1, minutes=0)
    m2 = make_message(text="Сообщение 2", tg_user_id=2, minutes=5, username="bob")
    m3 = make_message(text="Сообщение 3", tg_user_id=1, minutes=10)

    all_msgs = repository.get_history(session, chat_id=m1.chat_id)
    assert [m.text for m in all_msgs] == ["Сообщение 1", "Сообщение 2", "Сообщение 3"]

    by_user = repository.get_history(session, chat_id=m1.chat_id, user_id=m1.user_id)
    assert [m.text for m in by_user] == ["Сообщение 1", "Сообщение 3"]

    date_from = datetime(2025, 12, 15, 10, 3, tzinfo=timezone.utc)
    after = repository.get_history(session, chat_id=m1.chat_id, date_from=date_from)
    assert [m.text for m in after] == ["Сообщение 2", "Сообщение 3"]

    limited = repository.get_history(session, chat_id=m1.chat_id, limit=2)
    assert [m.text for m in limited] == ["Сообщение 1", "Сообщение 2"]


def test_interaction_response_time(session, make_message):
    m1 = make_message(text="Вопрос", tg_user_id=1, minutes=0)
    m2 = make_message(text="Ответ", tg_user_id=2, minutes=2, username="bob")
    repository.upsert_interaction(session, m1)
    interaction = repository.get_message_with_relations(session, m1.id).interaction
    assert interaction is not None
    assert interaction.response_time_seconds == 120.0
    assert interaction.response_message_id == m2.id


def test_save_and_list_issues(session, make_message):
    m = make_message(text="Ты дурак", tg_user_id=1, minutes=0)
    repository.save_assessment(session, m, {
        "correctness": 4, "style": 3, "politeness": 2, "toxicity": 9,
        "compliance": 3, "score": 3, "summary": "Оскорбление коллеги",
        "status": "done", "model": "test",
        "issues": [
            {"category": "toxicity", "severity": "high", "description": "Оскорбление"},
            {"category": "politeness", "severity": "medium", "description": "Грубый тон"},
        ],
    })
    issues = repository.list_issues(session, chat_id=m.chat_id)
    assert len(issues) == 2
    high = repository.list_issues(session, chat_id=m.chat_id, severity="high")
    assert len(high) == 1 and high[0].category == "toxicity"


def test_stats(session, make_message):
    m = make_message(text="Нормальное сообщение", tg_user_id=1, minutes=0)
    repository.save_assessment(session, m, {
        "correctness": 9, "style": 8, "politeness": 9, "toxicity": 0,
        "compliance": 9, "score": 8.75, "summary": "Ок", "status": "done",
        "issues": [],
    })
    stats = repository.get_stats(session, chat_id=m.chat_id)
    assert stats["total_messages"] == 1
    assert stats["avg_score"] == 8.75
    assert stats["issues_count"] == 0
