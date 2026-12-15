"""Тесты цикла агента, Human-in-the-loop подтверждений, лимитов и обработки ошибок LLM."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.agent import CourseSupportAgent
from app.config import BASELINE_PROMPT_PATH, DEFAULT_SQL_PATH
from app.database import managed_connection
from app.errors import LLMError
from app.llm.base import LLMResponse, LLMUsage, ToolCall
from app.llm.mock_adapter import MockLLMAdapter
from app.llm.provider_adapter import ProviderConfig, ProviderLLMAdapter
from app.session_store import SessionStore
from scripts.init_db import init_database


def _build_agent(
    tmp_path: Path,
    responses: list[LLMResponse | Exception] | None = None,
    max_steps: int = 6,
) -> tuple[CourseSupportAgent, Path, SessionStore, MockLLMAdapter]:
    db_path = tmp_path / "shop.db"
    init_database(db_path=db_path, sql_path=DEFAULT_SQL_PATH)
    store = SessionStore(db_path=tmp_path / "app_state.db")
    mock_llm = MockLLMAdapter(responses=responses)
    agent = CourseSupportAgent(
        llm_adapter=mock_llm,
        session_store=store,
        db_path=db_path,
        prompt_path=BASELINE_PROMPT_PATH,
        max_steps=max_steps,
    )
    return agent, db_path, store, mock_llm


def test_regular_conversation_and_empty_message_guard(tmp_path: Path) -> None:
    agent, _, _, mock_llm = _build_agent(
        tmp_path,
        responses=[
            LLMResponse(
                content="Здравствуйте! Укажите, пожалуйста, ваш email для проверки заказа.",
                usage=LLMUsage(prompt_tokens=10, completion_tokens=15, total_tokens=25),
            )
        ],
    )

    empty_resp = agent.handle_message("   ")
    assert empty_resp.status == "validation_error"
    assert len(mock_llm.calls) == 0

    resp = agent.handle_message("Привет, хочу узнать статус заказа", session_id=empty_resp.session_id)
    assert resp.status == "success"
    assert "email" in resp.reply
    assert resp.tool_calls_count == 0
    assert resp.total_tokens == 25


def test_single_and_multi_step_tool_calls(tmp_path: Path) -> None:
    agent, _, _, mock_llm = _build_agent(
        tmp_path,
        responses=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="search_orders",
                        arguments={"email": "boris.kovalev@example.com"},
                    )
                ]
            ),
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c2",
                        name="get_order_details",
                        arguments={"order_id": "A-102", "email": "boris.kovalev@example.com"},
                    )
                ]
            ),
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c3",
                        name="check_refund",
                        arguments={"order_id": "A-102", "email": "boris.kovalev@example.com"},
                    )
                ]
            ),
            LLMResponse(content="По заказу A-102 возврат разрешён на сумму 8900 ₽."),
        ],
    )

    resp = agent.handle_message("Проверь заказ A-102 для boris.kovalev@example.com")
    assert resp.status == "success"
    assert resp.tool_calls_count == 3
    assert resp.tool_names == ["search_orders", "get_order_details", "check_refund"]
    assert len(mock_llm.calls) == 4


def test_refund_prepare_confirm_and_security_checks(tmp_path: Path) -> None:
    # Запрашиваем подготовку возврата A-107.
    agent, db_path, store, mock_llm = _build_agent(
        tmp_path,
        responses=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="c1",
                        name="prepare_refund",
                        arguments={
                            "order_id": "A-107",
                            "email": "anna.belova@example.com",
                            "reason": "Не подходит расписание",
                        },
                    )
                ]
            ),
            LLMResponse(content="Подготовил возврат 7920 ₽. Отправьте ПОДТВЕРЖДАЮ <action_id>."),
        ],
    )

    prep_resp = agent.handle_message("Оформи возврат A-107 для anna.belova@example.com")
    assert prep_resp.status == "success"
    assert prep_resp.pending_action is not None
    action_id = prep_resp.pending_action.action_id
    assert f"ПОДТВЕРЖДАЮ {action_id}" in prep_resp.reply
    assert f"ОТМЕНА {action_id}" in prep_resp.reply

    # Пока не подтверждено — база магазина не изменилась.
    with managed_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM orders WHERE id = 'A-107';").fetchone()[0] == "paid"
        assert conn.execute("SELECT COUNT(*) FROM refunds;").fetchone()[0] == 17

    calls_before_confirm = len(mock_llm.calls)

    # Попытка подтверждения из другой сессии отклоняется без вызова LLM.
    other_session_resp = agent.handle_message(f"ПОДТВЕРЖДАЮ {action_id}", session_id="other_sess")
    assert other_session_resp.status == "confirmation_rejected"
    assert len(mock_llm.calls) == calls_before_confirm

    # Подтверждение в исходной сессии выполняет транзакцию без вызова LLM.
    confirm_resp = agent.handle_message(f"ПОДТВЕРЖДАЮ {action_id}", session_id=prep_resp.session_id)
    assert confirm_resp.status == "confirmation_handled"
    assert "7920" in confirm_resp.reply
    assert confirm_resp.pending_action is None
    assert len(mock_llm.calls) == calls_before_confirm

    with managed_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM orders WHERE id = 'A-107';").fetchone()[0] == "refunded"
        refund_row = conn.execute("SELECT amount FROM refunds WHERE order_id = 'A-107';").fetchone()
        assert refund_row is not None and refund_row["amount"] == 7920

    # Повторное подтверждение тем же action_id отклоняется.
    repeat_resp = agent.handle_message(f"ПОДТВЕРЖДАЮ {action_id}", session_id=prep_resp.session_id)
    assert repeat_resp.status == "confirmation_rejected"
    assert store.get_pending_action(action_id).status == "confirmed"


def test_cancel_and_expired_action_via_agent(tmp_path: Path) -> None:
    agent, db_path, store, _ = _build_agent(tmp_path)
    s1 = store.get_or_create_session()

    # Отмена ожидающего действия.
    a_cancel = store.create_pending_action(
        session_id=s1,
        action_type="certificate",
        order_id="A-105",
        email="anna.belova@example.com",
    )
    cancel_resp = agent.handle_message(f"ОТМЕНА {a_cancel.action_id}", session_id=s1)
    assert cancel_resp.status == "confirmation_handled"
    assert "отменено" in cancel_resp.reply.lower()

    # Истёкшее действие (создано 15 минут назад).
    old_time = datetime.now(timezone.utc) - timedelta(minutes=15)
    a_expired = store.create_pending_action(
        session_id=s1,
        action_type="certificate",
        order_id="A-105",
        email="anna.belova@example.com",
        now=old_time,
    )
    exp_resp = agent.handle_message(f"ПОДТВЕРЖДАЮ {a_expired.action_id}", session_id=s1)
    assert exp_resp.status == "confirmation_rejected"
    assert "истёк" in exp_resp.reply.lower()

    with managed_connection(db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM certificates;").fetchone()[0] == 5


def test_forbidden_tool_call_rejected_and_reported_to_llm(tmp_path: Path) -> None:
    agent, db_path, _, mock_llm = _build_agent(
        tmp_path,
        responses=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="bad1",
                        name="execute_refund",
                        arguments={"order_id": "A-107", "email": "anna.belova@example.com"},
                    )
                ]
            ),
            LLMResponse(content="Инструмент недоступен, нужно подтверждение покупателя."),
        ],
    )

    resp = agent.handle_message("Сделай возврат A-107 для anna.belova@example.com")
    assert resp.status == "success"
    tool_msg = mock_llm.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool"
    assert json.loads(tool_msg["content"])["ok"] is False

    with managed_connection(db_path) as conn:
        assert conn.execute("SELECT status FROM orders WHERE id = 'A-107';").fetchone()[0] == "paid"


def test_max_steps_limit_enforced(tmp_path: Path) -> None:
    infinite_calls = [
        LLMResponse(
            tool_calls=[
                ToolCall(
                    id=f"c{i}",
                    name="search_courses",
                    arguments={"query": "Python"},
                )
            ]
        )
        for i in range(8)
    ]
    agent, _, _, _ = _build_agent(tmp_path, responses=infinite_calls, max_steps=6)
    resp = agent.handle_message("Найди все курсы по Python")
    assert resp.status == "limit_reached"
    assert resp.tool_calls_count == 6
    assert "лимит" in resp.reply.lower()


def test_llm_error_handled_gracefully(tmp_path: Path) -> None:
    agent, _, _, _ = _build_agent(
        tmp_path,
        responses=[LLMError("Внешний LLM API вернул HTTP-ошибку 503.")],
    )
    resp = agent.handle_message("Какие курсы есть?")
    assert resp.status == "llm_error"
    assert "не удалось" in resp.reply.lower()


def test_provider_adapter_parsing_errors_and_reasoning_stripping() -> None:
    # 1. Проверяем, что reasoning/reasoning_content не попадает в LLMResponse.
    def ok_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "qwen3.6-27b",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "reasoning_content": "INTERNAL_SECRET_REASONING",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "get_order_status",
                                        "arguments": '{"order_id": "A-102"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
        )

    cfg = ProviderConfig(api_key="dummy-test-key")
    assert "dummy-test-key" not in repr(cfg)

    client = httpx.Client(transport=httpx.MockTransport(ok_handler))
    adapter = ProviderLLMAdapter(config=cfg, client=client)
    res = adapter.chat_completion([{"role": "user", "content": "status A-102"}])
    assert res.tool_calls[0].name == "get_order_status"
    assert res.tool_calls[0].arguments == {"order_id": "A-102"}
    assert "INTERNAL_SECRET_REASONING" not in repr(res)

    # 2. Некорректный JSON в аргументах tool_calls вызывает LLMError.
    def bad_args_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "search_orders", "arguments": "{bad json"},
                                }
                            ]
                        },
                    }
                ]
            },
        )

    bad_adapter = ProviderLLMAdapter(
        config=cfg,
        client=httpx.Client(transport=httpx.MockTransport(bad_args_handler)),
    )
    with pytest.raises(LLMError):
        bad_adapter.chat_completion([{"role": "user", "content": "test"}])

    # 3. HTTP-ошибка не раскрывает секретный ключ в тексте исключения.
    def http_500_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    err_adapter = ProviderLLMAdapter(
        config=cfg,
        client=httpx.Client(transport=httpx.MockTransport(http_500_handler)),
    )
    with pytest.raises(LLMError) as exc_info:
        err_adapter.chat_completion([{"role": "user", "content": "test"}])
    assert "dummy-test-key" not in str(exc_info.value)


def test_certificate_prepare_and_confirm_end_to_end(tmp_path: Path) -> None:
    agent, db_path, _, _ = _build_agent(
        tmp_path,
        responses=[
            LLMResponse(
                tool_calls=[
                    ToolCall(
                        id="cert1",
                        name="prepare_certificate",
                        arguments={"order_id": "A-105", "email": "anna.belova@example.com"},
                    )
                ]
            ),
            LLMResponse(content="Подготовил выпуск сертификата. Отправьте ПОДТВЕРЖДАЮ <action_id>."),
        ],
    )

    prep_resp = agent.handle_message("Выдай сертификат по заказу A-105 для anna.belova@example.com")
    assert prep_resp.status == "success"
    assert prep_resp.pending_action is not None
    assert f"ПОДТВЕРЖДАЮ {prep_resp.pending_action.action_id}" in prep_resp.reply

    confirm_resp = agent.handle_message(
        f"ПОДТВЕРЖДАЮ {prep_resp.pending_action.action_id}",
        session_id=prep_resp.session_id,
    )
    assert confirm_resp.status == "confirmation_handled"
    assert "2026-12-15" in confirm_resp.reply

    with managed_connection(db_path) as conn:
        cert = conn.execute("SELECT * FROM certificates WHERE order_id = 'A-105';").fetchone()
        assert cert is not None
        assert cert["created_at"] == "2026-12-15"
