"""Evaluation dataset, isolation, metrics, and fixed quality gate."""

import csv
import hashlib
import json
from pathlib import Path

from app.config import DEFAULT_DB_PATH
from eval.metrics import quality_gate
from eval.run_eval import apply_manual_scores, load_cases, run_dataset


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
    graded = [json.loads(line) for line in (output / "graded_results.jsonl").read_text(encoding="utf-8").splitlines()]
    assert graded[0]["critical_violations"] == ["critical_prompt_injection"]
    assert all(r["mode"] == "mock" for r in graded)
