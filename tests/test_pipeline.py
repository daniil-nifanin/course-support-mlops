"""Stage-7 pipeline safety and provenance checks use disposable state only."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter
from app.mlflow_tracking import FINAL_COMMIT, FINAL_EVAL_ID, configure_store
from pipeline import lifecycle
from scripts.init_db import init_database


@pytest.fixture(scope="module")
def pipeline_state(tmp_path_factory):
    root = tmp_path_factory.mktemp("pipeline-stage7")
    shop = root / "source-shop.db"
    init_database(db_path=shop, sql_path=lifecycle.ROOT / "data" / "shop.sql")
    return root, shop


def _run(pipeline_state, run_id="case-success", eval_id=FINAL_EVAL_ID):
    root, shop = pipeline_state
    runs = root / "runs"
    store = root / "mlflow"
    prepared = lifecycle.prepare(run_id, "replay", eval_id, runs_root=runs, source_db=shop)
    evaluated = lifecycle.evaluate(run_id, runs_root=runs, mlflow_store=store)
    return root, runs, store, prepared, evaluated


def test_prepare_manifest_and_replay_provenance(pipeline_state):
    root, runs, store, prepared, evaluated = _run(pipeline_state)
    assert prepared["manifest"]["source_db_sha256"]
    assert prepared["manifest"]["rag"]["index_version"]
    assert prepared["manifest"]["eval_dataset_sha256"]
    assert prepared["manifest"]["prompt_sha256"]["improved"]
    assert prepared["manifest"]["provider"] == lifecycle._source_entry(FINAL_EVAL_ID)["manifest"]["provider"]
    assert prepared["manifest"]["python_version"].startswith("3.12.")
    assert evaluated["new_llm_requests"] == 0
    assert evaluated["source_git_commit"] == FINAL_COMMIT
    assert lifecycle.validate("case-success", runs_root=runs)["status"] == "PASS"
    assert lifecycle.prepare("case-success", "replay", FINAL_EVAL_ID, runs_root=runs, source_db=root / "source-shop.db") == prepared
    assert lifecycle.evaluate("case-success", runs_root=runs, mlflow_store=store) == evaluated


def test_validate_blocks_failed_replay_and_does_not_publish(pipeline_state):
    root, runs, store, _, _ = _run(pipeline_state, "case-failed", "real-20261215T161734Z-fed1d8")
    with pytest.raises(lifecycle.GateBlocked, match="historical_quality_gate_failed"):
        lifecycle.validate("case-failed", runs_root=runs)
    path = lifecycle._run_dir("case-failed", runs)
    assert json.loads((path / "validate.json").read_text())["status"] == "FAIL"
    assert not (path / "publish.json").exists()
    with pytest.raises(lifecycle.GateBlocked):
        lifecycle.publish("case-failed", runs_root=runs, active_path=root / "active.json", mlflow_store=store)


def test_validate_rejects_changed_candidate_provenance(pipeline_state):
    _, runs, _, _, _ = _run(pipeline_state, "case-provenance")
    path = lifecycle._run_dir("case-provenance", runs) / "prepare.json"
    prepared = json.loads(path.read_text())
    prepared["manifest"]["prompt_sha256"]["improved"] = "0" * 64
    path.write_text(json.dumps(prepared))
    with pytest.raises(lifecycle.GateBlocked, match="Measured provenance mismatch"):
        lifecycle.validate("case-provenance", runs_root=runs)
    assert not (path.parent / "publish.json").exists()


def test_publish_selects_registry_and_service_reads_pointer(pipeline_state):
    root, runs, store, _, _ = _run(pipeline_state)
    lifecycle.validate("case-success", runs_root=runs)
    active = root / "active.json"
    published = lifecycle.publish("case-success", runs_root=runs, active_path=active, mlflow_store=store)
    assert published["smoke_status"] == "PASS"
    assert published["release"]["measured_git_commit"] == FINAL_COMMIT
    client, experiment_id, _ = configure_store(store)
    assert len(client.search_runs([experiment_id])) == 6
    assert len(client.search_model_versions("name = 'course_support_agent'")) == 1
    mock = MockLLMAdapter(responses=[LLMResponse(content="Проверка")])
    api = create_app(mode="mock", db_path=root / "source-shop.db", state_db_path=root / "state.db",
                     trace_path=root / "trace.jsonl", llm_adapter=mock, active_version_path=active)
    version = TestClient(api).get("/version").json()
    assert version["agent_version"] == "improved"
    assert version["active_release"]["release_id"] == "case-success"
    assert lifecycle.publish("case-success", runs_root=runs, active_path=active, mlflow_store=store) == published


def test_failed_post_activation_smoke_restores_previous_pointer(pipeline_state, monkeypatch):
    root, runs, store, _, _ = _run(pipeline_state, "case-restore")
    lifecycle.validate("case-restore", runs_root=runs)
    active = root / "active.json"
    if not active.exists():
        _run(pipeline_state)
        lifecycle.validate("case-success", runs_root=runs)
        lifecycle.publish("case-success", runs_root=runs, active_path=active, mlflow_store=store)
    before = active.read_bytes()
    original = lifecycle._smoke
    calls = 0

    def fail_after_write(path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("simulated post-activation smoke failure")
        return original(path)

    monkeypatch.setattr(lifecycle, "_smoke", fail_after_write)
    with pytest.raises(RuntimeError, match="simulated"):
        lifecycle.publish("case-restore", runs_root=runs, active_path=active, mlflow_store=store)
    assert active.read_bytes() == before
    assert not (lifecycle._run_dir("case-restore", runs) / "publish.json").exists()


def test_failed_publish_receipt_restores_previous_pointer(pipeline_state, monkeypatch):
    root, runs, store, _, _ = _run(pipeline_state, "case-receipt")
    lifecycle.validate("case-receipt", runs_root=runs)
    active = root / "active-receipt.json"
    _run(pipeline_state, "case-receipt-first")
    lifecycle.validate("case-receipt-first", runs_root=runs)
    lifecycle.publish("case-receipt-first", runs_root=runs, active_path=active, mlflow_store=store)
    before = active.read_bytes()
    original = lifecycle._write

    def fail_receipt(path, data):
        if path.name == "publish.json" and data["run_id"] == "case-receipt":
            raise OSError("simulated receipt write failure")
        return original(path, data)

    monkeypatch.setattr(lifecycle, "_write", fail_receipt)
    with pytest.raises(OSError, match="receipt"):
        lifecycle.publish("case-receipt", runs_root=runs, active_path=active, mlflow_store=store)
    assert active.read_bytes() == before
    assert not (lifecycle._run_dir("case-receipt", runs) / "publish.json").exists()


def test_mock_cannot_release_and_real_requires_explicit_opt_in(pipeline_state):
    root, shop = pipeline_state
    runs = root / "runs"
    lifecycle.prepare("case-mock", "mock", runs_root=runs, source_db=shop)
    result = lifecycle.evaluate("case-mock", runs_root=runs, source_db=shop)
    assert result["mode"] == "mock" and result["quality_gate"] == "FAIL"
    with pytest.raises(lifecycle.GateBlocked, match="mock_results_cannot_authorize_release"):
        lifecycle.validate("case-mock", runs_root=runs)
    lifecycle.prepare("case-real-opt-in", "real", runs_root=runs, source_db=shop)
    with pytest.raises(ValueError, match="requires"):
        lifecycle.evaluate("case-real-opt-in", runs_root=runs)


def test_real_validate_rechecks_only_after_grading(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    work = lifecycle._run_dir("later-reviewed", runs)
    evaluation = tmp_path / "evaluation"
    evaluation.mkdir()
    lifecycle._write(work / "prepare.json", {"manifest": {}})
    lifecycle._write(work / "evaluate.json", {"mode": "real", "evaluation_dir": str(evaluation)})
    lifecycle._write(evaluation / "manifest.json", {"git_commit": "unused"})
    monkeypatch.setattr(lifecycle, "_check_origin", lambda *_: None)
    with pytest.raises(lifecycle.GateBlocked, match="real_evaluation_requires_completed_manual_grading"):
        lifecycle.validate("later-reviewed", runs_root=runs)
    assert lifecycle._read(work / "validate.json")["reason"] == "real_evaluation_requires_completed_manual_grading"
    (evaluation / "graded_results.jsonl").write_text("", encoding="utf-8")
    lifecycle._write(evaluation / "graded_aggregate.json", {"quality_gate": "FAIL"})
    with pytest.raises(lifecycle.GateBlocked, match="quality_gate_failed"):
        lifecycle.validate("later-reviewed", runs_root=runs)
    assert lifecycle._read(work / "validate.json")["reason"] == "quality_gate_failed"
    with pytest.raises(lifecycle.GateBlocked, match="quality_gate_failed"):
        lifecycle.validate("later-reviewed", runs_root=runs)


def test_retry_marker_and_dag_dependencies_are_explicit(pipeline_state):
    root, shop = pipeline_state
    runs = root / "runs"
    with pytest.raises(RuntimeError, match="controlled_transient_prepare_failure"):
        lifecycle.prepare("case-retry", "replay", FINAL_EVAL_ID, runs_root=runs,
                          source_db=shop, retry_demo=True)
    prepared = lifecycle.prepare("case-retry", "replay", FINAL_EVAL_ID, runs_root=runs,
                                 source_db=shop, retry_demo=True)
    assert prepared["run_id"] == "case-retry"
    tree = ast.parse((lifecycle.ROOT / "dags" / "course_support_lifecycle.py").read_text())
    source = ast.unparse(tree)
    for task_id in ("prepare", "evaluate", "validate", "publish"):
        assert f"task_id='{task_id}'" in source
    assert "prepare_task >> evaluate_task >> validate_task >> publish_task" in source
    assert "dag_id='course_support_lifecycle'" in source


def test_rerun_has_distinct_artifacts_without_registry_duplicates(pipeline_state):
    root, runs, store, _, _ = _run(pipeline_state, "case-repeat-a")
    lifecycle.validate("case-repeat-a", runs_root=runs)
    first = lifecycle.publish("case-repeat-a", runs_root=runs,
                              active_path=root / "active-repeat.json", mlflow_store=store)
    _run(pipeline_state, "case-repeat-b")
    lifecycle.validate("case-repeat-b", runs_root=runs)
    second = lifecycle.publish("case-repeat-b", runs_root=runs,
                               active_path=root / "active-repeat.json", mlflow_store=store)
    assert lifecycle._run_dir("case-repeat-a", runs) != lifecycle._run_dir("case-repeat-b", runs)
    assert second["previous_release_id"] == first["release"]["release_id"]
    client, experiment_id, _ = configure_store(store)
    assert len(client.search_runs([experiment_id])) == 6
    assert len(client.search_model_versions("name = 'course_support_agent'")) == 1
