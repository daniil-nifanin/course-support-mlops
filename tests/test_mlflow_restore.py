"""Offline restoration of all measured runs and both Registry versions."""

from __future__ import annotations

import copy
import hashlib
import json
import re

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.mlflow_restore import (FINAL_EXPORT, FINAL_SOURCE, HISTORY_PATH, PROVENANCE,
                                load_final_export, restore_all, verify_all)
from app.mlflow_tracking import configure_store
from scripts.init_db import init_database


def test_final_export_is_complete_real_and_contains_no_customer_text():
    entry = load_final_export()
    assert entry["id"] == FINAL_SOURCE
    assert entry["quality_gate"] == "PASS"
    assert len(entry["records"]) == 120
    assert entry["aggregate"]["improved"]["automatic_pass_rate"] == 1.0
    assert entry["aggregate"]["improved"]["combined_pass_rate"] == 0.95
    assert entry["aggregate"]["improved"]["tokens_total"] == 318697
    assert len(entry["trace_examples"]) == 4
    data = FINAL_EXPORT.read_text() + PROVENANCE.read_text()
    assert not re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", data)
    for forbidden in ("reply_for_review", "session_id", "request_id", "reasoning_content",
                      "LLM_API_KEY", "Bearer "):
        assert forbidden not in data


def test_tampered_final_export_and_provenance_are_rejected(tmp_path):
    raw = json.loads(FINAL_EXPORT.read_text())
    provenance = json.loads(PROVENANCE.read_text())
    altered = tmp_path / "final.json"
    altered.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="source hash mismatch"):
        load_final_export(altered)

    cases = []
    missing = copy.deepcopy(raw)
    missing["records"].pop()
    cases.append(missing)
    score = copy.deepcopy(raw)
    graded = next(row for row in score["records"] if row["automatic_pass"] and row["manual_score"] == 2)
    graded["manual_score"] = 0
    cases.append(score)
    injection = copy.deepcopy(raw)
    injection["records"][0]["automatic_issues"] = ["foreign@example.com"]
    cases.append(injection)
    for case in cases:
        altered.write_text(json.dumps(case))
        checked = tmp_path / "provenance.json"
        amended = copy.deepcopy(provenance)
        amended["final_export_sha256"] = hashlib.sha256(altered.read_bytes()).hexdigest()
        checked.write_text(json.dumps(amended))
        with pytest.raises((ValueError, KeyError)):
            load_final_export(altered, provenance_path=checked, history_path=HISTORY_PATH)


@pytest.fixture(scope="module")
def restored(tmp_path_factory):
    root = tmp_path_factory.mktemp("all-eight-mlflow-runs")
    store = root / "mlflow"
    pointer = root / "active_version.json"
    result = restore_all(store, active_path=pointer)
    return root, store, pointer, result


def test_restore_eight_runs_and_two_versions_with_original_links(restored):
    _, store, pointer, result = restored
    assert len(result["runs"]) == 8
    assert set(result["registry_versions"].values()) == {1, 2}
    assert result["mock_reply_status"] == "success"
    assert result["active_release"]["registry_version"] == 2
    client, experiment_id, _ = configure_store(store)
    assert len(client.search_runs([experiment_id])) == 8
    final = client.get_run(result["runs"][f"{FINAL_SOURCE}:improved"])
    assert final.data.metrics["automatic_pass_rate"] == 1.0
    assert final.data.metrics["combined_pass_rate"] == 0.95
    assert final.data.metrics["tokens_total"] == 318697
    assert final.data.params["git_commit"].startswith("7d4a4d1")
    assert final.data.tags["original_mlflow_run_id"] == "985663c9301445e2bfac9a014dc489fb"
    assert verify_all(store, active_path=pointer)["runs"] == result["runs"]


def test_restore_again_preserves_ids_and_operator_pointer(restored, tmp_path):
    _, store, pointer, result = restored
    repeated = restore_all(store, active_path=pointer)
    assert repeated["runs"] == result["runs"]
    assert repeated["registry_versions"] == result["registry_versions"]
    client, experiment_id, _ = configure_store(store)
    assert len(client.search_runs([experiment_id])) == 8
    assert len(client.search_model_versions("name = 'course_support_agent'")) == 2
    conflicting = tmp_path / "active_version.json"
    conflicting.write_text(json.dumps({"agent_version": "baseline", "release_id": "operator-choice"}))
    with pytest.raises(ValueError, match="Existing active release"):
        restore_all(store, active_path=conflicting)
    assert json.loads(conflicting.read_text())["release_id"] == "operator-choice"


def test_restored_active_release_is_served_by_mock_api(restored, tmp_path):
    _, _, pointer, result = restored
    shop = tmp_path / "shop.db"
    init_database(db_path=shop)
    app = create_app(mode="mock", db_path=shop, state_db_path=tmp_path / "state.db",
                     trace_path=tmp_path / "trace.jsonl", active_version_path=pointer)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    version = client.get("/version")
    assert version.status_code == 200
    assert version.json()["agent_version"] == "improved"
    assert version.json()["active_release"]["registry_version"] == 2
    answer = client.post("/ask", json={"message": "Здравствуйте"})
    assert answer.status_code == 200
    assert answer.json()["agent_version"] == "improved"
