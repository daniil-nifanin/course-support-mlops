"""Тестовый mock-адаптер LLM для unit-тестов, CI и проверки интерфейса."""

from __future__ import annotations

import re
from collections import deque
from typing import Any, Callable

from app.errors import LLMError
from app.llm.base import BaseLLMAdapter, LLMResponse, LLMUsage, ToolCall


class MockLLMAdapter(BaseLLMAdapter):
    """Управляемый mock-адаптер. Никогда не должен использоваться вместо real при финальном eval."""

    mode = "mock"

    def __init__(
        self,
        responses: list[LLMResponse | Exception] | None = None,
        handler: Callable[[list[dict[str, Any]], list[dict[str, Any]] | None], LLMResponse] | None = None,
        model_name: str = "mock-qwen3.6-27b",
    ) -> None:
        self.model_name = model_name
        self._queue: deque[LLMResponse | Exception] = deque(responses or [])
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        self.calls.append(
            {
                "messages": list(messages),
                "tools": list(tools) if tools else None,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )

        if self._queue:
            item = self._queue.popleft()
            if isinstance(item, Exception):
                raise item
            return item

        if self._handler is not None:
            return self._handler(messages, tools)

        return self._default_response(messages, tools)

    def _default_response(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> LLMResponse:
        """Базовая эвристика mock-ответа (например, для проверки интерфейса tool calling)."""
        last_msg = messages[-1] if messages else {}
        tool_names = {
            t.get("function", {}).get("name")
            for t in (tools or [])
            if isinstance(t, dict)
        }

        if last_msg.get("role") == "user":
            text = str(last_msg.get("content", ""))
            order_match = re.search(r"\b(A-\d+)\b", text, re.IGNORECASE)
            if "get_order_status" in tool_names and order_match:
                return LLMResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id="mock_call_1",
                            name="get_order_status",
                            arguments={"order_id": order_match.group(1).upper()},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=LLMUsage(prompt_tokens=20, completion_tokens=12, total_tokens=32),
                    model=self.model_name,
                )

        if last_msg.get("role") == "tool":
            return LLMResponse(
                content="Данные от инструмента получены (mock-режим).",
                tool_calls=[],
                finish_reason="stop",
                usage=LLMUsage(prompt_tokens=30, completion_tokens=10, total_tokens=40),
                model=self.model_name,
            )

        raise LLMError("В MockLLMAdapter закончились подготовленные ответы для сценария.")
