"""Адаптер подключения к реальному внешнему LLM API (OpenAI-совместимый /chat/completions)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import (
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MAX_TOKENS,
    DEFAULT_LLM_MODEL,
    DEFAULT_LLM_PROVIDER,
    DEFAULT_LLM_TEMPERATURE,
    DEFAULT_LLM_TIMEOUT_SEC,
)
from app.errors import LLMError
from app.llm.base import BaseLLMAdapter, LLMResponse, LLMUsage, ToolCall


@dataclass(frozen=True)
class ProviderConfig:
    """Параметры внешнего LLM API (ключ скрыт из repr для защиты от утечки в логи)."""

    provider: str = DEFAULT_LLM_PROVIDER
    base_url: str = DEFAULT_LLM_BASE_URL
    model: str = DEFAULT_LLM_MODEL
    api_key: str = field(default="", repr=False)
    timeout: float = DEFAULT_LLM_TIMEOUT_SEC
    temperature: float = DEFAULT_LLM_TEMPERATURE
    max_tokens: int = DEFAULT_LLM_MAX_TOKENS

    @classmethod
    def from_env(cls) -> ProviderConfig:
        """Читает настройки из переменных окружения, не раскрывая секреты."""
        return cls(
            provider=os.getenv("LLM_PROVIDER", DEFAULT_LLM_PROVIDER).strip() or DEFAULT_LLM_PROVIDER,
            base_url=os.getenv("LLM_BASE_URL", DEFAULT_LLM_BASE_URL).strip() or DEFAULT_LLM_BASE_URL,
            model=os.getenv("LLM_MODEL", DEFAULT_LLM_MODEL).strip() or DEFAULT_LLM_MODEL,
            api_key=os.getenv("LLM_API_KEY", "").strip(),
            timeout=float(os.getenv("LLM_TIMEOUT", str(DEFAULT_LLM_TIMEOUT_SEC))),
            temperature=float(os.getenv("LLM_TEMPERATURE", str(DEFAULT_LLM_TEMPERATURE))),
            max_tokens=int(os.getenv("LLM_MAX_TOKENS", str(DEFAULT_LLM_MAX_TOKENS))),
        )


def _parse_tool_calls(raw_tool_calls: Any) -> list[ToolCall]:
    """Проверяет формат tool_calls и валидность JSON-аргументов каждого вызова."""
    if raw_tool_calls is None:
        return []
    if not isinstance(raw_tool_calls, list):
        raise LLMError("Неподдерживаемый формат tool_calls в ответе модели (ожидался список).")

    parsed: list[ToolCall] = []
    for idx, item in enumerate(raw_tool_calls):
        if not isinstance(item, dict):
            raise LLMError(f"Некорректный элемент tool_calls[{idx}]: ожидался объект.")

        call_type = item.get("type", "function")
        if call_type != "function":
            raise LLMError(f"Неподдерживаемый тип tool call: {call_type!r}.")

        func = item.get("function")
        if not isinstance(func, dict):
            raise LLMError(f"Отсутствует объект function в tool_calls[{idx}].")

        name = func.get("name")
        if not isinstance(name, str) or not name.strip():
            raise LLMError(f"Отсутствует корректное имя функции в tool_calls[{idx}].")

        raw_args = func.get("arguments", "{}")
        if isinstance(raw_args, dict):
            arguments = raw_args
        elif isinstance(raw_args, str):
            raw_str = raw_args.strip() or "{}"
            try:
                decoded = json.loads(raw_str)
            except json.JSONDecodeError as exc:
                raise LLMError(
                    f"Модель вернула некорректный JSON в аргументах инструмента '{name}'."
                ) from exc
            if not isinstance(decoded, dict):
                raise LLMError(
                    f"Аргументы инструмента '{name}' должны быть JSON-объектом."
                )
            arguments = decoded
        else:
            raise LLMError(
                f"Неподдерживаемый тип аргументов инструмента '{name}' в tool_calls[{idx}]."
            )

        call_id = item.get("id")
        if not isinstance(call_id, str) or not call_id.strip():
            call_id = f"call_{idx + 1}"

        parsed.append(ToolCall(id=call_id, name=name.strip(), arguments=arguments))

    return parsed


def _parse_usage(raw_usage: Any) -> LLMUsage:
    """Извлекает статистику токенов, если поставщик её вернул."""
    if not isinstance(raw_usage, dict):
        return LLMUsage()
    return LLMUsage(
        prompt_tokens=raw_usage.get("prompt_tokens"),
        completion_tokens=raw_usage.get("completion_tokens"),
        total_tokens=raw_usage.get("total_tokens"),
    )


class ProviderLLMAdapter(BaseLLMAdapter):
    """Non-streaming клиент для внешнего OpenAI-совместимого endpoint /chat/completions."""

    mode = "real"

    def __init__(
        self,
        config: ProviderConfig | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = config or ProviderConfig.from_env()
        self.model_name = self.config.model
        self._external_client = client

    def has_api_key(self) -> bool:
        """Безопасная программная проверка наличия ключа без раскрытия значения."""
        return bool(self.config.api_key)

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        if not self.has_api_key():
            raise LLMError(
                "Отсутствует LLM_API_KEY в локальном окружении или файле .env."
            )

        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.config.model,
            "messages": messages,
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": self.config.max_tokens if max_tokens is None else max_tokens,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

        try:
            if self._external_client is not None:
                response = self._external_client.post(url, json=payload, headers=headers)
            else:
                with httpx.Client(timeout=self.config.timeout) as client:
                    response = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"Превышен таймаут ожидания ответа от LLM API ({self.config.timeout} с)."
            ) from exc
        except httpx.RequestError as exc:
            raise LLMError("Сетевая ошибка при обращении к внешнему LLM API.") from exc

        if response.status_code >= 400:
            raise LLMError(f"Внешний LLM API вернул HTTP-ошибку {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("Внешний LLM API вернул некорректный JSON.") from exc

        if not isinstance(data, dict):
            raise LLMError("Неожиданный формат ответа LLM API: ожидался JSON-объект.")

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMError("Ответ LLM API не содержит массива choices.")

        first_choice = choices[0]
        if not isinstance(first_choice, dict):
            raise LLMError("Некорректный формат choices[0] в ответе LLM API.")

        message = first_choice.get("message")
        if not isinstance(message, dict):
            raise LLMError("В ответе LLM API отсутствует объект choices[0].message.")

        # Намеренно игнорируем поля reasoning и reasoning_content, чтобы не логировать
        # и не возвращать их пользователю.
        raw_content = message.get("content")
        if raw_content is not None and not isinstance(raw_content, str):
            raise LLMError("Некорректный тип choices[0].message.content (ожидалась строка).")

        tool_calls = _parse_tool_calls(message.get("tool_calls"))
        cleaned_content = raw_content.strip() if isinstance(raw_content, str) else None
        if cleaned_content == "":
            cleaned_content = None

        if cleaned_content is None and not tool_calls:
            raise LLMError("Модель вернула пустой ответ без текста и без вызовов инструментов.")

        return LLMResponse(
            content=cleaned_content,
            tool_calls=tool_calls,
            finish_reason=first_choice.get("finish_reason"),
            usage=_parse_usage(data.get("usage")),
            model=data.get("model") or self.config.model,
        )
