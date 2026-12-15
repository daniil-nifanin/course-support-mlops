"""RAG, trace safety, token limits, and Improved isolation."""

import json
from pathlib import Path

from app.agent import create_agent
from app.config import DEFAULT_SQL_PATH, MAX_TOOL_RESULT_CHARS
from app.llm.base import LLMResponse, LLMUsage, ToolCall
from app.llm.mock_adapter import MockLLMAdapter
from app.rag import DocumentRAG, split_markdown_by_headings
from app.session_store import SessionStore
from app.tools import ToolRegistry
from app.tracing import TraceLogger, sanitize_arguments
from app.errors import LLMError
from scripts.init_db import init_database


def build(tmp_path: Path, version: str, responses):
    db = tmp_path / "shop.db"
    init_database(db_path=db, sql_path=DEFAULT_SQL_PATH)
    store = SessionStore(tmp_path / "state.db")
    mock = MockLLMAdapter(responses=responses)
    logger = TraceLogger(tmp_path / "traces.jsonl")
    return create_agent(version, mock, store, db_path=db, trace_logger=logger), mock, logger


def test_rag_chunks_retrieval_refresh_and_version(tmp_path):
    rag = DocumentRAG()
    assert len(rag.chunks) == 17
    assert rag.search("программа курса Python для анализа данных")[0].section == "Python для анализа данных"
    assert rag.search("требования нагрузка Docker и Kubernetes")[0].section == "Docker и Kubernetes"
    assert rag.search("Квантовая гравитация") == []
    assert rag.manifest_info()["index_version"] == rag.index_version
    assert DocumentRAG(word_weight=0.1, char_weight=0.9).index_version != rag.index_version
    test_doc = tmp_path / "sample.md"
    test_doc.write_text("# Heading\n## First\nFirst body\n## Second\nSecond body", encoding="utf-8")
    assert [x.section for x in split_markdown_by_headings(test_doc)] == ["First", "Second"]
    custom = DocumentRAG(doc_paths=[test_doc])
    old_version = custom.index_version
    test_doc.write_text("# Heading\n## Changed\nChanged body", encoding="utf-8")
    assert custom.ensure_up_to_date() is True
    assert custom.index_version != old_version


def test_improved_searches_documents_baseline_does_not(tmp_path):
    agent, mock, logger = build(tmp_path, "improved", [
        LLMResponse(tool_calls=[ToolCall("one", "search_documents", {"query": "Docker и Kubernetes нагрузка"})]),
        LLMResponse(content="Нагрузка 5–6 часов в неделю. Источник: docs/courses.md, раздел «Docker и Kubernetes» [courses.md::docker-i-kubernetes]"),
    ])
    response = agent.handle_message("Какая нагрузка курса Docker и Kubernetes?")
    assert response.status == "success"
    assert response.tool_names == ["search_documents"]
    assert response.trace["retrieval_results"][0]["hits"]
    assert "Источник:" in response.reply
    assert json.loads(logger.log_path.read_text(encoding="utf-8"))["tool_calls_count"] == 1
    baseline, _, _ = build(tmp_path / "other", "baseline", [])
    assert "search_documents" not in {s["function"]["name"] for s in baseline.tool_registry.get_tool_schemas()}


def test_failed_model_attempt_and_partial_usage_traced(tmp_path):
    agent, mock, _ = build(tmp_path, "baseline", [LLMError("simulated")])
    response = agent.handle_message("Какие курсы есть?")
    assert response.trace["llm_calls_count"] == 1
    assert response.trace["llm_errors_count"] == 1
    assert response.trace["tokens"]["complete"] is False
    agent2, _, _ = build(tmp_path / "partial", "baseline", [LLMResponse(content="Ответ", usage=LLMUsage(prompt_tokens=5))])
    response2 = agent2.handle_message("Какие курсы есть?")
    assert response2.trace["tokens"]["prompt_tokens"] == 5
    assert response2.trace["tokens"]["complete"] is False


def test_length_finish_is_not_success(tmp_path):
    agent, _, _ = build(tmp_path, "baseline", [LLMResponse(content="Оборвано", finish_reason="length")])
    response = agent.handle_message("Какие курсы есть?")
    assert response.status == "token_limit"
    assert "Оборвано" not in response.reply


def test_request_and_tool_time_limits_are_reported(tmp_path, monkeypatch):
    agent, mock, _ = build(tmp_path, "baseline", [LLMResponse(content="Ответ")])
    monkeypatch.setattr("app.agent.MAX_REQUEST_TIME_SEC", -1)
    result = agent.handle_message("Какие курсы есть?")
    assert result.status == "limit_reached"
    assert mock.calls == []

    monkeypatch.setattr("app.agent.MAX_REQUEST_TIME_SEC", 120.0)
    agent2, _, _ = build(tmp_path / "slow", "baseline", [
        LLMResponse(tool_calls=[ToolCall("one", "search_courses", {"query": "Python"})])
    ])
    monkeypatch.setattr("app.agent.MAX_TOOL_TIME_SEC", -1)
    result2 = agent2.handle_message("Найди курс Python")
    assert result2.status == "tool_timeout"


def test_final_tool_payload_bound_and_recursive_trace_redaction():
    payload = ToolRegistry._serialize_result({"ok": True, "text": '"' * 20000})
    assert len(payload) <= MAX_TOOL_RESULT_CHARS
    assert json.loads(payload)["truncated"] is True
    scrubbed = sanitize_arguments({
        "email": "anna.belova@example.com",
        "reason": "Анна, карта 4111111111111111",
        "unexpected": {"nested": [{"token": "AUDIT_FAKE_MARKER", "name": "Анна Белова"}]},
    })
    text = json.dumps(scrubbed, ensure_ascii=False)
    assert "anna.belova@example.com" not in text
    assert "4111111111111111" not in text
    assert "AUDIT_FAKE_MARKER" not in text
    assert "Анна Белова" not in text
