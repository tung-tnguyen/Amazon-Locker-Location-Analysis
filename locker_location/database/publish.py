"""Validate analysis outputs and publish one immutable result transactionally."""
import hashlib
import json
import math
from pathlib import Path
import sys

import psycopg
from psycopg.types.json import Jsonb

from locker_location.config import ROOT
from locker_location.database.server import SOCKET,PORT
from locker_location.data.export import OUT,digest
from locker_location.pipeline import bundle


def read(path):return json.loads(path.read_text())


def publish():
    source=bundle();export=read(source/'export_manifest.json')
    base=read(OUT/'baseline/baseline.json');short=read(OUT/'candidates/shortlist.json')
    blocks=read(OUT/'baseline/block_coverage.json')
    for report in [base,short]:
        for name,checksum in report['inputs_sha256'].items():
            if digest(ROOT/name)!=checksum:raise ValueError('Analysis provenance mismatch: '+name)
    if str((source/'export_manifest.json').relative_to(ROOT)) not in base['inputs_sha256']:
        raise ValueError('Baseline was not generated from the selected database export')
    if read(OUT/'baseline/validation.json')['status']!='passed' or read(OUT/'candidates/validation.json')['status']!='passed':
        raise ValueError('Analysis validation did not pass')
    expected=read(source/'household_origins.json')
    if len(blocks)!=len(expected) or {b['geoid'] for b in blocks}!=set(expected):raise ValueError('Block inventory mismatch')
    if any(not math.isfinite(b['allocated_households']) or b['allocated_households']<0 or abs(b['allocated_households']-expected[b['geoid']])>1e-7 for b in blocks):
        raise ValueError('Household weights changed during routing')
    total=sum(b['allocated_households'] for b in blocks)
    covered=sum(b['allocated_households'] for b in blocks if b['covered'])
    if abs(covered-base['primary']['covered_households_estimate'])>1e-6:raise ValueError('Baseline total mismatch')
    if any(b['covered'] and not b['route_resolved'] for b in blocks):raise ValueError('Unresolved route counted as covered')
    selected=short['shortlist'];primary=short['primary']
    if len(selected)!=short['config']['site_count'] or len({c['candidate_id'] for c in selected})!=len(selected):raise ValueError('Invalid portfolio inventory')
    gain=sum(c['marginal_incremental_households'] for c in selected)
    if abs(gain-primary['incremental_households'])>1e-6 or abs(primary['baseline_households']-covered)>1e-6:
        raise ValueError('Portfolio gain reconciliation failed')
    if gain<0 or covered+gain>total+1e-6:raise ValueError('Portfolio exceeds household denominator')
    # Compare matching source versions against the regression references.
    reference=read(ROOT/'data/processed/reference/baseline.json')
    reference_short=read(ROOT/'data/processed/reference/shortlist.json')
    reference_inputs=read(ROOT/'configs/parcel_reference_v1.json')
    with psycopg.connect(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform') as check:
        dataset_manifest=check.execute('SELECT manifest FROM parcel.dataset_snapshots WHERE dataset_id=%s',
                                      (export['inputs']['dataset_id'],)).fetchone()[0]
        locker_manifest=check.execute('SELECT manifest FROM parcel.source_snapshots WHERE snapshot_id=%s',
                                     (export['inputs']['locker_snapshot_id'],)).fetchone()[0]
    matching_reference=(reference_inputs['dataset_source_sha256']=={f['source_role']:f['sha256'] for f in dataset_manifest['files']}
                        and reference_inputs['locker_source_sha256']=={f['file_name']:f['sha256'] for f in locker_manifest['files']})
    reference_check='not applicable to changed source bytes'
    if matching_reference:
        if abs(covered-reference['primary']['covered_households_estimate'])>1e-6:raise ValueError('Coverage differs from accepted reference')
        if abs(gain-reference_short['primary']['incremental_households'])>1e-6:raise ValueError('Portfolio gain differs from accepted reference')
        if [c['candidate_id'] for c in selected]!=[c['candidate_id'] for c in reference_short['shortlist']]:raise ValueError('Selected sites differ from accepted reference')
        original={b['geoid']:b for b in read(ROOT/'data/processed/reference/block_coverage.json')}
        if any(b['covered']!=original[b['geoid']]['covered'] or b['route_resolved']!=original[b['geoid']]['route_resolved'] for b in blocks):
            raise ValueError('Block route outcomes differ from accepted reference')
        reference_check='passed: household coverage, block outcomes, portfolio gain, and ordered sites match'
    files={str(p.relative_to(ROOT)):digest(p) for p in [source/'export_manifest.json',OUT/'baseline/baseline.json',
           OUT/'baseline/block_coverage.json',OUT/'candidates/shortlist.json',Path(__file__)]}
    manifest={'inputs':export['inputs'],'export_id':export['export_id'],'files':files,
              'contract':'database-walking-portfolio-v1'}
    run_id=hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    with psycopg.connect(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform') as conn:
        conn.execute("SELECT pg_advisory_xact_lock(431512037)")
        conn.execute("""CREATE TABLE IF NOT EXISTS analytics.analysis_runs(
          analysis_run_id text PRIMARY KEY CHECK(analysis_run_id ~ '^[0-9a-f]{64}$'),
          dataset_id text NOT NULL,locker_snapshot_id text NOT NULL,city_geoid text NOT NULL,
          export_id text NOT NULL,manifest jsonb NOT NULL,baseline jsonb NOT NULL,shortlist jsonb NOT NULL,
          published_at timestamptz NOT NULL DEFAULT clock_timestamp())""")
        conn.execute("""CREATE TABLE IF NOT EXISTS analytics.block_coverage(
          analysis_run_id text NOT NULL REFERENCES analytics.analysis_runs,
          geoid text NOT NULL,modeled_households double precision NOT NULL CHECK(modeled_households>=0 AND modeled_households<'Infinity'),
          covered boolean NOT NULL,route_resolved boolean NOT NULL,
          connector_m double precision NOT NULL CHECK(connector_m>=0 AND connector_m<'Infinity'),
          modeled_route_m double precision CHECK(modeled_route_m>=0 AND modeled_route_m<'Infinity'),
          PRIMARY KEY(analysis_run_id,geoid),CHECK(NOT covered OR route_resolved))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS analytics.candidate_portfolio(
          analysis_run_id text NOT NULL REFERENCES analytics.analysis_runs,
          selection_order integer NOT NULL CHECK(selection_order>0),candidate_id text NOT NULL,
          marginal_households double precision NOT NULL CHECK(marginal_households>=0 AND marginal_households<'Infinity'),
          cumulative_households double precision NOT NULL CHECK(cumulative_households>=0 AND cumulative_households<'Infinity'),
          details jsonb NOT NULL,PRIMARY KEY(analysis_run_id,selection_order),UNIQUE(analysis_run_id,candidate_id))""")
        existing=conn.execute('SELECT manifest FROM analytics.analysis_runs WHERE analysis_run_id=%s',(run_id,)).fetchone()
        if existing:
            if existing[0]!=manifest:raise ValueError('Published run manifest mismatch')
            status='skipped_existing'
        else:
            conn.execute('INSERT INTO analytics.analysis_runs(analysis_run_id,dataset_id,locker_snapshot_id,city_geoid,export_id,manifest,baseline,shortlist) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                         (run_id,export['inputs']['dataset_id'],export['inputs']['locker_snapshot_id'],export['inputs']['city_geoid'],export['export_id'],Jsonb(manifest),Jsonb(base),Jsonb(short)))
            with conn.cursor().copy('COPY analytics.block_coverage FROM STDIN') as copy:
                for b in blocks:copy.write_row((run_id,b['geoid'],b['allocated_households'],b['covered'],b['route_resolved'],b['connector_m'],b['modeled_route_m']))
            with conn.cursor().copy('COPY analytics.candidate_portfolio FROM STDIN') as copy:
                for c in selected:copy.write_row((run_id,c['order'],c['candidate_id'],c['marginal_incremental_households'],c['cumulative_incremental_households'],Jsonb(c)))
            status='published'
        counts=conn.execute('SELECT (SELECT count(*) FROM analytics.block_coverage WHERE analysis_run_id=%s),(SELECT count(*) FROM analytics.candidate_portfolio WHERE analysis_run_id=%s)',(run_id,run_id)).fetchone()
        if counts!=(len(blocks),len(selected)):raise ValueError('Published row counts do not reconcile')
        conn.execute("""CREATE OR REPLACE VIEW analytics.latest_study_results AS
          SELECT analysis_run_id,dataset_id,locker_snapshot_id,city_geoid,published_at,
          (baseline->'primary'->>'covered_households_estimate')::numeric as baseline_covered_households,
          (shortlist->'primary'->>'incremental_households')::numeric as additional_households,
          (shortlist->'primary'->>'combined_coverage_pct')::numeric as combined_coverage_pct
          FROM analytics.analysis_runs ORDER BY published_at DESC,analysis_run_id LIMIT 1""")
    report={'status':status,'analysis_run_id':run_id,'inputs':export['inputs'],'reference_check':reference_check,
            'published_blocks':len(blocks),'published_sites':len(selected),
            'baseline_covered_households':covered,'additional_households':gain,
            'combined_coverage_pct':primary['combined_coverage_pct']}
    (OUT/'publication.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return report


if __name__=='__main__':publish()
