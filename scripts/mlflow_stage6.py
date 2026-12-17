"""Initialize, import, register, verify or serve local Stage 6 MLflow."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from app.mlflow_tracking import (
    DEFAULT_STORE, HISTORY_PATH, configure_store, export_history,
    import_history, register_candidate, verify_registry,
)
from app.mlflow_restore import FINAL_EXPORT, PROVENANCE, restore_all, verify_all
from pipeline.lifecycle import DEFAULT_ACTIVE


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("export", "init", "import", "register", "verify", "restore-all", "verify-all", "ui"))
    parser.add_argument("--store", type=Path, default=DEFAULT_STORE)
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
    parser.add_argument("--raw-root", type=Path, default=Path("artifacts/eval_results"))
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--final-export", type=Path, default=FINAL_EXPORT)
    parser.add_argument("--provenance", type=Path, default=PROVENANCE)
    parser.add_argument("--active-path", type=Path, default=DEFAULT_ACTIVE)
    args = parser.parse_args()
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    if args.command == "export":
        bundle = export_history(args.raw_root, args.history)
        result = {"evaluations": len(bundle["experiments"]), "records": sum(len(e["records"]) for e in bundle["experiments"]), "path": str(args.history)}
    elif args.command == "init":
        _, experiment_id, uri = configure_store(args.store)
        result = {"experiment_id": experiment_id, "tracking_uri": uri}
    elif args.command == "import":
        result = import_history(args.store, args.history)
    elif args.command == "register":
        version = register_candidate(args.store, args.history)
        result = {"name": version.name, "version": version.version, "run_id": version.run_id, "status": version.status}
    elif args.command == "verify":
        result = verify_registry(args.store, args.history)
    elif args.command == "restore-all":
        result = restore_all(args.store, active_path=args.active_path, history_path=args.history,
                             final_export=args.final_export, provenance_path=args.provenance)
    elif args.command == "verify-all":
        result = verify_all(args.store, active_path=args.active_path, history_path=args.history,
                            final_export=args.final_export, provenance_path=args.provenance)
    else:
        _, _, uri = configure_store(args.store)
        os.execvpe(sys.executable, [sys.executable, "-m", "mlflow", "ui", "--backend-store-uri", uri,
                             "--host", "127.0.0.1", "--port", str(args.port), "--workers", "1"], os.environ)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
