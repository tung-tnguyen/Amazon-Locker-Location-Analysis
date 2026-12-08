"""Verify the last complete workflow and current published warehouse result."""
import json
import sqlite3
import psycopg
from locker_location.config import ROOT
from locker_location.database.server import SOCKET,PORT


def main():
    publication=json.loads((ROOT/'data/processed/analysis/publication.json').read_text())
    with sqlite3.connect(f"file:{ROOT}/.run/airflow/airflow.db?mode=ro",uri=True) as conn:
        run=conn.execute("SELECT run_id,state FROM dag_run WHERE dag_id='locker_location_analysis' ORDER BY id DESC LIMIT 1").fetchone()
        if not run or run[1]!='success':raise ValueError('Latest Airflow run did not succeed')
        tasks=dict(conn.execute("SELECT task_id,state FROM task_instance WHERE dag_id='locker_location_analysis' AND run_id=?",(run[0],)))
        if set(tasks)!={'ingest','dbt','export','baseline','shortlist','publish'} or set(tasks.values())!={'success'}:
            raise ValueError('Incomplete Airflow tasks')
    with psycopg.connect(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform') as conn:
        latest=conn.execute('SELECT analysis_run_id,baseline_covered_households,additional_households,combined_coverage_pct FROM analytics.latest_study_results').fetchone()
        if latest[0]!=publication['analysis_run_id']:raise ValueError('Latest publication differs from receipt')
        counts=conn.execute('SELECT (SELECT count(*) FROM analytics.block_coverage WHERE analysis_run_id=%s),(SELECT count(*) FROM analytics.candidate_portfolio WHERE analysis_run_id=%s)',(latest[0],latest[0])).fetchone()
        if counts!=(publication['published_blocks'],publication['published_sites']):raise ValueError('Published row counts differ')
    report={'status':'passed','analysis_run_id':latest[0],'airflow_run_id':run[0],'airflow_tasks':tasks,
            'published_counts':dict(zip(['block_coverage','candidate_portfolio'],counts)),
            'metrics':dict(zip(['baseline_covered_households','additional_households','combined_coverage_pct'],map(float,latest[1:]))),
            'reference_comparison':publication['reference_check']}
    (ROOT/'reports/validation/workflow.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
