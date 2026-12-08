"""Run one immutable locker ingestion; passwords are never saved in reports."""
import argparse
from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path

from .loader import ROOT, load_snapshot, prepare_snapshot
from .dataset_loader import load_dataset,prepare_dataset


def main():
    parser = argparse.ArgumentParser(description='Preserve and load one locker snapshot.')
    parser.add_argument('--source-dir', type=Path, default=ROOT/'data/raw/lockers')
    parser.add_argument('--archive', type=Path, default=ROOT/'data/raw/snapshots/lockers')
    parser.add_argument('--prepare-only', action='store_true', help='Preserve raw snapshot without a database connection.')
    parser.add_argument('--prompt-password', action='store_true')
    parser.add_argument('--dataset', action='store_true',help='Load the Census/map spatial package instead of lockers.')
    parser.add_argument('--data-root',type=Path,default=ROOT)
    parser.add_argument('--dataset-archive',type=Path,default=ROOT/'data/raw/snapshots/spatial')
    args = parser.parse_args()
    if args.prepare_only:
        try:
            if args.dataset:
                sid,manifest,folder=prepare_dataset(args.data_root,args.dataset_archive)
                print(json.dumps({'status':'prepared','dataset_id':sid,'source_files':len(manifest['files']),
                                  'preserved_package':str(folder)},indent=2))
                return 0
            sid, manifest, folder = prepare_snapshot(args.source_dir,args.archive)
            print(json.dumps({'status':'prepared','snapshot_id':sid,'source_files':len(manifest['files']),
                              'raw_snapshot_path':str(folder)},indent=2))
            return 0
        except (OSError,ValueError):
            print(json.dumps({'status':'failed','error_code':'snapshot_preparation_failed'}))
            return 1
    private_db = (ROOT/'.run/postgres_data/PG_VERSION').exists()
    default_host = str(ROOT/'.run/postgres') if private_db else '127.0.0.1'
    default_port = '55442' if private_db else '5432'
    params = {k:os.environ.get(env,default) for k,env,default in (
        ('host','PGHOST',default_host),('port','PGPORT',default_port),
        ('dbname','PGDATABASE','locker_analytics'),('user','PGUSER','locker_loader'))}
    private_connection = params['host'] == str(ROOT/'.run/postgres') and str(params['port']) == '55442'
    if args.prompt_password and not private_connection:
        params['password'] = getpass.getpass(f"{params['user']} database password: ")
    result = load_dataset(params,args.data_root,args.dataset_archive) if args.dataset else load_snapshot(params,args.source_dir,args.archive)
    result['finished_at_utc'] = datetime.now(timezone.utc).isoformat()
    try:
        path = ROOT/'reports'/('parcel-load-'+result['run_id']+'.json')
        path.parent.mkdir(parents=True,exist_ok=True)
        with open(path,'x',encoding='utf-8',opener=lambda p,f:os.open(p,f,0o600)) as stream:
            stream.write(json.dumps(result,indent=2)+'\n')
    except OSError:
        result['report_write_failed'] = True
    print(json.dumps(result,indent=2))
    return 0 if result['status'] in ('succeeded','skipped_existing') else 1


if __name__ == '__main__':
    raise SystemExit(main())
