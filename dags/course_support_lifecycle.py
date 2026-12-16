"""Airflow orchestration only; lifecycle logic stays in pipeline.lifecycle."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from airflow import DAG
from airflow.exceptions import AirflowException
from airflow.operators.python import PythonOperator


PROJECT_ROOT = Path(os.environ.get("AIRFLOW_PROJECT_ROOT", Path(__file__).resolve().parent.parent))
APP_PYTHON = Path(os.environ.get("AIRFLOW_APP_PYTHON", PROJECT_ROOT / ".conda-env" / "bin" / "python"))
FINAL_REPLAY = "real-20261215T193155Z-3fb943"


def run_stage(stage: str, **context) -> None:
    dag_run = context["dag_run"]
    config = dag_run.conf or {}
    mode = config.get("mode", "mock")
    if mode not in {"mock", "replay", "real"}:
        raise AirflowException("Invalid pipeline mode")
    command = [str(APP_PYTHON), "-m", "pipeline.lifecycle", stage,
               "--run-id", dag_run.run_id, "--mode", mode]
    if mode == "replay":
        eval_id = config.get("eval_id")
        if not isinstance(eval_id, str) or not eval_id.startswith("real-"):
            raise AirflowException("Replay requires an evaluation ID")
        command.extend(["--eval-id", eval_id])
    if mode == "real":
        if config.get("allow_real_requests") is not True or os.getenv("PIPELINE_ALLOW_REAL") != "1":
            raise AirflowException("Real evaluation requires separate explicit authorization")
        command.append("--allow-real-requests")
    if stage == "prepare" and config.get("retry_demo") is True:
        command.append("--retry-demo")
    environment = {**os.environ, "PYTHON_DOTENV_DISABLED": "1", "MLFLOW_DISABLE_AGENT_HINT": "1"}
    environment.pop("LLM_API_KEY", None) if mode != "real" else None
    process = subprocess.run(command, cwd=PROJECT_ROOT, env=environment,
                             text=True, capture_output=True, timeout=1800)
    if process.returncode:
        try:
            reason = json.loads(process.stdout)["reason"]
        except (ValueError, KeyError):
            reason = "pipeline_command_failed"
        raise AirflowException(f"{stage} failed: {reason}")
    try:
        result = json.loads(process.stdout)
    except ValueError as error:
        raise AirflowException("Pipeline command returned invalid output") from error
    print(json.dumps({"stage": stage, "run_id": dag_run.run_id,
                      "status": result.get("status", "completed"), "mode": mode}, ensure_ascii=False))


with DAG(
    dag_id="course_support_lifecycle",
    start_date=datetime(2026, 12, 15, tzinfo=timezone.utc),
    schedule_interval=None,
    catchup=False,
    max_active_runs=1,
    max_active_tasks=1,
    default_args={"owner": "course-support-agent", "retries": 0},
    tags=["course-support-agent", "lifecycle"],
) as dag:
    prepare_task = PythonOperator(task_id="prepare", python_callable=run_stage,
                                  op_kwargs={"stage": "prepare"},
                                  retries=1, retry_delay=timedelta(seconds=2),
                                  do_xcom_push=False)
    evaluate_task = PythonOperator(task_id="evaluate", python_callable=run_stage,
                                   op_kwargs={"stage": "evaluate"}, do_xcom_push=False)
    validate_task = PythonOperator(task_id="validate", python_callable=run_stage,
                                   op_kwargs={"stage": "validate"}, do_xcom_push=False)
    publish_task = PythonOperator(task_id="publish", python_callable=run_stage,
                                  op_kwargs={"stage": "publish"}, do_xcom_push=False)
    prepare_task >> evaluate_task >> validate_task >> publish_task
