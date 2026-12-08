"""Real PostGIS integration in a disposable PostgreSQL 16 cluster; no live DB access."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import psycopg

from locker_location.config import ROOT
from tests.integration.support import BIN,run
from locker_location.ingestion.loader import load_snapshot,ContractError
from locker_location.ingestion.dataset_loader import load_dataset,FILES


def fixture(parent,name):
    root=parent/name;root.mkdir()
    for role,relative in FILES.items():
        target=root/relative;target.parent.mkdir(parents=True,exist_ok=True)
        source=ROOT/relative
        if role in ['census_provenance','map_provenance','dictionary','city','city_demographics']:
            shutil.copyfile(source,target)
        elif role=='blocks':target.write_text(json.dumps([json.loads(source.read_text())[0]]))
        elif role=='block_groups':
            data=json.loads(source.read_text());gid=json.loads((ROOT/FILES['blocks']).read_text())[0]['geoid'][:12]
            data['features']=[f for f in data['features'] if f['properties']['GEOID']==gid];assert len(data['features'])==1
            target.write_text(json.dumps(data))
        elif role=='group_demographics':
            gid=json.loads((ROOT/FILES['blocks']).read_text())[0]['geoid'][:12]
            target.write_text(json.dumps([r for r in json.loads(source.read_text()) if r['geoid']==gid]))
        elif role=='block_geometry':
            gid=json.loads((ROOT/FILES['blocks']).read_text())[0]['geoid'];data=json.loads(source.read_text())
            data['features']=[f for f in data['features'] if f['properties']['GEOID']==gid];target.write_text(json.dumps(data))
        else:
            with source.open() as stream:lines=[next(stream,'') for _ in range(2 if role=='streets' else 1)]
            target.write_text(''.join(lines))
    return root


def exercise(params,folder):
    archive=folder/'archive'
    first=load_dataset(params,ROOT,archive);assert first['status']=='succeeded',first
    identity=first['dataset_id']
    assert first['counts']['entities']['areas']==14983
    assert first['counts']['entities']['blocks']==14357
    assert first['counts']['entities']['map_features']==153449
    assert first['counts']['source_record_counts']['estimate']==17500+sum(
        len(t['estimate']) for t in next(iter(json.loads((ROOT/FILES['city_demographics']).read_text())['data'].values())).values())
    assert load_dataset(params,ROOT,archive)['status']=='skipped_existing'
    locker=load_snapshot(params,archive=folder/'lockers');assert locker['status']=='succeeded',locker
    with psycopg.connect(**params,autocommit=True) as conn:
        assert conn.execute('SELECT count(*) FROM parcel.locker_city_membership WHERE dataset_id=%s AND locker_snapshot_id=%s',
                            (identity,locker['snapshot_id'])).fetchone()[0]==28
        assert conn.execute('SELECT sum(population) FROM parcel.census_blocks WHERE dataset_id=%s',(identity,)).fetchone()[0]==639111
        assert conn.execute("SELECT count(*) FROM parcel.census_blocks b JOIN parcel.geographic_areas g ON b.dataset_id=g.dataset_id AND g.area_kind='block_group' AND public.ST_Covers(g.geom,b.interior_point) WHERE b.dataset_id=%s",(identity,)).fetchone()[0]==14357
        for sql in ['DELETE FROM parcel.geographic_areas',"UPDATE parcel.map_features SET tags='{}'::jsonb"]:
            try:conn.execute(sql)
            except psycopg.errors.InsufficientPrivilege:pass
            else:raise AssertionError('Unexpected curated write permission')
        key=int.from_bytes(bytes.fromhex(identity)[:8],'big',signed=True)
        conn.execute('SELECT pg_advisory_lock(%s)',(key,))
        assert load_dataset(params,ROOT,archive)['error_code']=='dataset_busy'
        conn.execute('SELECT pg_advisory_unlock(%s)',(key,))
    small=fixture(folder,'small')
    with patch('locker_location.ingestion.dataset_loader.reconcile',side_effect=ContractError('injected_after_inserts')):
        failed=load_dataset(params,small,archive)
    assert failed['error_code']=='injected_after_inserts',failed
    with psycopg.connect(**params,autocommit=True) as conn:
        for table in ['geographic_areas','census_blocks','demographic_estimates','map_features']:
            assert conn.execute(f'SELECT count(*) FROM parcel.{table} WHERE dataset_id=%s',(failed['dataset_id'],)).fetchone()[0]==0
    assert load_dataset(params,small,archive)['status']=='succeeded'
    bad=fixture(folder,'invalid');p=bad/FILES['blocks'];rows=json.loads(p.read_text());rows[0]['population_2020']=-1;p.write_text(json.dumps(rows))
    result=load_dataset(params,bad,archive);assert result['error_code']=='database_error',result
    with psycopg.connect(**params,autocommit=True) as conn:
        assert conn.execute('SELECT count(*) FROM parcel.geographic_areas WHERE dataset_id=%s',(result['dataset_id'],)).fetchone()[0]==0
        assert conn.execute('SELECT status FROM parcel.dataset_runs WHERE run_id=%s',(result['run_id'],)).fetchone()[0]=='failed'
    bad_geom=fixture(folder,'invalid_geom');p=bad_geom/FILES['city'];data=json.loads(p.read_text())
    data['features'][0]['geometry']={'type':'Polygon','coordinates':[[[-83,42],[-82,43],[-83,43],[-82,42],[-83,42]]]};p.write_text(json.dumps(data))
    assert load_dataset(params,bad_geom,archive)['error_code']=='database_error'
    missing=fixture(folder,'missing_geom');p=missing/FILES['block_geometry'];data=json.loads(p.read_text());data['features']=[];p.write_text(json.dumps(data))
    assert load_dataset(params,missing,archive)['error_code']=='missing_block_geometry'
    missing_nodes=fixture(folder,'missing_nodes');p=missing_nodes/FILES['streets']
    feature=json.loads(p.read_text().splitlines()[0]);feature['properties'].pop('node_ids')
    p.write_text(json.dumps(feature)+'\n')
    assert load_dataset(params,missing_nodes,archive)['error_code']=='database_error'
    raw=archive/identity/'hosts';original=raw.read_bytes();raw.write_bytes(b'tampered')
    assert load_dataset(params,ROOT,archive)['error_code']=='dataset_archive_tampered';raw.write_bytes(original)
    assert load_dataset(params,ROOT,archive)['status']=='skipped_existing'
    return first


def main():
    binary=BIN
    with tempfile.TemporaryDirectory(prefix='parcel-spatial-',dir='/tmp') as tmp:
        folder=Path(tmp);cluster=folder/'cluster';started=False
        try:
            run(binary/'initdb','-D',cluster,'-U','postgres','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8')
            run(binary/'pg_ctl','-D',cluster,'-l',folder/'server.log','-o',f"-F -c listen_addresses='' -k {folder} -p 55441",'-w','start');started=True
            cli=[binary/'psql','-X','-w','-h',folder,'-p','55441','-U','postgres','-v','ON_ERROR_STOP=1']
            run(*cli,'-d','postgres','-c','CREATE DATABASE locker_analytics')
            run(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/001_install.psql')
            for _ in range(2):run(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/003_install_parcel_spatial.psql')
            run(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/002_install_parcel.psql')
            params={'host':str(folder),'port':55441,'user':'locker_loader','dbname':'locker_analytics'}
            first=exercise(params,folder)
            with psycopg.connect(**params) as conn:
                version=conn.execute('SELECT postgis_full_version()').fetchone()[0]
            report={'status':'passed','postgis_version':version,'real_dataset_load':first,
                    'checks':['Fresh/repeat schema install','Version-1 installer remains compatible',
                              'Real package count reconciliation','Identical rerun skip','28 lockers spatially joined to Detroit',
                              '14,357 block-to-neighborhood spatial joins','2020 population control',
                              'Restricted application role','Snapshot concurrency lock','Rollback after inserts',
                              'Failed snapshot retry','Constraint-error rollback','Invalid geometry rejection',
                              'Missing geometry rejection','Missing street topology rejection','Archive tamper detection']}
            (ROOT/'reports/validation/spatial_ingestion.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
        finally:
            if started:run(binary/'pg_ctl','-D',cluster,'-m','fast','-w','stop')


if __name__=='__main__':main()
