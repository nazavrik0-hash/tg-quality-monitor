# -*- coding: utf-8 -*-
"""Демо-скрипт: наполняет БД тестовыми сообщениями и показывает работу пайплайна.

Запуск:  python scripts/seed_demo.py [--mock]
Без --mock используется настоящий Yandex GPT (нужны ключи в .env);
с --mock — заглушка LLM, чтобы посмотреть работу без ключей.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.analysis.pipeline import QualityPipeline  # noqa: E402
from app.analysis.yandex_gpt import MockYandexGPTClient, YandexGPTClient  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import repository  # noqa: E402
from app.db.base import drop_db, init_db, init_engine, session_scope  # noqa: E402

DEMO_DIALOG = [
    (1, "ivan", "Иван", "Петров", "Коллеги, добрый день! Когда будет готов отчёт за ноябрь?"),
    (2, "maria", "Мария", "Сидорова", "Добрый день! Пришлю до конца рабочего дня, осталось проверить цифры."),
    (1, "ivan", "Иван", "Петров", "Ты опять всё затягиваешь, как обычно. Сколько можно?"),
    (2, "maria", "Мария", "Сидорова", "Извините за задержку, постараюсь быстрее."),
]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="использовать заглушку LLM")
    parser.add_argument("--no-reset", action="store_true", help="не очищать таблицы перед наполнением")
    args = parser.parse_args()

    settings = get_settings()
    engine = init_engine(settings)
    if not args.no_reset:
        drop_db(engine)
    init_db(engine)

    llm = MockYandexGPTClient() if args.mock else YandexGPTClient(settings)
    pipeline = QualityPipeline(settings, llm)

    base = datetime.now(timezone.utc) - timedelta(hours=1)
    with session_scope() as session:
        chat = repository.upsert_chat(session, tg_chat_id=-1001234567890,
                                      title="Демо-чат (рабочая группа)", chat_type="supergroup")
        messages = []
        for i, (tg_user_id, username, first, last, text) in enumerate(DEMO_DIALOG):
            user = repository.upsert_user(session, tg_id=tg_user_id, username=username,
                                          first_name=first, last_name=last)
            msg = repository.add_message(
                session, chat=chat, user=user, tg_message_id=100 + i, text=text,
                message_date=base + timedelta(minutes=4 * i),
            )
            messages.append(msg)
        for msg in messages:
            repository.upsert_interaction(session, msg)
        message_ids = [m.id for m in messages]

    for msg_id in message_ids:
        with session_scope() as session:
            pipeline.analyze_message(session, repository.get_message(session, msg_id))

    with session_scope() as session:
        print("=== История ===")
        for m in repository.get_history(session, chat_id=chat.id):
            who = f"{m.user.first_name} {m.user.last_name}" if m.user else "?"
            rt = m.interaction.response_time_seconds if m.interaction else None
            print(f"  #{m.id} {who}: {m.text}   (ответ через {rt} с)")
        print("\n=== Статистика ===")
        print(repository.get_stats(session, chat_id=chat.id))
        print("\n=== Проблемы качества ===")
        for issue in repository.list_issues(session, chat_id=chat.id):
            print(f"  [{issue.severity}] {issue.category}: {issue.description} "
                  f"(сообщение #{issue.assessment.message_id})")
    llm.close()


if __name__ == "__main__":
    main()
