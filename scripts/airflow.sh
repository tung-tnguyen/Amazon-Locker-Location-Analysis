#!/bin/bash
# Local development only; all metadata and logs remain in the project.
set -euo pipefail
project_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export AIRFLOW_HOME="$project_root/.run/airflow"
export AIRFLOW__CORE__DAGS_FOLDER="$project_root/pipelines/airflow/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=True
export AIRFLOW__CORE__DEFAULT_TIMEZONE=America/Detroit
export AIRFLOW__API__HOST=127.0.0.1
export LOCKER_PROJECT_ROOT="$project_root"
mkdir -p "$AIRFLOW_HOME"
airflow_bin="$project_root/.tools/airflow-venv/bin/airflow"
case "${1:-help}" in
  install)
    "$project_root/.venv/bin/python" -m venv "$project_root/.tools/airflow-venv"
    "$project_root/.tools/airflow-venv/bin/python" -m pip install --upgrade 'pip>=25.1'
    "$project_root/.tools/airflow-venv/bin/python" -m pip install --no-cache-dir --group "$project_root/pyproject.toml:airflow" \
      --constraint https://raw.githubusercontent.com/apache/airflow/constraints-3.4.0/constraints-3.13.txt
    ;;
  init) "$airflow_bin" db migrate ;;
  test)
    "$airflow_bin" dags test locker_location_analysis --dagfile-path "$project_root/pipelines/airflow/dags/locker_analysis.py"
    "$project_root/.venv/bin/python" -m locker_location check-workflow
    ;;
  check) "$airflow_bin" dags list-import-errors ;;
  start) "$airflow_bin" standalone ;;
  *) printf '%s\n' 'Usage: bash scripts/airflow.sh {install|init|check|test|start}' ;;
esac
