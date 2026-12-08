"""Start isolated project development DB, install schema, and load real inputs."""
import json
from pathlib import Path
import sys

import psycopg

from locker_location.config import ROOT
from locker_location.database.server import BIN,ROOT,SOCKET,PORT,start,command
from locker_location.ingestion.loader import load_snapshot
from locker_location.ingestion.dataset_loader import load_dataset


def main():
    params=start()
    cli=[BIN/'psql','-X','-w','-h',SOCKET,'-p',PORT,'-U','postgres','-v','ON_ERROR_STOP=1']
    with psycopg.connect(host=str(SOCKET),port=PORT,dbname='postgres',user='postgres',autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname='locker_analytics'").fetchone():
            conn.execute('CREATE DATABASE locker_analytics')
    command(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/001_install.psql')
    command(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/003_install_parcel_spatial.psql')
    command(*cli,'-d','locker_analytics','-f',ROOT/'pipelines/sql/004_install_analytics.psql')
    lockers=load_snapshot(params);print('Lockers:',lockers['status'],flush=True)
    if lockers['status'] not in ['succeeded','skipped_existing']:raise RuntimeError(json.dumps(lockers))
    dataset=load_dataset(params);print('Dataset:',dataset['status'],flush=True)
    if dataset['status'] not in ['succeeded','skipped_existing']:raise RuntimeError(json.dumps(dataset))
    with psycopg.connect(**params) as conn:
        count=conn.execute('SELECT count(*) FROM parcel.locker_city_membership WHERE dataset_id=%s AND locker_snapshot_id=%s',
                           (dataset['dataset_id'],lockers['snapshot_id'])).fetchone()[0]
        spatial_version=conn.execute('SELECT postgis_lib_version()').fetchone()[0]
        loaded_counts={'locker_observations':conn.execute('SELECT count(*) FROM parcel.published_locker_observations WHERE snapshot_id=%s',
                       (lockers['snapshot_id'],)).fetchone()[0]}
        for table in ['geographic_areas','census_blocks','demographic_estimates','map_features']:
            loaded_counts[table]=conn.execute(f'SELECT count(*) FROM parcel.{table} WHERE dataset_id=%s',(dataset['dataset_id'],)).fetchone()[0]
        tcp_listener=conn.execute('SHOW listen_addresses').fetchone()[0]
    report={'status':'ready','environment':'Project-local development database; existing TCP server not modified',
            'connection':params,'dataset_id':dataset['dataset_id'],'locker_snapshot_id':lockers['snapshot_id'],
            'postgis_version':spatial_version,'detroit_lockers_from_sql_spatial_join':count,
            'loaded_counts':loaded_counts,'tcp_listen_addresses':tcp_listener,
            'locker_load':lockers,'dataset_load':dataset}
    (ROOT/'.run/parcel_connection.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
