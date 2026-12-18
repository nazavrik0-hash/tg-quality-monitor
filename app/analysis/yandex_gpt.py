# -*- coding: utf-8 -*-
"""Клиент Yandex GPT (Yandex Cloud AI Studio, OpenAI-совместимый API)."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from app.config import Settings


class YandexGPTError(RuntimeError):
    """Ошибка обращения к Yandex GPT."""


@dataclass
class ChatGPT:
    """Ответ модели: текст и (опционально) распарсенный JSON."""

    content: str
    parsed: Optional[Dict[str, Any]] = None
    raw: Dict[str, Any] = field(default_factory=dict)


class YandexGPTClient:
    """Минимальный клиент OpenAI-совместимого API Yandex Cloud AI Studio.

    Документация: https://yandex.cloud/ru/docs/ai-studio/concepts/api
    POST https://llm.api.cloud.yandex.net/v1/chat/completions
    Заголовки: Authorization: Api-Key <ключ>, x-folder-id: <folder_id>
    Модель:    gpt://<folder_id>/yandexgpt/latest  (или yandexgpt-5)
    """

    def __init__(
        self,
        settings: Settings,
        *,
        client: Optional[httpx.Client] = None,
        timeout: Optional[float] = None,
    ) -> None:
        self.settings = settings
        self.timeout = timeout or settings.yandex_timeout
        self._client = client
        self._own_client = client is None

    # ------------------------------------------------------------------
    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout)
        return self._client

    def close(self) -> None:
        if self._own_client and self._client is not None:
            self._client.close()
            self._client = None

    # ------------------------------------------------------------------
    def complete(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        json_mode: bool = True,
    ) -> ChatGPT:
        """Один запрос к модели. Возвращает ChatGPT с текстом ответа."""
        if not self.settings.yandex_configured:
            raise YandexGPTError(
                "Yandex GPT не настроен: задайте YANDEX_API_KEY и YANDEX_FOLDER_ID в .env"
            )

        payload: Dict[str, Any] = {
            "model": self.settings.yandex_model_uri,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {
            "Authorization": f"Api-Key {self.settings.yandex_api_key}",
            "x-folder-id": self.settings.yandex_folder_id,
            "Content-Type": "application/json",
        }
        client = self._get_client()
        try:
            response = client.post(
                self.settings.yandex_api_url, json=payload, headers=headers
            )
        except httpx.HTTPError as exc:  # сеть, таймаут
            raise YandexGPTError(f"Ошибка сети при запросе к Yandex GPT: {exc}") from exc

        if response.status_code >= 400:
            raise YandexGPTError(
                f"Yandex GPT вернул ошибку {response.status_code}: {response.text[:500]}"
            )

        data = response.json()
        content = self._extract_content(data)
        parsed = extract_json(content) if json_mode else None
        return ChatGPT(content=content, parsed=parsed, raw=data)

    @staticmethod
    def _extract_content(data: Dict[str, Any]) -> str:
        try:
            message = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise YandexGPTError(f"Неожиданный формат ответа Yandex GPT: {data}") from exc
        if isinstance(message, list):
            # часть моделей возвращает content как список частей
            return "".join(
                part.get("text", "") if isinstance(part, dict) else str(part)
                for part in message
            )
        return str(message)


def extract_json(text: str) -> Optional[Dict[str, Any]]:
    """Извлекает JSON-объект из текста ответа модели (даже в ```json ...```)."""
    if not text:
        return None
    text = text.strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
        if isinstance(value, list):
            return {"issues": value}
    except json.JSONDecodeError:
        pass

    # убираем markdown-обёртку
    match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if match:
        candidate = match.group(1).strip()
        try:
            value = json.loads(candidate)
            if isinstance(value, dict):
                return value
            if isinstance(value, list):
                return {"issues": value}
        except json.JSONDecodeError:
            pass

    # ищем первый { ... } с балансом скобок
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escape = False
        for idx in range(start, len(text)):
            ch = text[idx]
            if in_string:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start: idx + 1]
                    try:
                        value = json.loads(candidate)
                        if isinstance(value, dict):
                            return value
                    except json.JSONDecodeError:
                        pass
                    break
        start = text.find("{", start + 1)
    return None


class MockYandexGPTClient:
    """Заглушка клиента для тестов (без обращения к сети)."""

    def __init__(self, response: Optional[Dict[str, Any]] = None, fail: bool = False) -> None:
        self.response = response
        self.fail = fail
        self.calls: List[Dict[str, Any]] = []

    def complete(self, *, system: str, user: str, **kwargs: Any) -> ChatGPT:
        self.calls.append({"system": system, "user": user, **kwargs})
        if self.fail:
            raise YandexGPTError("mock failure")
        payload = json.dumps(self.response or DEFAULT_MOCK_RESPONSE, ensure_ascii=False)
        return ChatGPT(content=payload, parsed=self.response or DEFAULT_MOCK_RESPONSE, raw={})

    def close(self) -> None:
        return None


DEFAULT_MOCK_RESPONSE: Dict[str, Any] = {
    "correctness": 8,
    "style": 8,
    "politeness": 8,
    "toxicity": 1,
    "compliance": 8,
    "score": 8,
    "summary": "Нейтральное деловое сообщение без нарушений.",
    "issues": [],
}
