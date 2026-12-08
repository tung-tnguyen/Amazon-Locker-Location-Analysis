"""Run one stage of the database-backed analysis workflow, or all stages."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from locker_location.config import ROOT
from locker_location.data.export import OUT,digest

STAGES=['ingest','dbt','export','baseline','shortlist','publish']


def bundle():
    pointer=json.loads((OUT/'current_export.json').read_text())
    path=(ROOT/pointer['path']).resolve()
    if not path.is_relative_to((OUT/'inputs').resolve()):raise ValueError('Export outside input archive')
    manifest=json.loads((path/'export_manifest.json').read_text())
    identity=manifest.pop('export_id')
    if identity!=pointer['export_id'] or identity!=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest():
        raise ValueError('Export manifest mismatch')
    for name,checksum in manifest['files'].items():
        if digest(path/name)!=checksum:raise ValueError('Analysis input changed: '+name)
    return path


def invoke(module,*args):
    subprocess.run([str(ROOT/'.venv/bin/python'),'-m',module,*map(str,args)],cwd=ROOT,check=True)


def run(stage):
    if stage=='ingest':invoke('locker_location.database.bootstrap')
    elif stage=='dbt':invoke('locker_location.transform')
    elif stage=='export':invoke('locker_location.data.export')
    elif stage=='baseline':
        invoke('locker_location.analysis.baseline','--data-dir',bundle(),'--output-dir',OUT/'baseline')
    elif stage=='shortlist':
        invoke('locker_location.analysis.portfolio','--data-dir',bundle(),'--output-dir',OUT/'candidates','--baseline-dir',OUT/'baseline')
    elif stage=='publish':invoke('locker_location.database.publish')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=[*STAGES,'all'])
    args=parser.parse_args()
    for stage in STAGES if args.stage=='all' else [args.stage]:run(stage)


if __name__=='__main__':main()
