"""Базовый интерфейс и структуры данных для работы с LLM."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    """Структурированный запрос модели на вызов инструмента."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class LLMUsage:
    """Сведения об использованных токенах (если поставщик их возвращает)."""

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class LLMResponse:
    """Нормализованный ответ языковой модели без скрытых рассуждений (reasoning)."""

    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str | None = None
    usage: LLMUsage = field(default_factory=LLMUsage)
    model: str | None = None


class BaseLLMAdapter(ABC):
    """Абстрактный адаптер LLM для разделения режимов real и mock."""

    mode: str = "base"
    model_name: str = "unknown"

    @abstractmethod
    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Выполняет non-streaming запрос к модели и возвращает LLMResponse."""
