"""Reproducible local MLflow import and Registry for measured evaluations."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from statistics import mean

PROJECT_ROOT = Path(__file__).resolve().parent.parent

EXPERIMENT_NAME = "course_support_agent"
MODEL_NAME = "course_support_agent"
HISTORY_PATH = PROJECT_ROOT / "eval" / "mlflow_history.json"
SUMMARY_PATH = PROJECT_ROOT / "eval" / "experiment_summary.json"
DEFAULT_STORE = PROJECT_ROOT / "data" / "runtime" / "mlflow"
FINAL_EVAL_ID = "real-20261215T193155Z-3fb943"
FINAL_COMMIT = "b61f5ca0f3f35a10b5710bfc330635a1a671895b"
METRIC_KEYS = (
    "runs", "automatic_passes", "automatic_pass_rate", "combined_passes",
    "combined_pass_rate", "manual_pending", "mean_latency_ms", "llm_calls",
    "tool_calls", "errors", "security_violations", "tokens_total",
    "tokens_observed_total",
)
RECORD_KEYS = (
    "case_id", "repeat", "version", "mode", "automatic_pass", "manual_score",
    "overall_success", "latency_ms", "llm_calls", "tool_calls", "errors",
    "tool_errors", "llm_errors", "tokens_total", "tokens_complete",
    "automatic_issues", "critical_violations", "tool_names", "statuses",
)
TRACE_KEYS = (
    "agent_version", "status", "latency_ms", "llm_calls_count",
    "llm_errors_count", "tool_calls_count", "confirmation_status", "prompt_version",
)
MANIFEST_KEYS = (
    "mode", "repetitions", "business_date", "git_commit", "python_version",
    "dependency_versions", "model_id", "provider", "generation", "source_sha256",
    "eval_dataset_sha256", "prompt_sha256", "rag",
)


def _git_blob(commit: str, path: str) -> bytes:
    result = subprocess.run(
        ["git", "show", f"{commit}:{path}"], cwd=PROJECT_ROOT,
        capture_output=True, check=True,
    )
    return result.stdout


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _infrastructure_commit() -> str:
    """Commit that last changed this integration, independent of later docs."""
    return subprocess.check_output(
        ["git", "log", "-1", "--format=%H", "--", "app/mlflow_tracking.py",
         "app/mlflow_model.py", "scripts/mlflow_stage6.py"],
        cwd=PROJECT_ROOT, text=True,
    ).strip()


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _safe_record(row: dict) -> dict:
    return {key: row[key] for key in RECORD_KEYS if key in row}


def _validate_entry(entry: dict, summary: dict) -> None:
    """Fail closed on missing, altered or internally inconsistent evidence."""
    manifest = entry["manifest"]
    source = summary["id"]
    if entry["id"] != source or manifest["mode"] != "real" or manifest["repetitions"] != 3:
        raise ValueError("Invalid evaluation identity or mode")
    if manifest["git_commit"] != summary["git_commit"] or len(manifest["git_commit"]) != 40:
        raise ValueError("Evaluation Git commit mismatch")
    if manifest["model_id"] != summary["model_id"] or manifest["eval_dataset_sha256"] != entry["dataset_sha256"]:
        raise ValueError("Evaluation model/dataset mismatch")
    for path, expected in (("eval/cases.jsonl", manifest["eval_dataset_sha256"]),
                           ("shop.sql", manifest["source_sha256"]["shop.sql"]),
                           ("rules.md", manifest["source_sha256"]["rules.md"]),
                           ("courses.md", manifest["source_sha256"]["courses.md"]),
                           ("prompts/baseline.md", manifest["prompt_sha256"]["baseline"]),
                           ("prompts/improved.md", manifest["prompt_sha256"]["improved"])):
        if _hash(_git_blob(manifest["git_commit"], path)) != expected:
            raise ValueError(f"Historical component hash mismatch: {path}")
    if set(entry["versions"]) != set(summary["versions"]) or set(entry["aggregate"]) != {"baseline", "improved"}:
        raise ValueError("Missing or extra evaluation version")
    if len(entry["records"]) != 120:
        raise ValueError("Expected exactly 120 measured rows")
    for logical_version, measured_version in entry["versions"].items():
        expected = summary["versions"][logical_version]
        actual = entry["aggregate"][measured_version]
        rows = [row for row in entry["records"] if row["version"] == measured_version]
        if len(rows) != 60 or {(row["case_id"], row["repeat"]) for row in rows} != {
            (f"{n:02}", repeat) for n in range(1, 21) for repeat in range(1, 4)
        }:
            raise ValueError("Incomplete evaluation records")
        if any(row["mode"] != "real" for row in rows):
            raise ValueError("Mock result in real history")
        if sum(bool(row["automatic_pass"]) for row in rows) != actual["automatic_passes"]:
            raise ValueError("Automatic pass mismatch")
        if actual["runs"] != 60 or actual["automatic_pass_rate"] != actual["automatic_passes"] / 60:
            raise ValueError("Automatic rate mismatch")
        if round(mean(row["latency_ms"] for row in rows), 2) != actual["mean_latency_ms"]:
            raise ValueError("Mean latency mismatch")
        if sum(row["manual_score"] is None for row in rows) != actual["manual_pending"]:
            raise ValueError("Review count mismatch")
        combined = None if actual["manual_pending"] else sum(
            bool(row["automatic_pass"]) and row["manual_score"] == 2 for row in rows
        )
        if combined != actual.get("combined_passes"):
            raise ValueError("Combined pass mismatch")
        if actual.get("combined_pass_rate") != (combined / 60 if combined is not None else None):
            raise ValueError("Combined rate mismatch")
        if sum(row["llm_calls"] for row in rows) != actual["llm_calls"] or sum(row["tool_calls"] for row in rows) != actual["tool_calls"]:
            raise ValueError("Call count mismatch")
        if sum(row["errors"] + row.get("tool_errors", 0) for row in rows) != actual["errors"]:
            raise ValueError("Error count mismatch")
        if actual["tokens_total"] != (sum(row["tokens_total"] for row in rows)
                                     if all(row["tokens_total"] is not None for row in rows) else None):
            raise ValueError("Token total mismatch")
        if sum(len(row["critical_violations"]) for row in rows) != actual["security_violations"]:
            raise ValueError("Critical violation mismatch")
        for key in ("runs", "automatic_passes", "automatic_pass_rate", "combined_passes",
                    "combined_pass_rate", "manual_pending", "mean_latency_ms", "tokens_total",
                    "errors"):
            if key in expected and actual.get(key) != expected[key]:
                raise ValueError(f"Aggregate/summary mismatch: {key}")
    improved = entry["aggregate"]["improved"]
    calculated_gate = "PASS" if (
        improved["manual_pending"] == 0 and improved["combined_pass_rate"] is not None
        and improved["combined_pass_rate"] >= 0.8 and improved["security_violations"] == 0
    ) else "FAIL"
    if entry["quality_gate"] != summary["quality_gate"] or entry["quality_gate"] != calculated_gate:
        raise ValueError("Quality Gate mismatch")


def validate_history(bundle: dict, summary_path: Path = SUMMARY_PATH) -> None:
    summary = _read_json(summary_path)
    if bundle.get("schema_version") != 1 or bundle.get("source_summary_sha256") != _hash(summary_path.read_bytes()):
        raise ValueError("Invalid history schema or source summary hash")
    sources = {item["id"]: item for item in summary["experiments"]}
    entries = bundle.get("experiments", [])
    if len(entries) != 3 or {item["id"] for item in entries} != set(sources):
        raise ValueError("Expected exactly three historical evaluations")
    for entry in entries:
        _validate_entry(entry, sources[entry["id"]])


def export_history(raw_root: Path, destination: Path = HISTORY_PATH) -> dict:
    """Create a safe, allowlisted export; never copy replies or full traces."""
    summary = _read_json(SUMMARY_PATH)
    entries = []
    for source in summary["experiments"]:
        root = Path(raw_root) / source["id"]
        manifest = _read_json(root / "manifest.json")
        chosen = root / "graded_results.jsonl"
        if not chosen.exists():
            chosen = root / "results.jsonl"
        aggregate_path = root / ("graded_aggregate.json" if chosen.name.startswith("graded") else "aggregate.json")
        aggregate = _read_json(aggregate_path)
        raw_records = _records(chosen)
        safe_records = [_safe_record(row) for row in raw_records]
        # The second graded aggregate predates explicit combined_* fields;
        # derive them from its immutable graded rows using the fixed rubric.
        for measured in ("baseline", "improved"):
            rows = [row for row in raw_records if row["version"] == measured]
            if all(row["manual_score"] is not None for row in rows):
                combined = sum(bool(row["automatic_pass"]) and row["manual_score"] == 2 for row in rows)
                aggregate[measured].setdefault("combined_passes", combined)
                aggregate[measured].setdefault("combined_pass_rate", combined / len(rows))
            else:
                aggregate[measured].setdefault("combined_passes", None)
                aggregate[measured].setdefault("combined_pass_rate", None)
        traces = _records(root / "traces.jsonl")
        examples = []
        for version in ("baseline", "improved"):
            examples.extend([{key: row[key] for key in TRACE_KEYS if key in row}
                             for row in traces if row.get("agent_version") == version and row.get("status") == "success"][:2])
        entry = {
            "id": source["id"],
            "dataset_sha256": source["dataset_sha256"] if "dataset_sha256" in source else manifest["eval_dataset_sha256"],
            "manifest": {key: manifest[key] for key in MANIFEST_KEYS if key in manifest},
            "quality_gate": aggregate["quality_gate"],
            "grading": source["grading"],
            "independent_human_review": source["independent_human_review"],
            "versions": {logical: ("baseline" if logical == "baseline" else "improved") for logical in source["versions"]},
            "aggregate": {version: {key: value for key in METRIC_KEYS if (value := data.get(key)) is not None or key in data}
                          for version, data in aggregate.items() if version != "quality_gate"},
            "records": safe_records,
            "trace_examples": examples,
        }
        entries.append(entry)
    bundle = {"schema_version": 1, "source_summary_sha256": _hash(SUMMARY_PATH.read_bytes()), "experiments": entries}
    validate_history(bundle)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return bundle


def load_history(path: Path = HISTORY_PATH) -> dict:
    bundle = _read_json(path)
    validate_history(bundle)
    return bundle


def configure_store(store: Path = DEFAULT_STORE):
    import mlflow
    from mlflow.tracking import MlflowClient

    store = Path(store).resolve()
    store.mkdir(parents=True, exist_ok=True)
    artifact_root = store / "artifacts"
    artifact_root.mkdir(exist_ok=True)
    uri = f"sqlite:///{store / 'mlflow.db'}"
    mlflow.set_tracking_uri(uri)
    mlflow.set_registry_uri(uri)
    client = MlflowClient(tracking_uri=uri, registry_uri=uri)
    experiment = client.get_experiment_by_name(EXPERIMENT_NAME)
    if experiment is None:
        experiment_id = client.create_experiment(EXPERIMENT_NAME, artifact_location=artifact_root.as_uri())
    else:
        experiment_id = experiment.experiment_id
    return client, experiment_id, uri


def _write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_artifacts(temp: Path, entry: dict, measured: str, logical: str) -> None:
    manifest = entry["manifest"]
    rows = [row for row in entry["records"] if row["version"] == measured]
    _write_json(temp / "manifest.json", manifest)
    _write_json(temp / "aggregate.json", {**entry["aggregate"][measured], "quality_gate": entry["quality_gate"]})
    (temp / "results.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    _write_json(temp / "errors.json", [{"case_id": row["case_id"], "repeat": row["repeat"],
                                        "codes": row["automatic_issues"], "critical": row["critical_violations"]}
                                       for row in rows if row["automatic_issues"] or row["critical_violations"]])
    _write_json(temp / "trace_examples.json", [row for row in entry["trace_examples"] if row["agent_version"] == measured])
    _write_json(temp / "config.json", {"mode": "real", "generation": manifest["generation"],
                                     "model_id": manifest["model_id"], "provider": manifest.get("provider"),
                                     "grading": entry["grading"], "independent_human_review": entry["independent_human_review"]})
    _write_json(temp / "components.json", {"git_commit": manifest["git_commit"],
                                         "prompt_sha256": manifest["prompt_sha256"][measured],
                                         "eval_dataset_sha256": manifest["eval_dataset_sha256"],
                                         "source_sha256": manifest["source_sha256"],
                                         "rag": manifest["rag"] if measured == "improved" else None,
                                         "python_version": manifest["python_version"],
                                         "dependency_versions": manifest["dependency_versions"]})
    (temp / "prompt.md").write_bytes(_git_blob(manifest["git_commit"], f"prompts/{measured}.md"))
    (temp / "stage4_report.md").write_bytes((PROJECT_ROOT / "eval" / "stage4_report.md").read_bytes())


def import_history(store: Path = DEFAULT_STORE, history_path: Path = HISTORY_PATH) -> dict[str, str]:
    import mlflow

    bundle = load_history(history_path)
    client, experiment_id, _ = configure_store(store)
    imported = {}
    for entry in bundle["experiments"]:
        manifest = entry["manifest"]
        for logical, measured in entry["versions"].items():
            key = f"{entry['id']}:{logical}"
            found = client.search_runs([experiment_id], filter_string=f"tags.source_key = '{key}'")
            if len(found) > 1:
                raise ValueError(f"Duplicate historical MLflow runs for {key}")
            if found:
                if found[0].data.params.get("git_commit") != manifest["git_commit"]:
                    raise ValueError("Existing run has different provenance")
                expected_metrics = entry["aggregate"][measured]
                for metric in ("runs", "automatic_passes", "automatic_pass_rate", "combined_pass_rate",
                               "mean_latency_ms", "tokens_total", "llm_calls", "tool_calls", "errors"):
                    expected_value = expected_metrics.get(metric)
                    actual_value = found[0].data.metrics.get(metric)
                    if (actual_value is None) != (expected_value is None) or (
                        actual_value is not None and abs(actual_value - expected_value) > 1e-8
                    ):
                        raise ValueError(f"Existing run metric mismatch: {metric}")
                imported[key] = found[0].info.run_id
                continue
            data = entry["aggregate"][measured]
            with mlflow.start_run(experiment_id=experiment_id, run_name=key) as run:
                params = {
                    "source_eval_id": entry["id"], "version": logical, "agent_version": measured,
                    "git_commit": manifest["git_commit"], "mode": "real",
                    "prompt_version": f"{measured}:{manifest['prompt_sha256'][measured][:8]}",
                    "prompt_sha256": manifest["prompt_sha256"][measured],
                    "provider": manifest.get("provider", "unknown"), "model_id": manifest["model_id"],
                    "temperature": manifest["generation"]["temperature"],
                    "max_tokens": manifest["generation"]["max_tokens"],
                    "eval_dataset_sha256": manifest["eval_dataset_sha256"],
                    "shop_sql_sha256": manifest["source_sha256"]["shop.sql"],
                    "rules_sha256": manifest["source_sha256"]["rules.md"],
                    "courses_sha256": manifest["source_sha256"]["courses.md"],
                    "python_version": manifest["python_version"],
                    "dependencies": json.dumps(manifest["dependency_versions"], sort_keys=True),
                    "rag_index_version": manifest["rag"]["index_version"] if measured == "improved" else "not_applicable",
                    "rag_config": json.dumps(manifest["rag"], sort_keys=True) if measured == "improved" else "not_applicable",
                    "grading_source": entry["grading"],
                    "quality_gate": entry["quality_gate"],
                }
                mlflow.log_params(params)
                metrics = {key: value for key, value in data.items() if key in METRIC_KEYS and isinstance(value, (int, float)) and value is not None}
                if data.get("tokens_total") is not None:
                    metrics["mean_tokens_per_run"] = data["tokens_total"] / data["runs"]
                mlflow.log_metrics(metrics)
                mlflow.set_tags({"source_key": key, "source_eval_id": entry["id"],
                                 "historical_commit": manifest["git_commit"],
                                 "quality_gate": entry["quality_gate"],
                                 "review_source": entry["grading"],
                                 "independent_human_review": str(entry["independent_human_review"]).lower()})
                with tempfile.TemporaryDirectory(prefix="course-mlflow-import-") as temporary:
                    temp = Path(temporary)
                    _run_artifacts(temp, entry, measured, logical)
                    mlflow.log_artifacts(str(temp), artifact_path="evidence")
                imported[key] = run.info.run_id
    return imported


def _candidate(bundle: dict) -> dict:
    entry = next(item for item in bundle["experiments"] if item["id"] == FINAL_EVAL_ID)
    data = entry["aggregate"]["improved"]
    if entry["manifest"]["git_commit"] != FINAL_COMMIT or entry["quality_gate"] != "PASS":
        raise ValueError("Measured candidate has no confirmed PASS")
    if data["manual_pending"] or data["combined_pass_rate"] is None or data["combined_pass_rate"] < 0.8 or data["security_violations"]:
        raise ValueError("Measured candidate fails the fixed Quality Gate")
    return entry


def register_candidate(store: Path = DEFAULT_STORE, history_path: Path = HISTORY_PATH):
    import mlflow
    from app.mlflow_model import ArchivedAgentModel

    bundle = load_history(history_path)
    entry = _candidate(bundle)
    runs = import_history(store, history_path)
    run_id = runs[f"{FINAL_EVAL_ID}:improved_after_email_filter"]
    client, _, _ = configure_store(store)
    manifest = entry["manifest"]
    provenance_tags = {
        "source_eval_id": FINAL_EVAL_ID, "measured_commit": FINAL_COMMIT,
        "external_model": manifest["model_id"],
        "prompt_sha256": manifest["prompt_sha256"]["improved"],
        "agent_sha256": _hash(_git_blob(FINAL_COMMIT, "app/agent.py")),
        "tools_sha256": _hash(_git_blob(FINAL_COMMIT, "app/tools.py")),
        "rag_index_version": manifest["rag"]["index_version"],
        "eval_dataset_sha256": manifest["eval_dataset_sha256"],
        "source_sql_sha256": manifest["source_sha256"]["shop.sql"],
        "stage6_infrastructure_commit": _infrastructure_commit(),
    }
    existing = client.search_model_versions(f"name = '{MODEL_NAME}'")
    matching = [version for version in existing if version.tags.get("source_eval_id") == FINAL_EVAL_ID]
    if len(matching) > 1:
        raise ValueError("Duplicate registered candidate versions")
    if matching:
        if matching[0].run_id != run_id or matching[0].tags.get("measured_commit") != FINAL_COMMIT:
            raise ValueError("Registered candidate provenance mismatch")
        for key, value in provenance_tags.items():
            client.set_model_version_tag(MODEL_NAME, matching[0].version, key, value)
        return client.get_model_version(MODEL_NAME, matching[0].version)
    archive_bytes = subprocess.check_output(
        ["git", "archive", "--format=tar", FINAL_COMMIT, "app", "prompts", "docs", "data/shop.sql", "scripts/init_db.py"],
        cwd=PROJECT_ROOT,
    )
    with tempfile.TemporaryDirectory(prefix="course-mlflow-model-") as temporary:
        archive_path = Path(temporary) / "agent_source.tar"
        archive_path.write_bytes(archive_bytes)
        with mlflow.start_run(run_id=run_id):
            info = mlflow.pyfunc.log_model(
                name="agent_package", python_model=ArchivedAgentModel(),
                artifacts={"agent_source": str(archive_path)},
                pip_requirements=["mlflow==3.18.1", "scikit-learn==1.9.1", "python-dotenv==1.2.4"],
                metadata={"measured_commit": FINAL_COMMIT, "source_eval_id": FINAL_EVAL_ID,
                          "external_model": manifest["model_id"],
                          "prompt_sha256": manifest["prompt_sha256"]["improved"],
                          "agent_sha256": provenance_tags["agent_sha256"],
                          "tools_sha256": provenance_tags["tools_sha256"],
                          "rag": manifest["rag"],
                          "generation": manifest["generation"],
                          "source_sha256": manifest["source_sha256"],
                          "dependency_versions": manifest["dependency_versions"],
                          "source_archive_sha256": _hash(archive_bytes),
                          "stage6_infrastructure_commit": _infrastructure_commit()},
            )
        version = mlflow.register_model(info.model_uri, MODEL_NAME, tags=provenance_tags)
    return version


def register_validated_run(run_id: str, source_eval_id: str, manifest: dict,
                           store: Path = DEFAULT_STORE):
    """Register a newly graded real run, preserving its measured source commit."""
    import mlflow
    from app.mlflow_model import ArchivedAgentModel

    client, experiment_id, _ = configure_store(store)
    run = client.get_run(run_id)
    commit = manifest["git_commit"]
    if (run.info.experiment_id != experiment_id or run.data.params.get("mode") != "real"
        or run.data.params.get("version") != "improved"
        or run.data.params.get("git_commit") != commit
        or run.data.params.get("prompt_sha256") != manifest["prompt_sha256"]["improved"]
        or run.data.params.get("eval_dataset_sha256") != manifest["eval_dataset_sha256"]
        or run.data.tags.get("quality_gate") != "PASS"):
        raise ValueError("MLflow run is not a validated measured candidate")
    tags = {
        "source_eval_id": source_eval_id, "measured_commit": commit,
        "external_model": manifest["model_id"],
        "prompt_sha256": manifest["prompt_sha256"]["improved"],
        "agent_sha256": _hash(_git_blob(commit, "app/agent.py")),
        "tools_sha256": _hash(_git_blob(commit, "app/tools.py")),
        "rag_index_version": manifest["rag"]["index_version"],
        "eval_dataset_sha256": manifest["eval_dataset_sha256"],
        "source_sql_sha256": manifest["source_sha256"]["shop.sql"],
        "stage7_infrastructure_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, text=True).strip(),
    }
    existing = [v for v in client.search_model_versions(f"name = '{MODEL_NAME}'")
                if v.tags.get("source_eval_id") == source_eval_id]
    if len(existing) > 1:
        raise ValueError("Duplicate Registry versions for evaluation")
    if existing:
        version = existing[0]
        if version.run_id != run_id or version.tags.get("measured_commit") != commit:
            raise ValueError("Registry candidate provenance mismatch")
        return version
    archive = subprocess.check_output(
        ["git", "archive", "--format=tar", commit, "app", "prompts", "docs",
         "data/shop.sql", "scripts/init_db.py"], cwd=PROJECT_ROOT,
    )
    with tempfile.TemporaryDirectory(prefix="course-mlflow-new-candidate-") as temporary:
        archive_path = Path(temporary) / "agent_source.tar"
        archive_path.write_bytes(archive)
        with mlflow.start_run(run_id=run_id):
            info = mlflow.pyfunc.log_model(
                name="agent_package", python_model=ArchivedAgentModel(),
                artifacts={"agent_source": str(archive_path)},
                pip_requirements=["mlflow==3.18.1", "scikit-learn==1.9.1", "python-dotenv==1.2.4"],
                metadata={**tags, "generation": manifest["generation"],
                          "rag": manifest["rag"], "source_sha256": manifest["source_sha256"],
                          "dependency_versions": manifest["dependency_versions"],
                          "source_archive_sha256": _hash(archive)},
            )
        version = mlflow.register_model(info.model_uri, MODEL_NAME, tags=tags)
    return version


def verify_registry(store: Path = DEFAULT_STORE, history_path: Path = HISTORY_PATH) -> dict:
    import mlflow

    bundle = load_history(history_path)
    _candidate(bundle)
    client, experiment_id, _ = configure_store(store)
    runs = client.search_runs([experiment_id])
    if len(runs) != 6:
        raise ValueError("Expected exactly six historical runs")
    versions = client.search_model_versions(f"name = '{MODEL_NAME}'")
    matched = [v for v in versions if v.tags.get("source_eval_id") == FINAL_EVAL_ID]
    if len(matched) != 1:
        raise ValueError("Expected exactly one registered measured candidate")
    version = matched[0]
    if version.run_id not in {run.info.run_id for run in runs} or version.tags.get("measured_commit") != FINAL_COMMIT:
        raise ValueError("Registry run linkage mismatch")
    manifest = _candidate(bundle)["manifest"]
    if (version.status != "READY" or version.tags.get("prompt_sha256") != manifest["prompt_sha256"]["improved"]
        or version.tags.get("agent_sha256") != _hash(_git_blob(FINAL_COMMIT, "app/agent.py"))
        or version.tags.get("tools_sha256") != _hash(_git_blob(FINAL_COMMIT, "app/tools.py"))
        or version.tags.get("rag_index_version") != manifest["rag"]["index_version"]):
        raise ValueError("Registry component provenance mismatch")
    model = mlflow.pyfunc.load_model(f"models:/{MODEL_NAME}/{version.version}")
    archive_bytes = subprocess.check_output(
        ["git", "archive", "--format=tar", FINAL_COMMIT, "app", "prompts", "docs", "data/shop.sql", "scripts/init_db.py"],
        cwd=PROJECT_ROOT,
    )
    if model.metadata.metadata.get("source_archive_sha256") != _hash(archive_bytes):
        raise ValueError("Registered source archive mismatch")
    prediction = model.predict([{"message": "Здравствуйте"}])
    if len(prediction) != 1 or prediction[0]["agent_version"] != "improved" or prediction[0]["mode"] != "mock":
        raise ValueError("Registered model mock verification failed")
    return {"experiment_id": experiment_id, "runs": {run.data.tags["source_key"]: run.info.run_id for run in runs},
            "model_name": MODEL_NAME, "model_version": version.version, "model_run_id": version.run_id,
            "model_status": version.status, "mock_reply_status": prediction[0]["status"]}
