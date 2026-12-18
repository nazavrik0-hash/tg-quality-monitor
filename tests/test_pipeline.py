# -*- coding: utf-8 -*-
"""Тесты пайплайна анализа качества с заглушкой Yandex GPT."""
from app.analysis.pipeline import QualityPipeline, build_user_prompt
from app.analysis.yandex_gpt import MockYandexGPTClient
from app.db import repository


def test_pipeline_analyze_success(session, settings, make_message):
    llm = MockYandexGPTClient(response={
        "correctness": 8, "style": 7, "politeness": 9, "toxicity": 1,
        "compliance": 8, "score": 8, "summary": "Вежливое деловое сообщение.",
        "issues": [{"category": "style", "severity": "low", "description": "Нет структуры"}],
    })
    pipeline = QualityPipeline(settings, llm)
    message = make_message(text="Коллеги, добрый день! Напоминаю про отчёт.", minutes=0)

    assessment = pipeline.analyze_message(session, message)
    assert assessment is not None
    assert assessment.status == "done"
    assert assessment.score == 8.0
    assert assessment.toxicity == 1.0
    assert len(assessment.issues) == 1
    assert assessment.issues[0].category == "style"
    assert llm.calls, "LLM должна быть вызвана"
    assert "Коллеги, добрый день!" in llm.calls[0]["user"]


def test_pipeline_llm_failure_saves_error(session, settings, make_message):
    llm = MockYandexGPTClient(fail=True)
    pipeline = QualityPipeline(settings, llm)
    message = make_message(text="Тест ошибки", minutes=0)
    assessment = pipeline.analyze_message(session, message)
    assert assessment.status == "failed"
    assert "mock failure" in (assessment.error or "")


def test_pipeline_skips_empty_text(session, settings, make_message):
    llm = MockYandexGPTClient()
    pipeline = QualityPipeline(settings, llm)
    message = make_message(text="   ", minutes=0)
    assert pipeline.analyze_message(session, message) is None
    assert not llm.calls


def test_pipeline_saves_response_time(session, settings, make_message):
    llm = MockYandexGPTClient()
    pipeline = QualityPipeline(settings, llm)
    m1 = make_message(text="Вопрос", tg_user_id=1, minutes=0)
    make_message(text="Ответ", tg_user_id=2, minutes=3, username="bob")
    repository.upsert_interaction(session, m1)
    m1 = repository.get_message_with_relations(session, m1.id)
    assessment = pipeline.analyze_message(session, m1)
    assert assessment.response_time_seconds == 180.0


def test_build_user_prompt_includes_context(session, make_message):
    m1 = make_message(text="Первое сообщение", minutes=0)
    m2 = make_message(text="Второе сообщение", minutes=1, tg_message_id=2)
    context = repository.get_analysis_context(session, m2, limit=5)
    prompt = build_user_prompt(m2, context)
    assert "Первое сообщение" in prompt
    assert "Второе сообщение" in prompt
    assert "Контекст переписки" in prompt
