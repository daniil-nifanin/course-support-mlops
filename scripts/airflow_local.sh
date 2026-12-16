#!/bin/sh
# Run the isolated Airflow CLI with project-local state and one worker.
set -eu
project_root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PATH="$project_root/.airflow-env/bin:$PATH"
export AIRFLOW_HOME="$project_root/data/runtime/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$project_root/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__EXECUTOR=SequentialExecutor
export AIRFLOW__CORE__PARALLELISM=1
export AIRFLOW__CORE__MAX_ACTIVE_TASKS_PER_DAG=1
export AIRFLOW__CORE__MAX_ACTIVE_RUNS_PER_DAG=1
export AIRFLOW__SCHEDULER__MAX_THREADS=1
export AIRFLOW__WEBSERVER__WEB_SERVER_HOST=127.0.0.1
export AIRFLOW__WEBSERVER__WORKERS=1
export AIRFLOW_PROJECT_ROOT="$project_root"
export AIRFLOW_APP_PYTHON="$project_root/.conda-env/bin/python"
export PYTHON_DOTENV_DISABLED=1
export MLFLOW_DISABLE_AGENT_HINT=1
mkdir -p "$AIRFLOW_HOME"
exec "$project_root/.airflow-env/bin/airflow" "$@"
