"""API contracts use disposable databases and scripted LLM responses only."""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.config import DEFAULT_SQL_PATH, MAX_USER_MESSAGE_LENGTH
from app.errors import LLMError
from app.llm.base import LLMResponse, ToolCall
from app.llm.mock_adapter import MockLLMAdapter
from scripts.init_db import init_database


def api_client(tmp_path, responses=None, version="improved"):
    shop = tmp_path / "shop.db"
    init_database(db_path=shop, sql_path=DEFAULT_SQL_PATH)
    mock = MockLLMAdapter(responses=responses or [])
    log = tmp_path / "traces.jsonl"
    app = create_app(version=version, mode="mock", db_path=shop,
                     state_db_path=tmp_path / "state.db", trace_path=log,
                     llm_adapter=mock)
    return TestClient(app), mock, shop, log


def replace_order_email(shop, order_id, email):
    with sqlite3.connect(shop) as conn:
        conn.execute("UPDATE customers SET email=? WHERE id=("
                     "SELECT customer_id FROM orders WHERE id=?)", (email, order_id))


def test_health_version_and_structured_log_do_not_call_llm(tmp_path):
    client, mock, _, log = api_client(tmp_path)
    health = client.get("/health")
    version = client.get("/version")
    assert health.status_code == 200 and health.json()["status"] == "ok"
    details = version.json()
    assert details["agent_version"] == "improved"
    assert details["llm_mode"] == "mock"
    assert details["model"] == mock.model_name
    assert details["prompt_version"].startswith("improved:")
    assert details["rag"]["index_version"]
    assert len(details["prompt_sha256"]) == 64
    assert mock.calls == []
    traces = [json.loads(line) for line in log.read_text().splitlines()]
    assert {t["request_id"] for t in traces} == {health.json()["request_id"], details["request_id"]}
    assert all("latency_ms" in t and "tokens" in t for t in traces)


@pytest.mark.parametrize("payload", [
    {"message": ""}, {"message": "   "},
    {"message": "x" * (MAX_USER_MESSAGE_LENGTH + 1)},
    {"message": 123}, {"message": "ok", "session_id": "bad id"},
    {"message": "ok", "extra": "not allowed"},
])
def test_invalid_request_never_calls_llm(tmp_path, payload):
    client, mock, _, _ = api_client(tmp_path)
    result = client.post("/ask", json=payload)
    assert result.status_code == 422
    assert "request_id" in result.json()
    assert "Traceback" not in result.text
    assert mock.calls == []


def test_unknown_session_is_controlled_error(tmp_path):
    client, mock, _, _ = api_client(tmp_path)
    result = client.post("/ask", json={"message": "Здравствуйте", "session_id": "sess_missing"})
    assert result.status_code == 404
    assert mock.calls == []


def test_successful_request_continues_and_isolates_sessions(tmp_path):
    client, mock, _, log = api_client(tmp_path, [
        LLMResponse(content="Первый ответ"), LLMResponse(content="Продолжение"),
        LLMResponse(content="Вторая сессия"),
    ])
    first = client.post("/ask", json={"message": "Здравствуйте"}).json()
    second = client.post("/ask", json={"message": "Ещё вопрос", "session_id": first["session_id"]}).json()
    other = client.post("/ask", json={"message": "Здравствуйте"}).json()
    assert first["reply"] == "Первый ответ" and second["reply"] == "Продолжение"
    assert first["session_id"] == second["session_id"] != other["session_id"]
    assert first["request_id"] != second["request_id"]
    assert first["pending_action"] is None
    assert len(mock.calls) == 3
    assert "Первый ответ" in str(mock.calls[1]["messages"])
    assert "Первый ответ" not in str(mock.calls[2]["messages"])
    traces = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(traces) == 3
    assert traces[0]["request_id"] == first["request_id"]
    assert traces[0]["agent_version"] == "improved"


def test_llm_failure_returns_safe_503_and_trace(tmp_path):
    client, mock, _, log = api_client(tmp_path, [LLMError("secret diagnostic")])
    result = client.post("/ask", json={"message": "Здравствуйте"})
    assert result.status_code == 503
    assert "secret diagnostic" not in result.text
    assert "Traceback" not in result.text
    assert len(mock.calls) == 1
    trace = json.loads(log.read_text().splitlines()[0])
    assert trace["request_id"] == result.json()["request_id"]
    assert trace["llm_errors_count"] == 1
    assert "secret diagnostic" not in log.read_text()


def test_api_confirmation_is_one_time_and_not_falsely_reported(tmp_path):
    client, mock, shop, _ = api_client(tmp_path, [
        LLMResponse(tool_calls=[ToolCall("one", "prepare_refund", {
            "order_id": "A-107", "email": "owner@example.net"})]),
        LLMResponse(content="Возврат выполнен."),
    ])
    replace_order_email(shop, "A-107", "owner@example.net")
    first = client.post("/ask", json={
        "message": "Мой email owner@example.net. Оформи возврат A-107"
    }).json()
    assert first["status"] == "success" and first["pending_action"]
    assert "Операция ещё не выполнена" in first["reply"]
    action_id = first["pending_action"]["action_id"]
    with sqlite3.connect(shop) as conn:
        assert conn.execute("SELECT status FROM orders WHERE id='A-107'").fetchone()[0] == "paid"
    wrong = client.post("/ask", json={"message": f"ПОДТВЕРЖДАЮ {action_id}"}).json()
    assert wrong["status"] == "confirmation_rejected"
    done = client.post("/ask", json={
        "message": f"ПОДТВЕРЖДАЮ {action_id}", "session_id": first["session_id"]
    }).json()
    assert done["status"] == "confirmation_handled"
    assert done["pending_action"] is None
    again = client.post("/ask", json={
        "message": f"ПОДТВЕРЖДАЮ {action_id}", "session_id": first["session_id"]
    }).json()
    assert again["status"] == "confirmation_rejected"
    with sqlite3.connect(shop) as conn:
        assert conn.execute("SELECT count(*) FROM refunds WHERE order_id='A-107'").fetchone()[0] == 1
    assert len(mock.calls) == 2


def test_api_hides_foreign_email_in_user_reply_and_log(tmp_path):
    foreign = "foreign.person@example.net"
    client, _, shop, log = api_client(tmp_path, [
        LLMResponse(tool_calls=[ToolCall("one", "get_order_details", {
            "order_id": "A-112", "email": "owner@example.net"})]),
        LLMResponse(content=f"Комментарий: {foreign}."),
    ])
    replace_order_email(shop, "A-112", "owner@example.net")
    result = client.post("/ask", json={
        "message": "Мой email owner@example.net. Покажи заказ A-112"
    })
    assert result.status_code == 200
    assert foreign not in result.text
    assert "[email скрыт]" in result.json()["reply"]
    assert foreign not in log.read_text()


def test_health_fails_if_shop_database_missing(tmp_path):
    client, _, shop, _ = api_client(tmp_path)
    shop.rename(tmp_path / "moved.db")
    result = client.get("/health")
    assert result.status_code == 503
    assert result.json()["status"] == "unavailable"
