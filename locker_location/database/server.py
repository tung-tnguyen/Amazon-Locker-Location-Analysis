"""Manage the project-private PostgreSQL/PostGIS development server.

No TCP listener. Trust auth is limited to a Unix socket inside a mode-700 folder
owned by the current OS user. Does not change the existing localhost server.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess

from locker_location.config import ROOT
BIN=Path(os.environ.get('PARCEL_PG_BIN',ROOT/'.tools/Postgres.app/Contents/Versions/16/bin'))
CLUSTER=ROOT/'.run/postgres_data'
SOCKET=ROOT/'.run/postgres'
PORT=55442


def command(*args,check=True):
    return subprocess.run([str(x) for x in args],check=check,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)


def start():
    if not (BIN/'postgres').exists():raise RuntimeError('Project PostgreSQL/PostGIS bundle missing; see README setup instructions')
    SOCKET.parent.mkdir(exist_ok=True,mode=0o700);SOCKET.parent.chmod(0o700)
    SOCKET.mkdir(exist_ok=True,mode=0o700);SOCKET.chmod(0o700)
    if not (CLUSTER/'PG_VERSION').exists():
        command(BIN/'initdb','-D',CLUSTER,'-U','postgres','--auth-local=trust','--auth-host=reject','--no-locale','--encoding=UTF8')
    if (CLUSTER/'PG_VERSION').read_text().strip()!='16':raise RuntimeError('Unexpected cluster version')
    if command(BIN/'pg_ctl','-D',CLUSTER,'status',check=False).returncode:
        options=f"-c listen_addresses='' -c unix_socket_permissions=0700 -k {shlex.quote(str(SOCKET))} -p {PORT}"
        command(BIN/'pg_ctl','-D',CLUSTER,'-l',ROOT/'.run/postgres.log','-o',options,'-w','start')
    return {'host':str(SOCKET),'port':PORT,'dbname':'locker_analytics','user':'locker_loader'}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['start','stop','status']);args=parser.parse_args()
    if args.action=='start':print(json.dumps(start(),indent=2))
    elif args.action=='status':
        result=command(BIN/'pg_ctl','-D',CLUSTER,'status',check=False);print(result.stdout.strip());return result.returncode
    elif (CLUSTER/'PG_VERSION').exists() and command(BIN/'pg_ctl','-D',CLUSTER,'status',check=False).returncode==0:
        command(BIN/'pg_ctl','-D',CLUSTER,'-m','fast','-w','stop');print('Project development database stopped')
    return 0


if __name__=='__main__':raise SystemExit(main())
