"""Reversible Baseline switch using the existing active pointer and Registry."""

from __future__ import annotations

import argparse
import fcntl
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

from pipeline.lifecycle import DEFAULT_ACTIVE, ROOT, _read, _same_measured_behavior, _smoke, _write

DEFAULT_RECEIPTS = ROOT / "data" / "runtime" / "rollback"


def _verified_runs(active: dict, store: Path | None) -> tuple[object, str]:
    from app.mlflow_tracking import MODEL_NAME, configure_store

    if active.get("registry_model") != MODEL_NAME or active.get("agent_version") != "improved":
        raise ValueError("Rollback requires an active Improved Registry release")
    client, experiment_id, _ = configure_store(store) if store is not None else configure_store()
    version = client.get_model_version(MODEL_NAME, str(active["registry_version"]))
    if (version.status != "READY" or version.run_id != active["mlflow_run_id"]
        or version.tags.get("measured_commit") != active["measured_git_commit"]
        or version.tags.get("source_eval_id") != active.get("source_eval_id")):
        raise ValueError("Active Registry provenance mismatch")
    _same_measured_behavior(active["measured_git_commit"])
    matches = [run for run in client.search_runs([experiment_id])
               if run.data.params.get("version") == "baseline"
               and run.data.params.get("mode") == "real"
               and run.data.params.get("git_commit") == active["measured_git_commit"]
               and run.info.status == "FINISHED"]
    if len(matches) != 1:
        raise ValueError("Matching measured Baseline run is missing or ambiguous")
    return client, matches[0].info.run_id


def _verified_improved(active: dict, store: Path | None) -> None:
    from app.mlflow_tracking import MODEL_NAME, configure_store

    client, _, _ = configure_store(store) if store is not None else configure_store()
    version = client.get_model_version(MODEL_NAME, str(active["registry_version"]))
    if (active.get("agent_version") != "improved" or active.get("registry_model") != MODEL_NAME
        or version.status != "READY"
        or version.run_id != active.get("mlflow_run_id")
        or version.tags.get("measured_commit") != active.get("measured_git_commit")
        or version.tags.get("source_eval_id") != active.get("source_eval_id")):
        raise ValueError("Saved Improved release no longer matches Registry")
    _same_measured_behavior(active["measured_git_commit"])


def _directory(receipts_root: Path, rollback_id: str) -> Path:
    if not re.fullmatch(r"rollback-[A-Za-z0-9_-]{1,80}", rollback_id):
        raise ValueError("Invalid rollback ID")
    return Path(receipts_root) / rollback_id


def switch_to_baseline(*, active_path: Path = DEFAULT_ACTIVE,
                       receipts_root: Path = DEFAULT_RECEIPTS,
                       store: Path | None = None,
                       rollback_id: str | None = None) -> dict:
    """Save the active release, smoke Baseline, then atomically switch."""
    identifier = rollback_id or f"rollback-{uuid.uuid4().hex[:12]}"
    work = _directory(receipts_root, identifier)
    path = Path(active_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / ".active_version.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = _read(path)
        receipt = work / "switch.json"
        if receipt.is_file():
            if current.get("release_id") != identifier:
                raise ValueError("Rollback receipt exists but active version differs")
            return _read(receipt)
        previous_path = work / "previous_active_version.json"
        candidate_path = work / "candidate_active_version.json"
        if previous_path.is_file() and candidate_path.is_file():
            previous, candidate = _read(previous_path), _read(candidate_path)
            if current != candidate:
                raise ValueError("Interrupted rollback state differs from saved candidate")
        else:
            _, baseline_run = _verified_runs(current, store)
            previous = current
            candidate = {**current, "release_id": identifier,
                         "agent_version": "baseline", "mlflow_run_id": baseline_run,
                         "registry_role": "source_archive",
                         "rollback_of_release_id": current["release_id"],
                         "published_at": datetime.now(timezone.utc).isoformat()}
            _write(previous_path, previous)
            _write(candidate_path, candidate)
        try:
            _smoke(candidate_path)
            _write(path, candidate)
            _smoke(path)
            result = {"rollback_id": identifier, "status": "BASELINE_ACTIVE",
                      "baseline_run_id": candidate["mlflow_run_id"],
                      "source_registry_version": candidate["registry_version"],
                      "previous_release_id": previous["release_id"]}
            _write(receipt, result)
        except Exception:
            _write(path, previous)
            raise
        return result


def restore_improved(rollback_id: str, *, active_path: Path = DEFAULT_ACTIVE,
                     receipts_root: Path = DEFAULT_RECEIPTS,
                     store: Path | None = None) -> dict:
    """Restore the exact previous Improved pointer; retain the rollback record."""
    work = _directory(receipts_root, rollback_id)
    path = Path(active_path)
    with (path.parent / ".active_version.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = _read(work / "previous_active_version.json")
        candidate = _read(work / "candidate_active_version.json")
        current = _read(path)
        restored = work / "restore.json"
        if restored.is_file():
            if current != previous:
                raise ValueError("Restore receipt exists but active version differs")
            return _read(restored)
        if current != candidate:
            raise ValueError("Only the matching Baseline rollback can be restored")
        _verified_improved(previous, store)
        try:
            _smoke(work / "previous_active_version.json")
            _write(path, previous)
            _smoke(path)
            result = {"rollback_id": rollback_id, "status": "IMPROVED_RESTORED",
                      "release_id": previous["release_id"],
                      "registry_version": previous["registry_version"],
                      "mlflow_run_id": previous["mlflow_run_id"]}
            _write(restored, result)
        except Exception:
            _write(path, candidate)
            raise
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("baseline", "restore"))
    parser.add_argument("--rollback-id")
    parser.add_argument("--active-path", type=Path, default=DEFAULT_ACTIVE)
    parser.add_argument("--receipts-root", type=Path, default=DEFAULT_RECEIPTS)
    parser.add_argument("--mlflow-store", type=Path)
    args = parser.parse_args()
    if args.action == "restore" and not args.rollback_id:
        parser.error("restore requires --rollback-id")
    result = (switch_to_baseline(active_path=args.active_path,
                                 receipts_root=args.receipts_root, store=args.mlflow_store,
                                 rollback_id=args.rollback_id)
              if args.action == "baseline" else
              restore_improved(args.rollback_id, active_path=args.active_path,
                               receipts_root=args.receipts_root, store=args.mlflow_store))
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
