"""Verify real dbt outputs against the frozen analysis and exercise failure checks.

Run locker_location/transform.py first. Deliberately invalid analysis values
are only visible inside a transaction that is always rolled back.
"""
import json
from pathlib import Path
import sys

import psycopg

from locker_location.config import ROOT
from locker_location.database.server import SOCKET, PORT


def main():
    build = json.loads((ROOT/'reports/validation/dbt_build.json').read_text())
    assert build['status']=='passed',build
    expected = json.loads((ROOT/'data/processed/reference/block_coverage.json').read_text())
    expected = {row['geoid']:row['allocated_households'] for row in expected}
    compiled = ROOT/'pipelines/dbt/target/compiled/locker_location/tests'
    sql = {name:(compiled/(name+'.sql')).read_text() for name in ['household_conservation','allocation_invariants']}
    params = dict(host=str(SOCKET),port=PORT,dbname='locker_analytics',user='locker_transform')
    checks = []
    with psycopg.connect(**params,autocommit=True) as conn:
        actual = dict(conn.execute('SELECT block_geoid,modeled_households FROM analytics.mart_household_origins').fetchall())
        assert set(actual)==set(expected)
        delta = max(abs(float(value)-expected[key]) for key,value in actual.items())
        assert delta<1e-7,delta
        checks.append('All 14,357 block household weights match the frozen Python analysis')
        counts = conn.execute('SELECT regional_lockers,city_lockers,block_groups,eligible_block_groups,excluded_border_groups,census_blocks,demographic_estimates,map_features,modeled_households,unmatched_blocks FROM analytics.mart_study_summary').fetchone()
        assert counts[:8]==(91,28,625,621,4,14357,17558,153449),counts
        assert abs(float(counts[8])-256848)<1e-7 and counts[9]==0,counts
        checks.append('Source inventories, city spatial join, and study denominator reconcile')
        for table in ['source_snapshots','geographic_areas','census_blocks','demographic_estimates','map_features']:
            assert conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT')",('parcel.'+table,)).fetchone()[0]
            for privilege in ['INSERT','UPDATE','DELETE','TRUNCATE']:
                assert not conn.execute('SELECT has_table_privilege(current_user,%s,%s)',('parcel.'+table,privilege)).fetchone()[0]
        assert not conn.execute("SELECT has_schema_privilege(current_user,'parcel','CREATE')").fetchone()[0]
        assert not conn.execute("SELECT has_database_privilege(current_user,current_database(),'CREATE')").fetchone()[0]
        try:conn.execute('UPDATE parcel.census_blocks SET housing_units=0 WHERE false')
        except psycopg.errors.InsufficientPrivilege:pass
        else:raise AssertionError('Transformation role can modify collected inputs')
        checks.append('Transformation role reads inputs but cannot modify them or create source objects')
        target = conn.execute("SELECT block_geoid FROM analytics.mart_household_origins WHERE modeled_households>0 LIMIT 1").fetchone()[0]
        try:
            conn.execute('BEGIN')
            conn.execute('UPDATE analytics.mart_household_origins SET modeled_households=modeled_households+1 WHERE block_geoid=%s',(target,))
            assert conn.execute(sql['household_conservation']).fetchall()
        finally:conn.execute('ROLLBACK')
        checks.append('Conservation test detects an inflated household weight; fixture rolled back')
        try:
            conn.execute('BEGIN')
            conn.execute('UPDATE analytics.mart_household_origins SET modeled_households=-1 WHERE block_geoid=%s',(target,))
            assert conn.execute(sql['allocation_invariants']).fetchall()
        finally:conn.execute('ROLLBACK')
        checks.append('Allocation test detects a negative household weight; fixture rolled back')
        assert not conn.execute(sql['household_conservation']).fetchall()
        assert not conn.execute(sql['allocation_invariants']).fetchall()
    with psycopg.connect(**dict(params,user='locker_loader')) as conn:
        assert not conn.execute("SELECT has_schema_privilege(current_user,'analytics','CREATE')").fetchone()[0]
    checks.append('Ingestion role remains separate from transformation ownership')
    report = {'status':'passed','block_weights_compared':len(actual),
              'maximum_absolute_household_difference':delta,'checks':checks}
    (ROOT/'reports/validation/dbt_regression.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
