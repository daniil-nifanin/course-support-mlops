"""Stage-8A monitoring, feedback and rollback use disposable state and mock LLM."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.feedback import CRITICAL_CODES, FeedbackStore
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter
from app.monitoring import report
from app.tracing import TraceBuilder, TraceLogger
from eval.metrics import CRITICAL_CODES as EVAL_CRITICAL_CODES
from pipeline import rollback
from scripts.init_db import init_database


def test_feedback_links_only_the_same_session_and_does_not_call_llm(tmp_path):
    assert CRITICAL_CODES == EVAL_CRITICAL_CODES
    shop = tmp_path / "shop.db"
    init_database(db_path=shop)
    adapter = MockLLMAdapter(responses=[LLMResponse(content="Проверенный ответ"),
                                         LLMResponse(content="Другой ответ")])
    trace = tmp_path / "traces.jsonl"
    feedback_db = tmp_path / "feedback.db"
    app = create_app(mode="mock", db_path=shop, state_db_path=tmp_path / "state.db",
                     trace_path=trace, feedback_db_path=feedback_db, llm_adapter=adapter)
    client = TestClient(app)
    answer = client.post("/ask", json={"message": "Здравствуйте"}).json()
    other = client.post("/ask", json={"message": "Здравствуйте"}).json()
    payload = {"request_id": answer["request_id"], "session_id": answer["session_id"],
               "rating": 1, "category": "clarity"}
    assert client.post("/feedback", json={**payload, "session_id": "unknown_session"}).status_code == 404
    assert client.post("/feedback", json={**payload, "session_id": other["session_id"]}).status_code == 404
    assert client.post("/feedback", json={**payload, "rating": 3}).status_code == 422
    assert client.post("/feedback", json=payload).json()["status"] == "recorded"
    assert client.post("/feedback", json=payload).status_code == 409
    assert len(adapter.calls) == 2
    rows = FeedbackStore(feedback_db).rows()
    assert len(rows) == 1 and rows[0]["request_id"] == answer["request_id"]
    assert rows[0]["rating"] == 1 and rows[0]["reviewer_score"] is None
    assert "Проверенный ответ" not in feedback_db.read_bytes().decode("utf-8", errors="ignore")


@pytest.mark.parametrize("error_count,success_rate", [(3, 0.85), (5, 0.75)])
def test_monitoring_signals_and_separates_answer_quality(tmp_path, error_count, success_rate):
    log = tmp_path / "traces.jsonl"
    logger = TraceLogger(log)
    first = None
    for i in range(20):
        builder = TraceBuilder(session_id="session", agent_version="improved",
                               prompt_version="improved:test", model="mock", llm_mode="mock")
        builder.record_llm_attempt()
        builder.record_llm_call(2, 3, 5)
        if i < error_count:
            builder.record_llm_error()
        row = builder.build("llm_error" if i < error_count else "success", 100 + i)
        logger.write(row)
        if i == 0:
            first = row
    store = FeedbackStore(tmp_path / "feedback.db")
    store.submit(first["request_id"], 0, "safety", first)
    store.review(first["request_id"], 0, "critical_prompt_injection")
    result = report(log, mode="mock", feedback_db=store.db_path)
    assert result["trace_count"] == 20
    assert result["technical_success_rate"] == success_rate
    assert result["technical_error_rate"] == pytest.approx(1 - success_rate)
    assert result["llm_errors"] == error_count and result["tool_calls"] == 0
    assert result["tokens_observed_total"] == 100
    assert result["token_complete_requests"] == 20 - error_count
    assert result["answer_quality"]["reviewed_score_2_rate"] == 0
    assert result["answer_quality"]["critical_incidents_reviewed"] == 1
    assert "technical_errors_above_10pct_last20" in result["signals"]
    assert "critical_security_incident_investigate_immediately" in result["signals"]
    assert ("technical_success_below_80pct_last20" in result["signals"]) == (error_count == 5)
    assert report(log, mode="real", feedback_db=store.db_path)["trace_count"] == 0
    with pytest.raises(ValueError, match="already reviewed"):
        store.review(first["request_id"], 2)
    with pytest.raises(ValueError, match="Unknown critical"):
        store.review(first["request_id"], 1, "unapproved_code")


def _active() -> dict:
    return {"release_id": "original-release", "agent_version": "improved",
            "registry_model": "course_support_agent", "registry_version": 2,
            "mlflow_run_id": "improved-run", "measured_git_commit": "commit",
            "source_eval_id": "pipeline:measured", "pipeline_mode": "real"}


def test_baseline_rollback_and_exact_restore(tmp_path, monkeypatch):
    path = tmp_path / "active.json"
    receipts = tmp_path / "receipts"
    path.write_text(json.dumps(_active()))
    monkeypatch.setattr(rollback, "_verified_runs", lambda *_: (None, "baseline-run"))
    monkeypatch.setattr(rollback, "_verified_improved", lambda *_: None)
    monkeypatch.setattr(rollback, "_same_measured_behavior", lambda *_: None)
    monkeypatch.setattr(rollback, "_smoke", lambda *_: None)
    result = rollback.switch_to_baseline(active_path=path, receipts_root=receipts,
                                         rollback_id="rollback-test")
    baseline = json.loads(path.read_text())
    assert result["status"] == "BASELINE_ACTIVE"
    assert baseline["agent_version"] == "baseline"
    assert baseline["registry_role"] == "source_archive"
    assert baseline["mlflow_run_id"] == "baseline-run"
    assert rollback.switch_to_baseline(active_path=path, receipts_root=receipts,
                                       rollback_id="rollback-test") == result
    calls = 0

    def fail_restore(_path: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("controlled restore failure")

    monkeypatch.setattr(rollback, "_smoke", fail_restore)
    with pytest.raises(RuntimeError, match="controlled restore"):
        rollback.restore_improved("rollback-test", active_path=path, receipts_root=receipts)
    assert json.loads(path.read_text()) == baseline
    monkeypatch.setattr(rollback, "_smoke", lambda *_: None)
    restored = rollback.restore_improved("rollback-test", active_path=path,
                                         receipts_root=receipts)
    assert restored["status"] == "IMPROVED_RESTORED"
    assert json.loads(path.read_text()) == _active()
    assert rollback.restore_improved("rollback-test", active_path=path,
                                     receipts_root=receipts) == restored


def test_rollback_smoke_failure_preserves_active_release(tmp_path, monkeypatch):
    path = tmp_path / "active.json"
    path.write_text(json.dumps(_active()))
    before = json.loads(path.read_text())
    monkeypatch.setattr(rollback, "_verified_runs", lambda *_: (None, "baseline-run"))
    monkeypatch.setattr(rollback, "_same_measured_behavior", lambda *_: None)
    calls = 0

    def fail_second(_path: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("controlled smoke failure")

    monkeypatch.setattr(rollback, "_smoke", fail_second)
    with pytest.raises(RuntimeError, match="controlled"):
        rollback.switch_to_baseline(active_path=path, receipts_root=tmp_path / "receipts",
                                    rollback_id="rollback-fail")
    assert json.loads(path.read_text()) == before
    assert not (tmp_path / "receipts" / "rollback-fail" / "switch.json").exists()
