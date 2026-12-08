"""Frozen-input locker analysis workflow. Importing the DAG performs no I/O."""
from datetime import datetime,timedelta,timezone
import os
from pathlib import Path
import shlex

from airflow.sdk import DAG
from airflow.providers.standard.operators.bash import BashOperator

ROOT=Path(os.environ.get('LOCKER_PROJECT_ROOT',Path(__file__).resolve().parents[3]))
with DAG(
    dag_id='locker_location_analysis',
    description='Load preserved sources, build tested dbt models, route, rank, and publish.',
    schedule=None,
    start_date=datetime(2026,12,6,tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    max_active_tasks=1,
    default_args={'retries':1,'retry_delay':timedelta(seconds=10),'execution_timeout':timedelta(minutes=20)},
    tags=['lockers','dbt','postgis','analysis'],
) as dag:
    previous=None
    for stage in ['ingest','dbt','export','baseline','shortlist','publish']:
        task=BashOperator(
            task_id=stage,
            bash_command=shlex.join([str(ROOT/'.venv/bin/python'),'-m','locker_location','pipeline',stage]),
            cwd=str(ROOT),
            do_xcom_push=False,
        )
        if previous is not None:previous >> task
        previous=task
