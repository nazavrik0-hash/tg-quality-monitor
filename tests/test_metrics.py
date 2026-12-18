# -*- coding: utf-8 -*-
"""Тесты локальных метрик и парсера JSON."""
from datetime import datetime, timezone

from app.analysis.metrics import compute_local_metrics, format_duration
from app.analysis.yandex_gpt import extract_json


def test_response_time_seconds():
    start = datetime(2025, 12, 15, 10, 0, tzinfo=timezone.utc)
    end = datetime(2025, 12, 15, 10, 1, 30, tzinfo=timezone.utc)
    m = compute_local_metrics("Привет", start, end)
    assert m.response_time_seconds == 90.0
    assert m.message_length == 6
    assert m.word_count == 1


def test_response_time_none_without_reply():
    start = datetime(2025, 12, 15, 10, 0, tzinfo=timezone.utc)
    m = compute_local_metrics("Привет", start, None)
    assert m.response_time_seconds is None


def test_format_duration():
    assert format_duration(None) == "—"
    assert format_duration(45) == "45 с"
    assert format_duration(600) == "10 мин"
    assert format_duration(7200) == "2 ч"


def test_extract_json_plain():
    assert extract_json('{"score": 8}') == {"score": 8}


def test_extract_json_markdown():
    text = "Вот результат:\n```json\n{\"score\": 7, \"issues\": []}\n```"
    assert extract_json(text) == {"score": 7, "issues": []}


def test_extract_json_list_becomes_issues():
    assert extract_json('[{"category": "toxicity"}]') == {"issues": [{"category": "toxicity"}]}


def test_extract_json_garbage():
    assert extract_json("не JSON вовсе") is None
