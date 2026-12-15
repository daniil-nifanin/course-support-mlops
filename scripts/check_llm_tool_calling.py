"""Проверка native tool calling сначала на mock-адаптере, затем на реальном API преподавателя.

Скрипт не обращается к базе shop.db, не выполняет вызываемую функцию и не выводит секреты.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import app.config  # noqa: E402,F401 - загружает .env без вывода его содержимого
from app.errors import LLMError  # noqa: E402
from app.llm.base import BaseLLMAdapter, LLMResponse  # noqa: E402
from app.llm.mock_adapter import MockLLMAdapter  # noqa: E402
from app.llm.provider_adapter import ProviderConfig, ProviderLLMAdapter  # noqa: E402

TEST_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order_status",
            "description": "Возвращает статус заказа по его номеру.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {
                        "type": "string",
                        "description": "Идентификатор заказа, например A-102.",
                    }
                },
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    }
]

TEST_MESSAGES: list[dict[str, Any]] = [
    {
        "role": "system",
        "content": (
            "Ты тестовый ассистент. Обязательно используй инструмент get_order_status, "
            "чтобы проверить статус указанного пользователем заказа."
        ),
    },
    {
        "role": "user",
        "content": "Проверь, пожалуйста, статус заказа A-102 с помощью get_order_status.",
    },
]


def _inspect_response(label: str, response: LLMResponse) -> bool:
    """Проверяет структуру ответа и выводит диагностику без секретов и reasoning."""
    has_tool_calls = bool(response.tool_calls)
    print(f"[{label}] model={response.model}, finish_reason={response.finish_reason}")
    print(f"[{label}] has_content={response.content is not None}, tool_calls_count={len(response.tool_calls)}")
    print(
        f"[{label}] usage: prompt={response.usage.prompt_tokens}, "
        f"completion={response.usage.completion_tokens}, total={response.usage.total_tokens}"
    )

    if not has_tool_calls:
        print(f"[{label}] ОШИБКА: модель не вернула message.tool_calls.")
        return False

    first_call = response.tool_calls[0]
    name_ok = first_call.name == "get_order_status"
    arg_value = first_call.arguments.get("order_id")
    args_ok = isinstance(arg_value, str) and arg_value.strip().upper() == "A-102"
    print(f"[{label}] function_name={first_call.name} (ok={name_ok}), arguments={first_call.arguments} (ok={args_ok})")
    return name_ok and args_ok


def _run_check(label: str, adapter: BaseLLMAdapter) -> bool:
    try:
        response = adapter.chat_completion(messages=TEST_MESSAGES, tools=TEST_TOOLS, temperature=0.0)
    except LLMError as exc:
        print(f"[{label}] Ошибка вызова LLM: {exc}")
        return False
    return _inspect_response(label, response)


def main() -> int:
    print("=== 1. Проверка интерфейса через MockLLMAdapter ===")
    mock_ok = _run_check("mock", MockLLMAdapter())
    if not mock_ok:
        print("[mock] Проверка интерфейса не пройдена.")
        return 1

    print("\n=== 2. Проверка реального API преподавателя (native tool calling) ===")
    config = ProviderConfig.from_env()
    provider = ProviderLLMAdapter(config=config)
    print(f"[real] endpoint={config.base_url.rstrip('/')}/chat/completions, model={config.model}")

    if not provider.has_api_key():
        print("[real] ПРОПУЩЕНО: LLM_API_KEY не задан в .env или переменных окружения.")
        print("[real] Статус поддержки native tool calling: не проверена (отсутствует ключ).")
        return 0

    real_ok = _run_check("real", provider)
    if real_ok:
        print("[real] Статус поддержки native tool calling: ПОДТВЕРЖДЕНА.")
        return 0

    print("[real] Статус поддержки native tool calling: НЕ ПОДТВЕРЖДЕНА или ошибка API.")
    print(
        "[real] Рекомендуемый запасной вариант при отсутствии native tool calling: "
        "структурированный JSON-протокол в тексте ответа модели вида "
        '{"tool": "<name>", "arguments": {...}} с валидацией в Python.'
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
