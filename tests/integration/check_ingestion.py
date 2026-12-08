"""Test real locker ingestion and failure cases in a disposable PostgreSQL cluster."""
from pathlib import Path
import json
import sys
import tempfile
from unittest.mock import patch

import psycopg

from locker_location.config import ROOT
from tests.integration.support import BIN, run
from locker_location.ingestion.loader import load_snapshot, prepare_snapshot, ContractError


def exercise(params, folder):
    archive = folder/'archive'
    def load(source): return load_snapshot(params,source,archive)
    real = ROOT/'data/raw/lockers'
    first = load(real)
    assert first['status']=='succeeded', first
    assert first['counts']['locker_observations']==91, first
    assert first['counts']['source_files']==41
    sid = first['snapshot_id']
    assert load(real)['status']=='skipped_existing'
    with psycopg.connect(**params,autocommit=True) as conn:
        assert conn.execute('SELECT count(*) FROM parcel.published_locker_observations').fetchone()[0]==91
        assert conn.execute('SELECT count(*) FROM parcel.staging_records').fetchone()[0]==0
        assert conn.execute("SELECT count(*) FROM parcel.locker_observations WHERE public_access_status<>'unverified'").fetchone()[0]==0
        key = int.from_bytes(bytes.fromhex(sid)[:8],'big',signed=True)
        conn.execute('SELECT pg_advisory_lock(%s)',(key,))
        assert load(real)['error_code']=='snapshot_busy'
        conn.execute('SELECT pg_advisory_unlock(%s)',(key,))
        for statement in ("DELETE FROM parcel.locker_observations", "UPDATE parcel.locker_observations SET locker_name='changed'"):
            try: conn.execute(statement)
            except psycopg.errors.InsufficientPrivilege: pass
            else: raise AssertionError('Curated permissions too broad')
    base = dict(id='1',name='Synthetic locker',accessPointType='LOCKER',isRestricted=True,
                location=dict(latitude=42.3,longitude=-83.1),operationalInfo=[])
    def fixture(name,records):
        path=folder/name;path.mkdir()
        (path/'grid_0_0.json').write_text(json.dumps({'isErrored':False,'locationList':records}))
        return path
    invalid = load(fixture('invalid',[dict(base,location=dict(latitude=100,longitude=0))]))
    assert invalid['error_code']=='invalid_coordinates',invalid
    conflict = load(fixture('conflict',[base,dict(base,name='Conflict')]))
    assert conflict['error_code']=='conflicting_locker_records',conflict
    duplicate = load(fixture('duplicate',[base,dict(base,distance='different query distance')]))
    assert duplicate['counts']['locker_observations']==1 and duplicate['counts']['duplicate_locker_records_collapsed']==1
    source = fixture('rollback',[dict(base,id='2')])
    with patch('locker_location.ingestion.loader.reconcile',side_effect=ContractError('injected_after_insert')):
        failed=load(source)
    assert failed['error_code']=='injected_after_insert'
    with psycopg.connect(**params,autocommit=True) as conn:
        assert conn.execute('SELECT count(*) FROM parcel.locker_observations WHERE snapshot_id=%s',(failed['snapshot_id'],)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM parcel.staging_records').fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM parcel.published_locker_observations').fetchone()[0]==92
    assert load(source)['status']=='succeeded'  # recover a failed attempt, same snapshot
    db_source=fixture('db_rollback',[dict(base,id='3')])
    with patch('locker_location.ingestion.loader.reconcile',side_effect=psycopg.errors.CheckViolation('synthetic database failure')):
        db_failed=load(db_source)
    assert db_failed['error_code']=='database_error'
    with psycopg.connect(**params,autocommit=True) as conn:
        assert conn.execute('SELECT count(*) FROM parcel.locker_observations WHERE snapshot_id=%s',(db_failed['snapshot_id'],)).fetchone()[0]==0
        assert conn.execute('SELECT status FROM parcel.ingestion_runs WHERE run_id=%s',(db_failed['run_id'],)).fetchone()[0]=='failed'
    assert load(db_source)['status']=='succeeded'
    changed=fixture('changed',[dict(base,id='2',name='Updated name')])
    assert load(changed)['status']=='succeeded'  # new immutable history
    # Archive tampering blocks a repeat load before any database changes.
    copied=archive/sid/'raw'/'grid_0_0.json'
    original=copied.read_bytes();copied.write_bytes(b'tampered')
    assert load(real)['error_code']=='archive_content_mismatch'
    copied.write_bytes(original)
    assert load(real)['status']=='skipped_existing'
    return first


def main():
    with tempfile.TemporaryDirectory(prefix='parcel-loader-',dir='/tmp') as tmp:
        folder=Path(tmp);data=folder/'cluster';started=False
        try:
            run(BIN/'initdb','-D',data,'-U','postgres','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8')
            run(BIN/'pg_ctl','-D',data,'-l',folder/'server.log','-o',f"-F -c listen_addresses='' -k {folder} -p 55439",'-w','start')
            started=True
            cli=[BIN/'psql','-X','-w','-h',folder,'-p','55439','-U','postgres','-v','ON_ERROR_STOP=1']
            run(*cli,'-d','postgres','-c','CREATE DATABASE locker_analytics')
            run(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/001_install.psql')
            for _ in range(2):run(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/002_install_parcel.psql')
            result=exercise(dict(host=str(folder),port=55439,user='locker_loader',dbname='locker_analytics'),folder)
            report={'status':'passed','real_snapshot':result,'checks':['Fresh/repeat install','Real 41-file load','Repeat load no duplicates',
                    'Lock contention','Restricted curated permissions','Invalid coordinate rejection','Conflicting duplicate rejection',
                    'Query-context duplicate collapse','Rollback after inserts','Database-error rollback and run recovery',
                    'Retry failed snapshot','New snapshot history','Archive tamper detection']}
            (ROOT/'reports/validation/ingestion.json').write_text(json.dumps(report,indent=2))
            print(json.dumps(report,indent=2))
        finally:
            if started:run(BIN/'pg_ctl','-D',data,'-m','fast','-w','stop')


if __name__=='__main__': main()
