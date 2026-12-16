"""Offline MLflow history and Registry regression tests."""

from __future__ import annotations

import copy
import json
import re

import pytest

from app.mlflow_tracking import (
    EXPERIMENT_NAME, FINAL_COMMIT, FINAL_EVAL_ID, MODEL_NAME, _candidate,
    configure_store, import_history, load_history, register_candidate,
    validate_history, verify_registry,
)


@pytest.fixture(scope="module")
def imported_store(tmp_path_factory):
    store = tmp_path_factory.mktemp("mlflow-integration")
    ids = import_history(store)
    return store, ids


def test_history_contains_only_real_measured_evidence():
    history = load_history()
    assert len(history["experiments"]) == 3
    assert sum(len(entry["records"]) for entry in history["experiments"]) == 360
    assert all(entry["manifest"]["mode"] == "real" for entry in history["experiments"])
    assert history["experiments"][0]["aggregate"]["improved"]["combined_pass_rate"] is None
    assert history["experiments"][2]["aggregate"]["improved"]["combined_pass_rate"] == 0.9


def test_export_contains_no_reply_or_secrets():
    text = json.dumps(load_history(), ensure_ascii=False)
    for forbidden in ("reply_for_review", "session_id", "request_id", "reasoning_content", "LLM_API_KEY", "Bearer "):
        assert forbidden not in text
    assert not re.search(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", text)
    assert not re.search(r"sk-[A-Za-z0-9_-]{20,}", text)


def test_invalid_or_incomplete_evidence_is_rejected():
    history = load_history()
    broken = copy.deepcopy(history)
    broken["experiments"][0]["records"].pop()
    with pytest.raises(ValueError, match="120 measured"):
        validate_history(broken)
    broken = copy.deepcopy(history)
    broken["experiments"][1]["manifest"]["prompt_sha256"]["improved"] = "0" * 64
    with pytest.raises(ValueError, match="Historical component hash"):
        validate_history(broken)
    broken = copy.deepcopy(history)
    broken["experiments"][2]["quality_gate"] = "FAIL"
    with pytest.raises(ValueError, match="Quality Gate"):
        validate_history(broken)


def test_candidate_without_confirmed_gate_cannot_register():
    history = load_history()
    broken = copy.deepcopy(history)
    final = next(entry for entry in broken["experiments"] if entry["id"] == FINAL_EVAL_ID)
    final["quality_gate"] = "FAIL"
    with pytest.raises(ValueError, match="confirmed PASS"):
        _candidate(broken)


def test_experiment_runs_metrics_and_idempotent_import(imported_store):
    store, ids = imported_store
    assert len(ids) == 6
    client, experiment_id, _ = configure_store(store)
    assert client.get_experiment_by_name(EXPERIMENT_NAME).experiment_id == experiment_id
    assert import_history(store) == ids
    assert len(client.search_runs([experiment_id])) == 6
    first = client.get_run(ids["real-20261215T161734Z-fed1d8:improved_v1"])
    assert first.data.params["git_commit"].startswith("5b02420")
    assert first.data.metrics["automatic_pass_rate"] == 0.7
    assert "combined_pass_rate" not in first.data.metrics
    final = client.get_run(ids[f"{FINAL_EVAL_ID}:improved_after_email_filter"])
    assert final.data.params["git_commit"] == FINAL_COMMIT
    assert final.data.metrics["combined_pass_rate"] == 0.9
    assert final.data.metrics["automatic_pass_rate"] == 1.0
    assert final.data.metrics["tokens_total"] == 318715
    assert client.list_artifacts(final.info.run_id, "evidence")


def test_registry_links_measured_run_and_loads_offline(imported_store):
    store, ids = imported_store
    version = register_candidate(store)
    assert version.name == MODEL_NAME
    assert version.run_id == ids[f"{FINAL_EVAL_ID}:improved_after_email_filter"]
    assert version.tags["measured_commit"] == FINAL_COMMIT
    assert len(version.tags["stage6_infrastructure_commit"]) == 40
    assert register_candidate(store).version == version.version
    result = verify_registry(store)
    assert result["model_status"] == "READY"
    assert result["mock_reply_status"] == "success"
    client, _, _ = configure_store(store)
    assert len(client.search_model_versions(f"name = '{MODEL_NAME}'")) == 1
