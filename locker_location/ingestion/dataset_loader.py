"""Atomic, immutable loading of the collected Census and map input package."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import tempfile
import uuid

import psycopg
from psycopg.types.json import Jsonb

from .loader import ROOT,ContractError,canonical

VERSION='parcel-spatial-inputs-v1'
FILES={
 'city':'data/interim/study/detroit_boundary.geojson',
 'block_groups':'data/interim/study/detroit_blockgroups.geojson',
 'blocks':'data/interim/study/detroit_blocks2020.json',
 'block_geometry':'data/raw/census/wayne_blocks_geometry.geojson',
 'city_demographics':'data/interim/study/city_demographics.json',
 'group_demographics':'data/interim/study/blockgroup_demographics.json',
 'dictionary':'data/interim/study/demographic_table_dictionary.json',
 'streets':'data/interim/study/streets.geojsonl',
 'hosts':'data/interim/study/host_pois.geojsonl',
 'barriers':'data/interim/study/barriers.geojsonl',
 'osm_lockers':'data/interim/study/osm_lockers.geojsonl',
 'census_provenance':'data/interim/study/source_manifest.json',
 'map_provenance':'data/raw/external/michigan_download.json'}


def sha(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(1024*1024):digest.update(chunk)
    return digest.hexdigest()


def prepare_dataset(root=ROOT,archive=ROOT/'data/raw/snapshots/spatial'):
    root,archive=Path(root),Path(archive);archive.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.prepare-',dir=archive) as tmp:
        folder=Path(tmp);entries=[]
        for role,relative in FILES.items():
            source=root/relative;before=source.stat();target=folder/role
            digest=hashlib.sha256();size=0
            with source.open('rb') as inp,target.open('wb') as out:
                while chunk:=inp.read(1024*1024):out.write(chunk);digest.update(chunk);size+=len(chunk)
            after=source.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
                raise ContractError('dataset_changed_during_copy')
            entries.append({'source_role':role,'relative_path':relative,'sha256':digest.hexdigest(),'byte_count':size})
        manifest={'contract_version':VERSION,'files':entries,
                  'scope':'Frozen Census and derived OSM input package; raw source URLs and map PBF digest retained in provenance files',
                  'vintages':{'city_and_block_groups':2024,'census_blocks':2020,'acs':'acs2024_5yr'},
                  'geometry_srid':4326}
        identity=hashlib.sha256(canonical(manifest)).hexdigest();target=archive/identity
        (folder/'manifest.json').write_bytes(canonical(manifest))
        try:folder.rename(target)
        except OSError:
            if not target.is_dir():raise
    if (target/'manifest.json').read_bytes()!=canonical(manifest):raise ContractError('dataset_manifest_tampered')
    for entry in entries:
        path=target/entry['source_role']
        if path.stat().st_size!=entry['byte_count'] or sha(path)!=entry['sha256']:
            raise ContractError('dataset_archive_tampered')
    return identity,manifest,target


def stage_rows(folder):
    read=lambda role:json.loads((folder/role).read_text())
    for role,kind in [('city','city'),('block_groups','block_group')]:
        for feature in read(role)['features']:yield kind,feature
    blocks=read('blocks');block_ids={row['geoid'] for row in blocks}
    if not block_ids:raise ContractError('empty_census_blocks')
    found=set()
    for feature in read('block_geometry')['features']:
        geoid=feature['properties']['GEOID']
        if geoid in block_ids:
            if geoid in found:raise ContractError('duplicate_block_geometry')
            found.add(geoid);yield 'block_shape',feature
    if found!=block_ids:raise ContractError('missing_block_geometry')
    for row in blocks:yield 'block',row
    city=read('city_demographics');dictionaries=[read('dictionary'),city['tables']];variables={}
    for dictionary in dictionaries:
        for table_id,table in dictionary.items():
            for variable_id,column in table['columns'].items():
                value={'variable_id':variable_id,'table_id':table_id,'label':column['name'],
                       'table_title':table['title'],'universe':table['universe']}
                if variable_id in variables and variables[variable_id]!=value:
                    raise ContractError('conflicting_demographic_dictionary')
                variables[variable_id]=value
    for variable in variables.values():yield 'variable',variable
    def estimates(kind,geoid,tables):
        for table in tables.values():
            if set(table['estimate'])!=set(table['error']):raise ContractError('estimate_moe_mismatch')
            for variable_id,estimate in table['estimate'].items():
                yield 'estimate',{'kind':kind,'geoid':geoid,'variable_id':variable_id,
                                  'estimate':estimate,'margin_of_error':table['error'][variable_id]}
    for geoid,tables in city['data'].items():
        if not geoid.startswith('16000US'):raise ContractError('unexpected_city_geoid')
        yield from estimates('city',geoid[7:],tables)
    for row in read('group_demographics'):yield from estimates('block_group',row['geoid'],row['tables'])
    for role,kind in [('streets','street'),('hosts','host'),('barriers','barrier'),('osm_lockers','locker')]:
        with (folder/role).open() as stream:
            for line in stream:
                if line.strip():yield kind,json.loads(line)


def reconcile(conn,dataset_id,expected):
    actual={}
    for table,key in [('geographic_areas','areas'),('census_blocks','blocks'),('demographic_variables','variables'),
                      ('demographic_estimates','estimates'),('map_features','map_features')]:
        actual[key]=conn.execute(f'SELECT count(*) FROM parcel.{table} WHERE dataset_id=%s',(dataset_id,)).fetchone()[0]
    if actual!=expected:raise ContractError('dataset_count_reconciliation_failed')
    bad=conn.execute('''SELECT count(*) FROM parcel.census_blocks b JOIN parcel.geographic_areas a
      ON a.dataset_id=b.dataset_id AND a.area_kind='census_block' AND a.geoid=b.geoid
      WHERE b.dataset_id=%s AND NOT public.ST_Covers(a.geom,b.interior_point)''',(dataset_id,)).fetchone()[0]
    if bad:raise ContractError('block_point_outside_geometry')
    return actual


def publish_dataset(conn,dataset_id,run_id,folder):
    conn.execute('CREATE TEMP TABLE parcel_input_stage(kind text NOT NULL,payload jsonb NOT NULL) ON COMMIT DROP')
    counts={}
    with conn.cursor().copy('COPY parcel_input_stage(kind,payload) FROM STDIN') as copy:
        for kind,payload in stage_rows(folder):
            copy.write_row((kind,Jsonb(payload)));counts[kind]=counts.get(kind,0)+1
    if counts.get('city')!=1 or counts.get('block_group',0)==0:raise ContractError('missing_study_geography')
    conn.execute('''INSERT INTO parcel.geographic_areas(dataset_id,area_kind,geoid,boundary_vintage,geom,attributes)
      SELECT %s,CASE kind WHEN 'block_shape' THEN 'census_block' ELSE kind END,
       payload->'properties'->>'GEOID',CASE WHEN kind='block_shape' THEN 2020 ELSE 2024 END,
       public.ST_GeomFromGeoJSON(payload->'geometry'),payload->'properties'
      FROM parcel_input_stage WHERE kind IN ('city','block_group','block_shape')''',(dataset_id,))
    conn.execute('''INSERT INTO parcel.census_blocks(dataset_id,geoid,population,housing_units,interior_point)
      SELECT %s,payload->>'geoid',(payload->>'population_2020')::bigint,(payload->>'housing_units_2020')::bigint,
       public.ST_SetSRID(public.ST_MakePoint((payload->>'longitude')::double precision,(payload->>'latitude')::double precision),4326)
      FROM parcel_input_stage WHERE kind='block' ''',(dataset_id,))
    conn.execute('''INSERT INTO parcel.demographic_variables
      SELECT %s,payload->>'table_id',payload->>'variable_id',payload->>'label',payload->>'table_title',payload->>'universe'
      FROM parcel_input_stage WHERE kind='variable' ''',(dataset_id,))
    conn.execute('''INSERT INTO parcel.demographic_estimates
      (dataset_id,area_kind,geoid,release_id,variable_id,estimate,margin_of_error)
      SELECT %s,payload->>'kind',payload->>'geoid','acs2024_5yr',payload->>'variable_id',
       (payload->>'estimate')::numeric,(payload->>'margin_of_error')::numeric
      FROM parcel_input_stage WHERE kind='estimate' ''',(dataset_id,))
    conn.execute('''INSERT INTO parcel.map_features
      SELECT %s,kind,payload->'properties'->>'osm_type',payload->'properties'->>'osm_id',
       public.ST_GeomFromGeoJSON(payload->'geometry'),payload->'properties'->'tags',
       CASE WHEN kind='street' THEN payload->'properties'->'node_ids' END,payload->'properties'
      FROM parcel_input_stage WHERE kind IN ('street','host','barrier','locker')''',(dataset_id,))
    expected={'areas':sum(counts.get(k,0) for k in ['city','block_group','block_shape']),
              'blocks':counts.get('block',0),'variables':counts.get('variable',0),'estimates':counts.get('estimate',0),
              'map_features':sum(counts.get(k,0) for k in ['street','host','barrier','locker'])}
    actual=reconcile(conn,dataset_id,expected)
    conn.execute("UPDATE parcel.dataset_snapshots SET status='published',published_at=clock_timestamp() WHERE dataset_id=%s",(dataset_id,))
    result={'entities':actual,'source_record_counts':counts}
    conn.execute("UPDATE parcel.dataset_runs SET status='succeeded',finished_at=clock_timestamp(),counts=%s WHERE run_id=%s",(Jsonb(result),run_id))
    return result


def load_dataset(params,root=ROOT,archive=ROOT/'data/raw/snapshots/spatial'):
    run_id=str(uuid.uuid4());report={'run_id':run_id,'status':'failed'}
    try:identity,manifest,folder=prepare_dataset(root,archive)
    except (OSError,ValueError) as error:
        return {**report,'error_code':str(error) if isinstance(error,ContractError) else 'dataset_preparation_failed'}
    report.update(dataset_id=identity,preserved_package=str(folder));registered=False
    key=int.from_bytes(bytes.fromhex(identity)[:8],'big',signed=True)
    try:
        with psycopg.connect(**params,autocommit=True,connect_timeout=5) as conn:
            if not conn.execute('SELECT pg_try_advisory_lock(%s)',(key,)).fetchone()[0]:
                return {**report,'error_code':'dataset_busy'}
            with conn.transaction():
                conn.execute('INSERT INTO parcel.dataset_snapshots(dataset_id,contract_version,manifest) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',
                             (identity,VERSION,Jsonb(manifest)))
                status,existing=conn.execute('SELECT status,manifest FROM parcel.dataset_snapshots WHERE dataset_id=%s',(identity,)).fetchone()
                if existing!=manifest:raise ContractError('dataset_registered_manifest_mismatch')
                for e in manifest['files']:
                    conn.execute('INSERT INTO parcel.dataset_files VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                                 (identity,e['source_role'],e['relative_path'],e['sha256'],e['byte_count']))
                conn.execute("UPDATE parcel.dataset_runs SET status='abandoned',finished_at=clock_timestamp(),error_code='previous_session_ended' WHERE dataset_id=%s AND status='running'",(identity,))
                skip=status=='published'
                conn.execute('INSERT INTO parcel.dataset_runs(run_id,dataset_id,status,finished_at,counts) VALUES(%s,%s,%s,CASE WHEN %s THEN clock_timestamp() END,%s)',
                             (run_id,identity,'skipped_existing' if skip else 'running',skip,Jsonb({'records_processed':0} if skip else {})))
            registered=True
            if skip:return {**report,'status':'skipped_existing','counts':{'records_processed':0}}
            try:
                with conn.transaction():result=publish_dataset(conn,identity,run_id,folder)
            except (ContractError,ValueError,KeyError,TypeError) as error:
                code=str(error) if isinstance(error,ContractError) else 'dataset_contract_error'
                conn.execute("UPDATE parcel.dataset_runs SET status='failed',finished_at=clock_timestamp(),error_code=%s WHERE run_id=%s",(code,run_id))
                return {**report,'error_code':code}
            return {**report,'status':'succeeded','counts':result}
    except (psycopg.Error,ContractError) as error:
        if registered:
            try:
                with psycopg.connect(**params,autocommit=True,connect_timeout=5) as check:
                    row=check.execute('SELECT status,counts FROM parcel.dataset_runs WHERE run_id=%s',(run_id,)).fetchone()
                    if row and row[0]=='succeeded':return {**report,'status':'succeeded','counts':row[1],'recovered_commit_result':True}
                    if row and row[0]=='running':check.execute("UPDATE parcel.dataset_runs SET status='failed',finished_at=clock_timestamp(),error_code='database_error' WHERE run_id=%s AND status='running'",(run_id,))
            except psycopg.Error:return {**report,'status':'unknown_commit','error_code':'database_state_unconfirmed'}
        return {**report,'error_code':'database_error','sqlstate':getattr(error,'sqlstate',None)}
