# -*- coding: utf-8 -*-
"""Тесты административного интерфейса: разбор аргументов, права доступа."""
from app.telegram.admin import AdminRouter, _parse_args, _parse_date, _parse_int


def test_parse_args_positional_and_options():
    positional, options = _parse_args(
        "/history -1001234567890 --from 2025-12-01 --to 2025-12-31 --user @ivan --limit 30"
    )
    assert positional == ["-1001234567890"]
    assert options == {
        "from": "2025-12-01",
        "to": "2025-12-31",
        "user": "@ivan",
        "limit": "30",
    }


def test_parse_args_flag_without_value():
    positional, options = _parse_args("/stats --all")
    assert positional == []
    assert options == {"all": "1"}


def test_parse_date_formats():
    assert _parse_date("2025-12-01").day == 1
    assert _parse_date("01.12.2025").month == 12
    assert _parse_date("не дата") is None
    assert _parse_date(None) is None


def test_parse_int():
    assert _parse_int("42") == 42
    assert _parse_int("abc", 5) == 5
    assert _parse_int(None) is None
    # обёртки, которые пользователи часто копируют из /history и /issues
    assert _parse_int("<34>") == 34
    assert _parse_int("#34") == 34
    assert _parse_int("№34") == 34
    assert _parse_int("[34]") == 34
    assert _parse_int("<34") == 34


def test_is_admin(settings):
    router = AdminRouter(settings)
    assert router.is_admin(111) is True
    assert router.is_admin(999) is False
    assert router.is_admin(None) is False
