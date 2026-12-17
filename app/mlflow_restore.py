"""Restore measured MLflow history and the active release from safe Git exports.

This imports past measurements. It never runs a new real evaluation or calls
the external LLM. New MLflow IDs are linked to the original local IDs.
"""

from __future__ import annotations

import fcntl
import json
import re
import tempfile
from pathlib import Path

from app.mlflow_tracking import (
    DEFAULT_STORE, HISTORY_PATH, MANIFEST_KEYS, METRIC_KEYS, MODEL_NAME,
    PROJECT_ROOT, RECORD_KEYS, TRACE_KEYS, _hash,
    _run_artifacts, _validate_entry, configure_store, import_history,
    load_history, register_candidate, register_validated_run,
)
from pipeline.lifecycle import DEFAULT_ACTIVE, _read, _smoke, _write

FINAL_EXPORT = PROJECT_ROOT / "eval" / "final_evaluation_export.json"
PROVENANCE = PROJECT_ROOT / "eval" / "restore_provenance.json"
FINAL_SOURCE = "pipeline:stage7-real-20261216-once"
HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
SAFE_CODE = re.compile(r"[a-z0-9_:]+\Z")


def _load_provenance(path: Path, history: Path, final_export: Path) -> dict:
    data = _read(path)
    if data.get("schema_version") != 1:
        raise ValueError("Unsupported restore provenance")
    for key, source in (("history_sha256", history), ("final_export_sha256", final_export)):
        if data.get(key) != _hash(source.read_bytes()):
            raise ValueError(f"Restore source hash mismatch: {key}")
    original = data.get("original_run_ids")
    if not isinstance(original, dict) or len(original) != 8 or any(
        not isinstance(value, str) or not HEX_ID.fullmatch(value) for value in original.values()
    ):
        raise ValueError("Missing original MLflow run identities")
    registry = data.get("original_registry_versions")
    if not isinstance(registry, dict) or set(registry) != {"1", "2"}:
        raise ValueError("Missing original Registry identities")
    return data


def load_final_export(path: Path = FINAL_EXPORT, *, provenance_path: Path = PROVENANCE,
                      history_path: Path = HISTORY_PATH) -> dict:
    """Normalize and validate the fourth, already measured evaluation."""
    provenance = _load_provenance(provenance_path, history_path, path)
    raw = _read(path)
    if (raw.get("schema_version") != 1 or raw.get("source") != "stage7-real-20261216-once"
        or raw.get("grading") != "ai_prepared_owner_approved_not_independent_human"
        or set(raw.get("manifest", {})) != set(MANIFEST_KEYS)
        or set(raw.get("aggregate", {})) != {"baseline", "improved", "quality_gate"}
        or raw.get("aggregate", {}).get("quality_gate") != "PASS"):
        raise ValueError("Incomplete final evaluation export")
    records = raw.get("records")
    if not isinstance(records, list) or len(records) != 120:
        raise ValueError("Expected 120 final measured rows")
    for row in records:
        if not isinstance(row, dict) or not set(row).issubset(RECORD_KEYS):
            raise ValueError("Unsafe final measured row")
        for field in ("automatic_issues", "critical_violations", "tool_names", "statuses"):
            if field in row and (not isinstance(row[field], list) or any(
                not isinstance(value, str) or not SAFE_CODE.fullmatch(value) for value in row[field]
            )):
                raise ValueError("Unsafe free text in measured row")
    trace_examples = raw.get("trace_examples")
    if (not isinstance(trace_examples, list) or len(trace_examples) != 4
        or any(not isinstance(row, dict) or not set(row).issubset(TRACE_KEYS)
               for row in trace_examples)
        or sum(row.get("agent_version") == "baseline" for row in trace_examples) != 2
        or sum(row.get("agent_version") == "improved" for row in trace_examples) != 2):
        raise ValueError("Missing safe final trace examples")
    for row in trace_examples:
        if (row.get("status") != "success" or row.get("confirmation_status") != "none"
            or not re.fullmatch(r"(?:baseline|improved):[0-9a-f]{8}", row.get("prompt_version", ""))
            or any(not isinstance(row.get(key), (int, float)) or row[key] < 0
                   for key in ("latency_ms", "llm_calls_count", "llm_errors_count", "tool_calls_count"))):
            raise ValueError("Unsafe final trace example")
    manifest = raw["manifest"]
    entry = {
        "id": FINAL_SOURCE,
        "dataset_sha256": manifest["eval_dataset_sha256"],
        "manifest": manifest,
        "quality_gate": raw["aggregate"]["quality_gate"],
        "grading": raw["grading"],
        "independent_human_review": False,
        "versions": {"baseline": "baseline", "improved": "improved"},
        "aggregate": {version: {key: data[key] for key in METRIC_KEYS if key in data}
                      for version, data in raw["aggregate"].items() if version != "quality_gate"},
        "records": records,
        "trace_examples": trace_examples,
    }
    summary = {"id": FINAL_SOURCE, "git_commit": manifest["git_commit"],
               "model_id": manifest["model_id"], "quality_gate": "PASS",
               "versions": entry["versions"]}
    _validate_entry(entry, summary)
    from eval.metrics import aggregate, quality_gate

    calculated = aggregate(records)
    for version in ("baseline", "improved"):
        for key, value in calculated[version].items():
            # Observed usage is retained in the original aggregate; the safe
            # record allowlist contains total usage, not observed subtotals.
            if key != "tokens_observed_total" and raw["aggregate"][version].get(key) != value:
                raise ValueError(f"Final aggregate mismatch: {version}.{key}")
    if quality_gate(records) != "PASS":
        raise ValueError("Final Quality Gate failed revalidation")
    if manifest["git_commit"] != provenance["original_registry_versions"]["2"]["measured_commit"]:
        raise ValueError("Final Registry measured commit mismatch")
    if provenance["original_registry_versions"]["2"]["source_eval_id"] != FINAL_SOURCE:
        raise ValueError("Final Registry source mismatch")
    if provenance["active_release"]["source_eval_id"] != FINAL_SOURCE:
        raise ValueError("Final active release source mismatch")
    release = provenance["active_release"]
    if (release.get("release_id") != "stage7-real-20261216-once"
        or release.get("agent_version") != "improved"
        or release.get("registry_model") != MODEL_NAME
        or release.get("registry_version") != 2
        or release.get("mlflow_run_id") != provenance["original_run_ids"][f"{FINAL_SOURCE}:improved"]
        or release.get("measured_git_commit") != manifest["git_commit"]):
        raise ValueError("Final active release provenance mismatch")
    if raw.get("evaluation_path_hint") != "data/runtime/pipeline/run-bac49f2f87f19a61fef1/evaluation":
        raise ValueError("Unexpected final evaluation source path")
    if set(raw.get("source_file_sha256", {})) != {
        "manifest.json", "graded_results.jsonl", "graded_aggregate.json", "traces.jsonl"
    } or any(not re.fullmatch(r"[0-9a-f]{64}", h) for h in raw["source_file_sha256"].values()):
        raise ValueError("Invalid original evaluation file hashes")
    # On the source machine, also verify the recorded file hashes. The clean
    # clone has only this allowlisted export, which Git preserves verbatim.
    local = PROJECT_ROOT / raw["evaluation_path_hint"]
    if local.is_dir():
        for name, expected in raw["source_file_sha256"].items():
            if _hash((local / name).read_bytes()) != expected:
                raise ValueError("Local final evaluation changed after export")
    return entry


def _check_existing_run(run, entry: dict, version: str) -> None:
    manifest = entry["manifest"]
    data = entry["aggregate"][version]
    if (run.data.params.get("git_commit") != manifest["git_commit"]
        or run.data.params.get("mode") != "real"
        or run.data.params.get("version") != version
        or run.data.params.get("prompt_sha256") != manifest["prompt_sha256"][version]
        or run.data.params.get("eval_dataset_sha256") != manifest["eval_dataset_sha256"]):
        raise ValueError("Existing final run provenance mismatch")
    for key in METRIC_KEYS:
        expected = data.get(key)
        actual = run.data.metrics.get(key)
        if isinstance(expected, (int, float)) and (actual is None or abs(actual - expected) > 1e-8):
            raise ValueError(f"Existing final run metric mismatch: {key}")


def import_final(store: Path = DEFAULT_STORE, *, final_export: Path = FINAL_EXPORT,
                 provenance_path: Path = PROVENANCE, history_path: Path = HISTORY_PATH) -> dict[str, str]:
    import mlflow

    entry = load_final_export(final_export, provenance_path=provenance_path, history_path=history_path)
    original = _load_provenance(provenance_path, history_path, final_export)["original_run_ids"]
    client, experiment_id, _ = configure_store(store)
    ids = {}
    for version in ("baseline", "improved"):
        key = f"{FINAL_SOURCE}:{version}"
        found = client.search_runs([experiment_id], filter_string=f"tags.source_key = '{key}'")
        if not found:
            # The original measured store predates source_key for pipeline
            # runs. Recognize it rather than creating a duplicate.
            found = [r for r in client.search_runs([experiment_id], filter_string=(
                "tags.pipeline_run_id = 'stage7-real-20261216-once'"
            )) if r.data.params.get("version") == version]
        if len(found) > 1:
            raise ValueError("Duplicate final MLflow runs")
        if found:
            _check_existing_run(found[0], entry, version)
            ids[key] = found[0].info.run_id
            continue
        manifest = entry["manifest"]
        with mlflow.start_run(experiment_id=experiment_id, run_name=key) as run:
            mlflow.log_params({
                "pipeline_run_id": "stage7-real-20261216-once", "source_eval_id": FINAL_SOURCE,
                "version": version, "git_commit": manifest["git_commit"], "mode": "real",
                "model_id": manifest["model_id"], "provider": manifest.get("provider", "unknown"),
                "prompt_sha256": manifest["prompt_sha256"][version],
                "eval_dataset_sha256": manifest["eval_dataset_sha256"],
                "grading_source": entry["grading"], "independent_human_review": "false",
            })
            metrics = {k: value for k, value in entry["aggregate"][version].items()
                       if k in METRIC_KEYS and isinstance(value, (int, float))}
            if metrics.get("tokens_total") is not None:
                metrics["mean_tokens_per_run"] = metrics["tokens_total"] / metrics["runs"]
            mlflow.log_metrics(metrics)
            mlflow.set_tags({"source_key": key, "source_eval_id": FINAL_SOURCE,
                             "pipeline_run_id": "stage7-real-20261216-once", "mode": "real",
                             "quality_gate": "PASS", "review_status": "graded",
                             "review_source": entry["grading"],
                             "original_mlflow_run_id": original[key], "restored_from_export": "true"})
            with tempfile.TemporaryDirectory(prefix="course-final-restore-") as tmp:
                folder = Path(tmp)
                _run_artifacts(folder, entry, version, version)
                _write(folder / "source_file_sha256.json", _read(final_export)["source_file_sha256"])
                (folder / "stage7_report.md").write_bytes((PROJECT_ROOT / "eval" / "stage7_report.md").read_bytes())
                mlflow.log_artifacts(str(folder), artifact_path="evidence")
            ids[key] = run.info.run_id
    return ids


def restore_all(store: Path = DEFAULT_STORE, *, active_path: Path = DEFAULT_ACTIVE,
                history_path: Path = HISTORY_PATH, final_export: Path = FINAL_EXPORT,
                provenance_path: Path = PROVENANCE) -> dict:
    """Idempotently restore 8 runs, two Registry versions and Improved pointer."""
    provenance = _load_provenance(provenance_path, history_path, final_export)
    load_history(history_path)
    entry = load_final_export(final_export, provenance_path=provenance_path, history_path=history_path)
    expected_keys = {f"{e['id']}:{logical}" for e in load_history(history_path)["experiments"]
                     for logical in e["versions"]} | {f"{FINAL_SOURCE}:{v}" for v in ("baseline", "improved")}
    if set(provenance["original_run_ids"]) != expected_keys:
        raise ValueError("Original run map does not match measured sources")
    ids = import_history(store, history_path)
    ids.update(import_final(store, final_export=final_export, provenance_path=provenance_path,
                            history_path=history_path))
    client, experiment_id, _ = configure_store(store)
    for key, run_id in ids.items():
        if run_id != provenance["original_run_ids"][key]:
            client.set_tag(run_id, "original_mlflow_run_id", provenance["original_run_ids"][key])
            client.set_tag(run_id, "restored_from_export", "true")
    first = register_candidate(store, history_path)
    second = register_validated_run(ids[f"{FINAL_SOURCE}:improved"], FINAL_SOURCE,
                                    entry["manifest"], store=store)
    for version, original_number in ((first, "1"), (second, "2")):
        expected = provenance["original_registry_versions"][original_number]
        if (version.status != "READY" or version.run_id != ids[
            f"{expected['source_eval_id']}:{'improved_after_email_filter' if original_number == '1' else 'improved'}"
        ] or version.tags.get("measured_commit") != expected["measured_commit"]):
            raise ValueError("Restored Registry provenance mismatch")
        client.set_model_version_tag(MODEL_NAME, version.version, "original_registry_version", original_number)
        client.set_model_version_tag(MODEL_NAME, version.version, "original_registry_run_id", expected["run_id"])
        if expected.get("original_infrastructure_commit"):
            client.set_model_version_tag(MODEL_NAME, version.version, "original_infrastructure_commit",
                                         expected["original_infrastructure_commit"])
    original_active = provenance["active_release"]
    release = {**original_active, "registry_version": int(second.version),
               "mlflow_run_id": second.run_id,
               "original_mlflow_run_id": original_active["mlflow_run_id"],
               "original_registry_version": original_active["registry_version"],
               "restored_from_export": True}
    path = Path(active_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / ".active_version.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = _read(path) if path.is_file() else None
        if previous is not None:
            if previous != release:
                # Never replace a release currently selected by an operator.
                if not (previous == original_active and second.run_id == original_active["mlflow_run_id"]):
                    raise ValueError("Existing active release differs from restored candidate")
            else:
                return verify_all(store, active_path=path, history_path=history_path,
                                  final_export=final_export, provenance_path=provenance_path)
        with tempfile.TemporaryDirectory(prefix="course-restore-smoke-") as tmp:
            candidate = Path(tmp) / "active_version.json"
            _write(candidate, release)
            _smoke(candidate)
        _write(path, release)
        try:
            _smoke(path)
        except Exception:
            if previous is None:
                path.unlink(missing_ok=True)
            else:
                _write(path, previous)
            raise
    return verify_all(store, active_path=path, history_path=history_path,
                      final_export=final_export, provenance_path=provenance_path)


def verify_all(store: Path = DEFAULT_STORE, *, active_path: Path = DEFAULT_ACTIVE,
               history_path: Path = HISTORY_PATH, final_export: Path = FINAL_EXPORT,
               provenance_path: Path = PROVENANCE) -> dict:
    import mlflow

    provenance = _load_provenance(provenance_path, history_path, final_export)
    final = load_final_export(final_export, provenance_path=provenance_path, history_path=history_path)
    historical = load_history(history_path)
    client, experiment_id, _ = configure_store(store)
    runs = client.search_runs([experiment_id])
    if len(runs) != 8:
        raise ValueError("Expected exactly eight restored real runs")
    by_key = {}
    for run in runs:
        key = run.data.tags.get("source_key") or (
            f"{FINAL_SOURCE}:{run.data.params['version']}"
            if run.data.tags.get("pipeline_run_id") == "stage7-real-20261216-once" else None
        )
        if not key or key in by_key:
            raise ValueError("Duplicate or unknown measured run")
        by_key[key] = run
    entries = list(historical["experiments"]) + [final]
    for entry in entries:
        for logical, measured in entry["versions"].items():
            key = f"{entry['id']}:{logical}"
            run = by_key[key]
            expected = entry["aggregate"][measured]
            if run.data.params.get("git_commit") != entry["manifest"]["git_commit"]:
                raise ValueError("Restored run Git commit mismatch")
            for name in ("runs", "automatic_pass_rate", "combined_pass_rate", "mean_latency_ms",
                         "tokens_total", "llm_calls", "tool_calls", "errors", "security_violations"):
                value = expected.get(name)
                measured_value = run.data.metrics.get(name)
                if isinstance(value, (int, float)) and (measured_value is None or abs(value - measured_value) > 1e-8):
                    raise ValueError(f"Restored metric mismatch: {key}.{name}")
            original_id = provenance["original_run_ids"][key]
            if run.info.run_id != original_id and run.data.tags.get("original_mlflow_run_id") != original_id:
                raise ValueError("Original run identity missing")
    versions = client.search_model_versions(f"name = '{MODEL_NAME}'")
    if len(versions) != 2:
        raise ValueError("Expected exactly two Registry versions")
    by_source = {v.tags.get("source_eval_id"): v for v in versions}
    if set(by_source) != {historical["experiments"][2]["id"], FINAL_SOURCE}:
        raise ValueError("Registry source mismatch")
    second = by_source[FINAL_SOURCE]
    if (second.status != "READY" or second.run_id != by_key[f"{FINAL_SOURCE}:improved"].info.run_id
        or second.tags.get("measured_commit") != final["manifest"]["git_commit"]):
        raise ValueError("Final Registry run linkage mismatch")
    active = _read(active_path)
    if (active.get("agent_version") != "improved" or active.get("registry_model") != MODEL_NAME
        or active.get("registry_version") != int(second.version)
        or active.get("mlflow_run_id") != second.run_id
        or active.get("measured_git_commit") != final["manifest"]["git_commit"]):
        raise ValueError("Active release is not the restored Improved candidate")
    for source, commit in ((historical["experiments"][2]["id"],
                            historical["experiments"][2]["manifest"]["git_commit"]),
                           (FINAL_SOURCE, final["manifest"]["git_commit"])):
        registered = by_source[source]
        if registered.status != "READY":
            raise ValueError("Restored Registry version is not READY")
        model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}/{registered.version}")
        if model.metadata.metadata.get("source_archive_sha256") != _hash(subprocess_archive(commit)):
            raise ValueError("Restored package source mismatch")
        reply = model.predict([{"message": "Здравствуйте"}])
        if len(reply) != 1 or reply[0]["agent_version"] != "improved" or reply[0]["mode"] != "mock":
            raise ValueError("Restored model mock verification failed")
    return {"experiment_id": experiment_id, "runs": {key: run.info.run_id for key, run in sorted(by_key.items())},
            "registry_versions": {v.tags["source_eval_id"]: int(v.version) for v in versions},
            "active_release": active, "mock_reply_status": reply[0]["status"]}


def subprocess_archive(commit: str) -> bytes:
    import subprocess

    return subprocess.check_output(["git", "archive", "--format=tar", commit, "app", "prompts",
                                    "docs", "data/shop.sql", "scripts/init_db.py"], cwd=PROJECT_ROOT)
