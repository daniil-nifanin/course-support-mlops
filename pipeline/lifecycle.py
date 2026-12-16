"""Four reusable lifecycle commands; the Airflow DAG only orchestrates these."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RUNS = ROOT / "data" / "runtime" / "pipeline"
DEFAULT_ACTIVE = ROOT / "data" / "runtime" / "active_version.json"
DEFAULT_SHOP = ROOT / "data" / "shop.db"
BEHAVIOR_FILES = (
    "app/agent.py", "app/tools.py", "app/business_rules.py", "app/repositories.py",
    "app/database.py", "app/errors.py", "app/tracing.py",
    "app/session_store.py", "app/config.py", "app/rag.py", "app/llm/base.py",
    "app/llm/mock_adapter.py", "app/llm/provider_adapter.py", "prompts/baseline.md",
    "prompts/improved.md", "docs/rules.md", "docs/courses.md", "data/shop.sql",
    "eval/metrics.py", "eval/run_eval.py", "scripts/init_db.py",
)


class GateBlocked(RuntimeError):
    """Validated candidate cannot be published."""


def _run_dir(run_id: str, runs_root: Path) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_.:+-]{1,128}", run_id):
        raise ValueError("Invalid pipeline run ID")
    return Path(runs_root) / ("run-" + hashlib.sha256(run_id.encode()).hexdigest()[:20])


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                     prefix=".pipeline-", suffix=".tmp", delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temp = Path(handle.name)
    os.replace(temp, path)


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_entry(eval_id: str) -> dict:
    from app.mlflow_tracking import load_history

    history = load_history()
    matches = [item for item in history["experiments"] if item["id"] == eval_id]
    if len(matches) != 1:
        raise ValueError("Unknown or incomplete historical evaluation")
    return matches[0]


def prepare(run_id: str, mode: str, eval_id: str | None = None, *,
            runs_root: Path = DEFAULT_RUNS, source_db: Path = DEFAULT_SHOP,
            retry_demo: bool = False) -> dict:
    """Read-only input validation and current-component manifest."""
    from app.rag import DocumentRAG
    from eval.fixtures import check_source_database
    from eval.run_eval import CASES_PATH, load_cases, make_manifest

    if mode not in {"replay", "mock", "real"}:
        raise ValueError("mode must be replay, mock or real")
    if mode == "replay" and not eval_id:
        raise ValueError("replay requires eval_id")
    work = _run_dir(run_id, runs_root)
    manifest_path = work / "prepare.json"
    if manifest_path.exists():
        previous = _read(manifest_path)
        if (previous["run_id"], previous["mode"], previous.get("eval_id")) != (run_id, mode, eval_id):
            raise ValueError("Pipeline run ID already belongs to another input")
        return previous
    work.mkdir(parents=True, exist_ok=True)
    if retry_demo and not (work / ".retry_demo_attempted").exists():
        (work / ".retry_demo_attempted").write_text("controlled transient failure\n", encoding="utf-8")
        raise RuntimeError("controlled_transient_prepare_failure")
    check_source_database(Path(source_db))
    for original, copy in (("shop.sql", "data/shop.sql"),
                           ("rules.md", "docs/rules.md"),
                           ("courses.md", "docs/courses.md")):
        if _sha(ROOT / original) != _sha(ROOT / copy):
            raise ValueError(f"Source copy mismatch: {original}")
    load_cases(CASES_PATH)
    rag = DocumentRAG()
    manifest = make_manifest(CASES_PATH, mode, 3, rag)
    manifest["source_db_sha256"] = _sha(Path(source_db))
    # Replay describes the measured provider, not the operator's current env.
    manifest["provider"] = (_source_entry(eval_id)["manifest"].get("provider") if mode == "replay"
                            else os.getenv("LLM_PROVIDER", "teacher_api"))
    result = {"run_id": run_id, "mode": mode, "eval_id": eval_id,
              "created_at": datetime.now(timezone.utc).isoformat(),
              "run_dir": str(work), "manifest": manifest}
    _write(manifest_path, result)
    return result


def evaluate(run_id: str, *, runs_root: Path = DEFAULT_RUNS,
             source_db: Path = DEFAULT_SHOP, allow_real_requests: bool = False,
             mlflow_store: Path | None = None) -> dict:
    """Reuse historical export or the existing evaluation runner unchanged."""
    from app.mlflow_tracking import import_history

    work = _run_dir(run_id, runs_root)
    prepared = _read(work / "prepare.json")
    path = work / "evaluate.json"
    if path.exists():
        return _read(path)
    mode = prepared["mode"]
    if mode == "replay":
        entry = _source_entry(prepared["eval_id"])
        runs = import_history(store=mlflow_store) if mlflow_store is not None else import_history()
        result = {"run_id": run_id, "mode": "replay", "source_eval_id": entry["id"],
                  "source_git_commit": entry["manifest"]["git_commit"],
                  "source_quality_gate": entry["quality_gate"],
                  "mlflow_run_ids": {name: runs[f"{entry['id']}:{name}"] for name in entry["versions"]},
                  "new_llm_requests": 0}
    else:
        if mode == "real" and not (allow_real_requests and os.getenv("PIPELINE_ALLOW_REAL") == "1"):
            raise ValueError("Real evaluation requires --allow-real-requests and PIPELINE_ALLOW_REAL=1")
        from eval.run_eval import run_dataset

        output = work / "evaluation"
        records, aggregate = run_dataset(mode, output, source_db=Path(source_db))
        result = {"run_id": run_id, "mode": mode, "evaluation_dir": str(output),
                  "runs": len(records), "quality_gate": aggregate["quality_gate"],
                  "new_llm_requests": mode == "real"}
        if mode == "real":
            result["mlflow_run_ids"] = _log_new_real_evaluation(output, run_id, mlflow_store)
    _write(path, result)
    return result


def _log_new_real_evaluation(directory: Path, run_id: str, mlflow_store: Path | None) -> dict[str, str]:
    """Record newly measured, ungraded data using the stage-6 MLflow store."""
    import mlflow
    from app.mlflow_tracking import METRIC_KEYS, _safe_record, configure_store

    manifest = _read(directory / "manifest.json")
    aggregate = _read(directory / "aggregate.json")
    records = [json.loads(line) for line in (directory / "results.jsonl").read_text(encoding="utf-8").splitlines() if line]
    _, experiment_id, _ = configure_store(mlflow_store) if mlflow_store is not None else configure_store()
    ids = {}
    for version in ("baseline", "improved"):
        with mlflow.start_run(experiment_id=experiment_id, run_name=f"pipeline:{run_id}:{version}") as run:
            mlflow.log_params({"pipeline_run_id": run_id, "version": version,
                               "git_commit": manifest["git_commit"], "mode": "real",
                               "model_id": manifest["model_id"],
                               "prompt_sha256": manifest["prompt_sha256"][version],
                               "eval_dataset_sha256": manifest["eval_dataset_sha256"]})
            mlflow.log_metrics({key: value for key, value in aggregate[version].items()
                                if key in METRIC_KEYS and isinstance(value, (int, float)) and value is not None})
            with tempfile.TemporaryDirectory(prefix="course-pipeline-mlflow-") as temporary:
                safe = Path(temporary)
                _write(safe / "manifest.json", manifest)
                _write(safe / "aggregate.json", aggregate[version])
                (safe / "results.jsonl").write_text("".join(json.dumps(_safe_record(row), ensure_ascii=False) + "\n"
                                                         for row in records if row["version"] == version), encoding="utf-8")
                mlflow.log_artifacts(str(safe), artifact_path="evidence")
            mlflow.set_tags({"pipeline_run_id": run_id, "review_status": "pending", "mode": "real"})
            ids[version] = run.info.run_id
    return ids


def _same_measured_behavior(measured_commit: str) -> None:
    from app.mlflow_tracking import _git_blob

    for relative in BEHAVIOR_FILES:
        if _sha(ROOT / relative) != hashlib.sha256(_git_blob(measured_commit, relative)).hexdigest():
            raise GateBlocked(f"Behavioral component differs from measured commit: {relative}")


def _check_origin(prepared: dict, measured: dict) -> None:
    current = prepared["manifest"]
    for key in ("eval_dataset_sha256", "source_sha256", "prompt_sha256", "rag", "provider", "model_id", "generation"):
        if current.get(key) != measured.get(key):
            raise GateBlocked(f"Measured provenance mismatch: {key}")
    _same_measured_behavior(measured["git_commit"])


def validate(run_id: str, *, runs_root: Path = DEFAULT_RUNS,
             mlflow_store: Path | None = None) -> dict:
    """Apply the unchanged Quality Gate and verify deployable provenance."""
    from eval.metrics import quality_gate

    work = _run_dir(run_id, runs_root)
    prepared = _read(work / "prepare.json")
    evaluated = _read(work / "evaluate.json")
    path = work / "validate.json"
    if path.exists():
        saved = _read(path)
        # A real Airflow run reaches Validate before an operator can grade its
        # answers. Permit one fresh check after grading; all other failures
        # remain sticky, and the gate itself is evaluated again below.
        review_completed = (
            evaluated["mode"] == "real"
            and saved.get("reason") == "real_evaluation_requires_completed_manual_grading"
            and (Path(evaluated["evaluation_dir"]) / "graded_results.jsonl").is_file()
            and (Path(evaluated["evaluation_dir"]) / "graded_aggregate.json").is_file()
        )
        if saved["status"] != "PASS" and not review_completed:
            raise GateBlocked(saved["reason"])
        if saved["status"] == "PASS":
            return saved
    try:
        if evaluated["mode"] == "mock":
            raise GateBlocked("mock_results_cannot_authorize_release")
        if evaluated["mode"] == "replay":
            entry = _source_entry(evaluated["source_eval_id"])
            if quality_gate(entry["records"]) != "PASS" or entry["quality_gate"] != "PASS":
                raise GateBlocked("historical_quality_gate_failed_or_ungraded")
            _check_origin(prepared, entry["manifest"])
            improved = entry["aggregate"]["improved"]
            if improved["manual_pending"] or improved["combined_pass_rate"] is None or improved["security_violations"]:
                raise GateBlocked("historical_reviews_or_security_incomplete")
            measured_commit = entry["manifest"]["git_commit"]
            measured_run_id = evaluated["mlflow_run_ids"][next(name for name in entry["versions"] if name != "baseline")]
        else:
            directory = Path(evaluated["evaluation_dir"])
            manifest = _read(directory / "manifest.json")
            _check_origin(prepared, manifest)
            graded = directory / "graded_results.jsonl"
            if not graded.exists():
                raise GateBlocked("real_evaluation_requires_completed_manual_grading")
            records = [json.loads(line) for line in graded.read_text(encoding="utf-8").splitlines() if line]
            from eval.metrics import aggregate

            expected_aggregate = aggregate(records)
            expected_aggregate["quality_gate"] = quality_gate(records)
            if (expected_aggregate["quality_gate"] != "PASS"
                or expected_aggregate != _read(directory / "graded_aggregate.json")):
                raise GateBlocked("quality_gate_failed")
            measured_commit = manifest["git_commit"]
            measured_run_id = evaluated["mlflow_run_ids"]["improved"]
            if not measured_commit:
                raise GateBlocked("real_evaluation_missing_git_commit")
        result = {"run_id": run_id, "status": "PASS", "mode": evaluated["mode"],
                  "measured_git_commit": measured_commit, "measured_mlflow_run_id": measured_run_id,
                  "validated_at": datetime.now(timezone.utc).isoformat()}
    except (GateBlocked, ValueError, KeyError) as error:
        result = {"run_id": run_id, "status": "FAIL", "mode": evaluated["mode"],
                  "reason": str(error), "validated_at": datetime.now(timezone.utc).isoformat()}
        _write(path, result)
        raise GateBlocked(result["reason"]) from error
    if evaluated["mode"] == "real":
        from app.mlflow_tracking import METRIC_KEYS, configure_store

        client, _, _ = configure_store(mlflow_store) if mlflow_store is not None else configure_store()
        run = client.get_run(measured_run_id)
        if (run.data.params.get("git_commit") != measured_commit
            or run.data.params.get("prompt_sha256") != manifest["prompt_sha256"]["improved"]):
            raise GateBlocked("MLflow measured run provenance mismatch")
        for key, value in expected_aggregate["improved"].items():
            if key in METRIC_KEYS and isinstance(value, (int, float)) and value is not None:
                client.log_metric(measured_run_id, key, value)
        client.set_tag(measured_run_id, "quality_gate", "PASS")
        client.set_tag(measured_run_id, "review_status", "graded")
    _write(path, result)
    return result


def _smoke(pointer: Path) -> None:
    from fastapi.testclient import TestClient
    from app.api import create_app
    from scripts.init_db import init_database

    with tempfile.TemporaryDirectory(prefix="course-publish-smoke-") as temporary:
        work = Path(temporary)
        shop = work / "shop.db"
        init_database(db_path=shop, sql_path=ROOT / "data" / "shop.sql")
        previous = os.environ.pop("AGENT_VERSION", None)
        try:
            app = create_app(mode="mock", db_path=shop, state_db_path=work / "state.db",
                             trace_path=work / "trace.jsonl", active_version_path=pointer)
        finally:
            if previous is not None:
                os.environ["AGENT_VERSION"] = previous
        client = TestClient(app)
        if client.get("/health").status_code != 200:
            raise RuntimeError("Published service health smoke failed")
        version = client.get("/version").json()
        expected = _read(pointer)
        if version["agent_version"] != expected["agent_version"] or version["active_release"]["release_id"] != expected["release_id"]:
            raise RuntimeError("Published service did not select active release")
        reply = client.post("/ask", json={"message": "Здравствуйте"})
        if reply.status_code != 200 or reply.json()["agent_version"] != expected["agent_version"]:
            raise RuntimeError("Published agent mock smoke failed")


def publish(run_id: str, *, runs_root: Path = DEFAULT_RUNS,
            active_path: Path = DEFAULT_ACTIVE, mlflow_store: Path | None = None) -> dict:
    """Atomically activate an already validated Registry version, with restore."""
    import fcntl
    from app.mlflow_tracking import (FINAL_COMMIT, FINAL_EVAL_ID, MODEL_NAME,
                                     configure_store, register_candidate, register_validated_run)

    work = _run_dir(run_id, runs_root)
    prepared = _read(work / "prepare.json")
    evaluated = _read(work / "evaluate.json")
    validated = _read(work / "validate.json")
    if validated["status"] != "PASS" or evaluated["mode"] == "mock":
        raise GateBlocked("Publish requires validated real evidence")
    from eval.metrics import quality_gate

    if evaluated["mode"] == "replay":
        if evaluated["source_eval_id"] != FINAL_EVAL_ID or validated["measured_git_commit"] != FINAL_COMMIT:
            raise GateBlocked("Historical candidate lacks a verified Registry package")
        entry = _source_entry(evaluated["source_eval_id"])
        _check_origin(prepared, entry["manifest"])
        if quality_gate(entry["records"]) != "PASS":
            raise GateBlocked("Quality Gate changed after validation")
        version = register_candidate(store=mlflow_store) if mlflow_store is not None else register_candidate()
        source_eval_id = evaluated["source_eval_id"]
    elif evaluated["mode"] == "real":
        directory = Path(evaluated["evaluation_dir"])
        manifest = _read(directory / "manifest.json")
        _check_origin(prepared, manifest)
        graded = directory / "graded_results.jsonl"
        if not graded.exists():
            raise GateBlocked("Graded real evidence disappeared after validation")
        rows = [json.loads(line) for line in graded.read_text(encoding="utf-8").splitlines() if line]
        if quality_gate(rows) != "PASS":
            raise GateBlocked("Quality Gate changed after validation")
        source_eval_id = f"pipeline:{run_id}"
        version = register_validated_run(validated["measured_mlflow_run_id"], source_eval_id, manifest,
                                         store=mlflow_store) if mlflow_store is not None else register_validated_run(
                                             validated["measured_mlflow_run_id"], source_eval_id, manifest)
    else:
        raise GateBlocked("Unsupported publication mode")
    if version.status != "READY" or version.run_id != validated["measured_mlflow_run_id"]:
        raise GateBlocked("Registry version is not linked to validated run")
    client, _, _ = configure_store(mlflow_store) if mlflow_store is not None else configure_store()
    stored = client.get_model_version(MODEL_NAME, str(version.version))
    if stored.tags.get("measured_commit") != validated["measured_git_commit"] or stored.tags.get("source_eval_id") != source_eval_id:
        raise GateBlocked("Registry measured commit mismatch")
    release = {"release_id": run_id, "pipeline_mode": prepared["mode"],
               "source_eval_id": source_eval_id, "agent_version": "improved",
               "registry_model": MODEL_NAME, "registry_version": int(version.version),
               "mlflow_run_id": version.run_id, "measured_git_commit": validated["measured_git_commit"],
               "published_at": datetime.now(timezone.utc).isoformat()}
    path = Path(active_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / ".active_version.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = _read(path) if path.exists() else None
        if (work / "publish.json").exists():
            return _read(work / "publish.json")
        candidate = work / "candidate_active_version.json"
        _write(candidate, release)
        _smoke(candidate)
        if previous is not None:
            _write(work / "previous_active_version.json", previous)
        _write(path, release)
        try:
            _smoke(path)
            result = {"run_id": run_id, "status": "PUBLISHED", "release": release,
                      "previous_release_id": previous.get("release_id") if previous else None,
                      "smoke_status": "PASS"}
            _write(work / "publish.json", result)
        except Exception:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                _write(path, previous)
            raise
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "evaluate", "validate", "publish"))
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--mode", choices=("replay", "mock", "real"), default="mock")
    parser.add_argument("--eval-id")
    parser.add_argument("--allow-real-requests", action="store_true")
    parser.add_argument("--retry-demo", action="store_true")
    parser.add_argument("--runs-root", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--active-path", type=Path, default=DEFAULT_ACTIVE)
    parser.add_argument("--mlflow-store", type=Path)
    args = parser.parse_args()
    run_id = args.run_id or f"pipeline-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    try:
        if args.stage == "prepare":
            result = prepare(run_id, args.mode, args.eval_id, runs_root=args.runs_root, retry_demo=args.retry_demo)
        elif args.stage == "evaluate":
            result = evaluate(run_id, runs_root=args.runs_root, allow_real_requests=args.allow_real_requests,
                              mlflow_store=args.mlflow_store)
        elif args.stage == "validate":
            result = validate(run_id, runs_root=args.runs_root, mlflow_store=args.mlflow_store)
        else:
            result = publish(run_id, runs_root=args.runs_root, active_path=args.active_path,
                             mlflow_store=args.mlflow_store)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (GateBlocked, ValueError, FileNotFoundError, RuntimeError) as error:
        reason = str(error) if isinstance(error, GateBlocked) or str(error) == "controlled_transient_prepare_failure" else type(error).__name__
        print(json.dumps({"run_id": run_id, "stage": args.stage, "status": "FAIL", "reason": reason}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
