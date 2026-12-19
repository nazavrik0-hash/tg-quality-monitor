# -*- coding: utf-8 -*-
"""Тесты HTML-экранирования в сообщениях администратора."""
from app.telegram.admin import HELP_TEXT


def test_help_text_has_no_unescaped_message_id_tag():
    assert "<message_id>" not in HELP_TEXT
    assert "&lt;message_id&gt;" in HELP_TEXT


def test_escape_of_user_text():
    from html import escape

    assert escape("Текст <b>жирный</b>") == "Текст &lt;b&gt;жирный&lt;/b&gt;"
