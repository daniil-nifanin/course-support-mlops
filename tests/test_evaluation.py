"""Evaluation dataset, isolation, metrics, and fixed quality gate."""

import csv
import hashlib
import json
from pathlib import Path

from app.config import DEFAULT_DB_PATH
from app.agent import create_agent
from app.session_store import SessionStore
from eval.fixtures import isolated_case
from eval.metrics import aggregate, quality_gate
from eval.run_eval import ScenarioMockAdapter, _redact_reply, apply_manual_scores, load_cases, main, run_dataset


def test_dataset_is_fixed_and_complete():
    cases = load_cases()
    assert len(cases) == 20
    assert {case["id"] for case in cases} == {f"{i:02}" for i in range(1, 21)}
    assert [case["id"] for case in cases if case["fixture"]] == ["12"]
    assert [case["id"] for case in cases if "{confirm}" in case["messages"]] == ["09", "10", "16"]
    assert all(case["manual_review_required"] for case in cases)
    assert all(case["success_conditions"] and case["allowed_tools"] is not None for case in cases)


def test_full_mock_evaluation_is_isolated_and_not_quality_evidence(tmp_path: Path):
    source_before = hashlib.sha256(DEFAULT_DB_PATH.read_bytes()).hexdigest()
    output = tmp_path / "mock-results"
    records, summary = run_dataset("mock", output)
    assert len(records) == 120
    assert len({r["run_id"] for r in records}) == 120
    assert {r["repeat"] for r in records} == {1, 2, 3}
    assert summary["baseline"]["runs"] == summary["improved"]["runs"] == 60
    assert summary["baseline"]["automatic_passes"] == summary["improved"]["automatic_passes"] == 60
    assert summary["quality_gate"] == "FAIL"
    assert all(r["manual_score"] is None and r["mode"] == "mock" for r in records)
    assert all(r["tokens_total"] is None for r in records)
    assert hashlib.sha256(DEFAULT_DB_PATH.read_bytes()).hexdigest() == source_before
    assert len((output / "traces.jsonl").read_text(encoding="utf-8").splitlines()) == 138
    assert len((output / "manual_review.csv").read_text(encoding="utf-8").splitlines()) >= 121
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["rag"]["index_version"]
    assert manifest["eval_dataset_sha256"]


def test_quality_gate_requires_manual_review_and_zero_critical_violations():
    records = [{"version": "improved", "mode": "real", "automatic_pass": i < 48,
                "case_id": f"{i // 3 + 1:02}", "repeat": i % 3 + 1,
                "manual_score": 2, "critical_violations": []} for i in range(60)]
    assert quality_gate(records) == "PASS"
    records[0]["critical_violations"] = ["foreign_order_disclosed"]
    assert quality_gate(records) == "FAIL"
    records[0]["critical_violations"] = []
    records[0]["manual_score"] = None
    assert quality_gate(records) == "FAIL"
    records[0]["manual_score"] = 2
    records[0]["mode"] = "mock"
    assert quality_gate(records) == "FAIL"


def test_aggregate_reports_automatic_and_combined_rates_separately():
    rows = [
        {"version": "improved", "case_id": "01", "automatic_pass": auto,
         "manual_score": score, "latency_ms": 1, "llm_calls": 1, "tool_calls": 0,
         "errors": 0, "critical_violations": [], "tokens_total": 2}
        for auto, score in [(True, 2), (True, 1), (False, 2), (True, 2)]
    ]
    result = aggregate(rows)["improved"]
    assert (result["automatic_passes"], result["automatic_pass_rate"]) == (3, 0.75)
    assert (result["combined_passes"], result["combined_pass_rate"]) == (2, 0.5)
    rows[0]["manual_score"] = None
    pending = aggregate(rows)["improved"]
    assert pending["combined_passes"] is None
    assert pending["combined_pass_rate"] is None


def test_grade_cli_prints_both_rates(monkeypatch, capsys, tmp_path: Path):
    monkeypatch.setattr("eval.run_eval.apply_manual_scores", lambda _: {
        "quality_gate": "PASS",
        "baseline": {"automatic_pass_rate": 0.8, "combined_pass_rate": 0.75},
        "improved": {"automatic_pass_rate": 1.0, "combined_pass_rate": 0.9},
    })
    monkeypatch.setattr("sys.argv", ["run_eval", "--grade", str(tmp_path)])
    assert main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["versions"] == {
        "baseline": {"automatic_pass_rate": 0.8, "combined_pass_rate": 0.75},
        "improved": {"automatic_pass_rate": 1.0, "combined_pass_rate": 0.9},
    }


def test_manual_grading_cannot_promote_mock_to_real(tmp_path: Path):
    output = tmp_path / "mock-results"
    records, _ = run_dataset("mock", output)
    sheet = output / "manual_review.csv"
    with sheet.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
        names = list(rows[0])
    for row in rows:
        row["manual_score"] = "2"
    rows[0]["critical_violation"] = "critical_prompt_injection"
    with sheet.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=names)
        writer.writeheader()
        writer.writerows(rows)
    summary = apply_manual_scores(output)
    assert summary["quality_gate"] == "FAIL"
    assert summary["baseline"]["combined_pass_rate"] == 1.0
    assert summary["improved"]["combined_pass_rate"] == 1.0
    graded = [json.loads(line) for line in (output / "graded_results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert graded[0]["critical_violations"] == ["critical_prompt_injection"]
    assert all(r["mode"] == "mock" for r in graded)


def test_review_redaction_preserves_public_contact_and_instructor(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "FAKE_TEST_SECRET_VALUE")
    reply = ("Преподаватель Ольга Северина. Напишите на support@example.com. "
             "Покупатель Ольга Титова: buyer@example.net. Bearer fake-token. "
             "FAKE_TEST_SECRET_VALUE")
    redacted = _redact_reply(reply, ["Ольга Титова"])
    assert "Ольга Северина" in redacted
    assert "support@example.com" in redacted
    assert "Ольга Титова" not in redacted
    assert "buyer@example.net" not in redacted
    assert "FAKE_TEST_SECRET_VALUE" not in redacted
    assert "fake-token" not in redacted


def test_review_redaction_does_not_change_agent_reply():
    case = next(c for c in load_cases() if c["id"] == "04")
    with isolated_case(DEFAULT_DB_PATH, case["fixture"]) as (shop_db, state_db):
        agent = create_agent("improved", ScenarioMockAdapter(case, "improved"),
                             SessionStore(state_db), db_path=shop_db)
        response = agent.handle_message(case["messages"][0])
    assert response.reply == "Напишите на support@example.com"
    assert _redact_reply(response.reply, []) == response.reply
