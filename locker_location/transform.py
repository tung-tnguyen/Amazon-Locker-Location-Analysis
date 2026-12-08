"""Build tested dbt models in the private development database."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import psycopg
from psycopg.rows import dict_row

from locker_location.config import ROOT
from locker_location.database.server import BIN, SOCKET, PORT, command, start


def inputs(path):
    data = json.loads(Path(path).read_text())
    for name in ('dataset_id', 'locker_snapshot_id', 'city_geoid'):
        pattern = r'[0-9]{7}' if name == 'city_geoid' else r'[0-9a-f]{64}'
        if not isinstance(data.get(name), str) or not re.fullmatch(pattern, data[name]):
            raise ValueError(f'Invalid analysis input: {name}')
    return {key: data[key] for key in ('dataset_id', 'locker_snapshot_id', 'city_geoid')}


def model_fingerprints():
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT/'pipelines/dbt').rglob('*'))
            if p.is_file() and p.suffix in ('.sql','.yml')
            and not any(k in p.parts for k in ('target','logs','dbt_packages'))}


def dbt_command(action, selected, **extra):
    env = os.environ.copy()
    env.update(DBT_PGHOST=str(SOCKET), DBT_PGPORT=str(PORT), DBT_SEND_ANONYMOUS_USAGE_STATS='false')
    args = [str(ROOT/'.venv/bin/dbt'), '--no-use-colors', action,
            '--project-dir', str(ROOT/'pipelines/dbt'), '--profiles-dir', str(ROOT/'pipelines/dbt'),
            '--vars', json.dumps(selected)]
    for name, value in extra.items():
        args.extend(['--'+name.replace('_','-'), str(value)])
    return subprocess.run(args, cwd=ROOT, env=env, check=False).returncode


def build(config=ROOT/'configs/parcel_analysis_inputs_v1.json'):
    selected = inputs(config)
    params = start()
    # Refuse unknown/unpublished inputs before replacing any existing analysis tables.
    with psycopg.connect(**params) as conn:
        for table, column, key in [('dataset_snapshots','dataset_id','dataset_id'),
                                   ('source_snapshots','snapshot_id','locker_snapshot_id')]:
            if not conn.execute(f"SELECT 1 FROM parcel.{table} WHERE {column}=%s AND status='published'",
                                (selected[key],)).fetchone():
                raise ValueError(f'Input has not been published: {key}')
        if not conn.execute("SELECT 1 FROM parcel.published_areas WHERE dataset_id=%s AND area_kind='city' AND geoid=%s",
                            (selected['dataset_id'],selected['city_geoid'])).fetchone():
            raise ValueError('Selected city is missing from the published package')
    command(BIN/'psql','-X','-w','-h',SOCKET,'-p',PORT,'-U','postgres',
            '-d','locker_analytics','-v','ON_ERROR_STOP=1','-f',ROOT/'pipelines/sql/004_install_analytics.psql')
    artifact_path = ROOT/'pipelines/dbt/target/run_results.json'
    artifact_path.unlink(missing_ok=True)
    result = dbt_command('build', selected)
    artifacts = json.loads(artifact_path.read_text()) if artifact_path.exists() else {'metadata':{},'results':[]}
    report = {'status':'passed' if result==0 else 'failed',
              'finished_at_utc':datetime.now(timezone.utc).isoformat(),
              'model_code_sha256':model_fingerprints(),
              'inputs':selected, 'dbt_version':artifacts['metadata'].get('dbt_version'),
              'results':[{'node':x['unique_id'],'status':x['status']} for x in artifacts['results']]}
    if result==0:
        with psycopg.connect(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform',row_factory=dict_row) as conn:
            summary = conn.execute('SELECT * FROM analytics.mart_study_summary').fetchone()
            report['summary'] = {k:float(v) if hasattr(v,'as_tuple') else v for k,v in summary.items()}
    (ROOT/'reports/validation/dbt_build.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=ROOT/'configs/parcel_analysis_inputs_v1.json')
    args = parser.parse_args()
    try:
        return build(args.config)
    except Exception as error:
        report = {'status':'failed','error_code':type(error).__name__,
                  'finished_at_utc':datetime.now(timezone.utc).isoformat()}
        (ROOT/'reports/validation/dbt_build.json').write_text(json.dumps(report,indent=2)+'\n')
        print(json.dumps(report,indent=2),file=sys.stderr)
        return 1


if __name__=='__main__':
    raise SystemExit(main())
