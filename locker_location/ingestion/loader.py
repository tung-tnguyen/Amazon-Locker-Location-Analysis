"""Ingest immutable locker snapshots and retain source access flags."""

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile
import uuid

import psycopg
from psycopg.types.json import Jsonb

from locker_location.config import ROOT
CONTRACT = 'amazon-lockers-v1'
TRANSFORM = 'locker-normalization-v1'
PATTERNS = ('grid_*.json', 'offset_*.json', 'verify_*.json')


class ContractError(ValueError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def prepare_snapshot(source_dir=ROOT/'data/raw/lockers', archive=ROOT/'data/raw/snapshots/lockers'):
    """Read each file once, then atomically preserve that exact byte bundle."""
    paths = sorted({p for pattern in PATTERNS for p in Path(source_dir).glob(pattern)})
    if not paths:
        raise ContractError('no_source_files')
    payloads, entries = {}, []
    for path in paths:
        before = path.stat()
        body = path.read_bytes()
        after = path.stat()
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            raise ContractError('source_changed_during_read')
        payloads[path.name] = body
        entries.append({'file_name': path.name, 'sha256': hashlib.sha256(body).hexdigest(),
                        'byte_count': len(body), 'collected_at': datetime.fromtimestamp(
                            before.st_mtime, timezone.utc).isoformat(),
                        'timestamp_basis': 'source_file_mtime_proxy'})
    contract_bytes = (ROOT/'configs/locker_contract_v1.json').read_bytes()
    contract = json.loads(contract_bytes)
    if contract['contract_version'] != CONTRACT or contract['transform_version'] != TRANSFORM:
        raise ContractError('contract_version_mismatch')
    manifest = {'contract_version': CONTRACT, 'transform_version': TRANSFORM,
                'contract_sha256': hashlib.sha256(contract_bytes).hexdigest(),
                'source': 'Amazon public location selector',
                'scope': 'All LOCKER records returned by the supplied searches; includes suburbs',
                'files': entries}
    sid = hashlib.sha256(canonical(manifest)).hexdigest()
    archive = Path(archive)
    archive.mkdir(parents=True, exist_ok=True)
    target = archive/sid
    with tempfile.TemporaryDirectory(prefix='.prepare-', dir=archive) as tmp:
        folder = Path(tmp)
        (folder/'raw').mkdir()
        for name, body in payloads.items():
            (folder/'raw'/name).write_bytes(body)
        (folder/'manifest.json').write_bytes(canonical(manifest))
        try:
            folder.rename(target)
        except OSError:
            if not target.is_dir():
                raise
    # Refuse to reuse a tampered/missing archive, including on a skip-existing run.
    if (target/'manifest.json').read_bytes() != canonical(manifest):
        raise ContractError('archive_manifest_mismatch')
    for entry in entries:
        if (target/'raw'/entry['file_name']).read_bytes() != payloads[entry['file_name']]:
            raise ContractError('archive_content_mismatch')
    return sid, manifest, target


def optional_text(value):
    if value is not None and not isinstance(value, str):
        raise ContractError('invalid_text_field')
    return value


def normalize(record):
    key = record.get('id')
    if not isinstance(key, str) or not re.fullmatch(r'[1-9][0-9]*', key):
        raise ContractError('invalid_locker_id')
    name = record.get('name')
    if not isinstance(name, str) or not name.strip():
        raise ContractError('missing_locker_name')
    loc = record.get('location')
    if not isinstance(loc, dict):
        raise ContractError('missing_coordinates')
    for field, limit in (('longitude', 180), ('latitude', 90)):
        value = loc.get(field)
        if type(value) not in (int, float) or not math.isfinite(value) or not -limit <= value <= limit:
            raise ContractError('invalid_coordinates')
    flag = record.get('isRestricted')
    if flag is not None and type(flag) is not bool:
        raise ContractError('invalid_restriction_flag')
    hours = record.get('operationalInfo', [])
    if not isinstance(hours, list):
        raise ContractError('invalid_hours')
    for hour in hours:
        if not isinstance(hour, dict) or not all(isinstance(hour.get(k), str) and hour[k].strip()
                for k in ('operationalDayOfWeek', 'operationalHours')):
            raise ContractError('invalid_hours')
    return {'locker_id': key, 'locker_name': name, 'longitude': loc['longitude'], 'latitude': loc['latitude'],
            'address': [optional_text(record.get(k)) for k in ('addressLine1','addressLine2','addressLine3')],
            'city_label': optional_text(record.get('city')), 'postal_code': optional_text(record.get('postalCode')),
            'reported_hours': sorted(hours, key=lambda x: canonical(x)), 'source_restriction_flag': flag}


def publish(conn, sid, run_id, manifest, folder):
    """Called inside a single transaction: staging, curated rows, run, publication."""
    observations, links = {}, []
    processed = excluded = 0
    for entry in manifest['files']:
        try:
            response = json.loads((folder/'raw'/entry['file_name']).read_bytes())
        except (ValueError, UnicodeError) as error:
            raise ContractError('invalid_source_json') from error
        if not isinstance(response, dict) or response.get('isErrored') is not False or not isinstance(response.get('locationList'), list):
            raise ContractError('invalid_locator_response')
        for ordinal, record in enumerate(response['locationList'], 1):
            if not isinstance(record, dict) or not isinstance(record.get('accessPointType'), str):
                raise ContractError('invalid_pickup_record')
            conn.execute('INSERT INTO parcel.staging_records VALUES(%s,%s,%s,%s,%s)',
                         (run_id,sid,entry['file_name'],ordinal,Jsonb(record)))
            processed += 1
            if record['accessPointType'] != 'LOCKER':
                excluded += 1
                continue
            value = normalize(record)
            key = value['locker_id']
            if key in observations and observations[key]['value'] != value:
                raise ContractError('conflicting_locker_records')
            observation = observations.setdefault(key, {'value': value, 'times': []})
            observation['times'].append(entry['collected_at'])
            links.append((sid,key,entry['file_name'],ordinal))
    if not observations:
        raise ContractError('empty_locker_snapshot')
    for key, item in observations.items():
        r = item['value']
        times = [datetime.fromisoformat(t) for t in item['times']]
        conn.execute('''INSERT INTO parcel.locker_observations
            (snapshot_id,locker_id,locker_name,longitude,latitude,address,city_label,postal_code,
             reported_hours,source_restriction_flag,collected_first_at,collected_last_at)
             VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
             (sid,key,r['locker_name'],r['longitude'],r['latitude'],Jsonb(r['address']),r['city_label'],
              r['postal_code'],Jsonb(r['reported_hours']),r['source_restriction_flag'],min(times),max(times)))
    with conn.cursor() as cursor:
        cursor.executemany('INSERT INTO parcel.observation_sources VALUES(%s,%s,%s,%s)', links)
    counts = {'records_processed': processed, 'nonlocker_records_excluded': excluded,
              'locker_source_records': len(links), 'duplicate_locker_records_collapsed': len(links)-len(observations),
              'locker_observations': len(observations), 'source_files': len(manifest['files'])}
    reconcile(conn, sid, counts)
    conn.execute('DELETE FROM parcel.staging_records WHERE run_id=%s', (run_id,))
    conn.execute("UPDATE parcel.source_snapshots SET status='published',published_at=clock_timestamp() WHERE snapshot_id=%s", (sid,))
    conn.execute("UPDATE parcel.ingestion_runs SET status='succeeded',finished_at=clock_timestamp(),counts=%s WHERE run_id=%s", (Jsonb(counts),run_id))
    return counts


def reconcile(conn, sid, counts):
    actual = conn.execute('SELECT count(*) FROM parcel.locker_observations WHERE snapshot_id=%s',(sid,)).fetchone()[0]
    links = conn.execute('SELECT count(*) FROM parcel.observation_sources WHERE snapshot_id=%s',(sid,)).fetchone()[0]
    if actual != counts['locker_observations'] or links != counts['locker_source_records']:
        raise ContractError('count_reconciliation_failed')


def load_snapshot(params, source_dir=ROOT/'data/raw/lockers', archive=ROOT/'data/raw/snapshots/lockers'):
    run_id = str(uuid.uuid4())
    report = {'run_id': run_id, 'status': 'failed'}
    try:
        sid, manifest, folder = prepare_snapshot(source_dir, archive)
    except (OSError, ValueError) as error:
        report['error_code'] = str(error) if isinstance(error, ContractError) else 'snapshot_preparation_failed'
        return report
    report.update(snapshot_id=sid, raw_snapshot_path=str(folder))
    key = int.from_bytes(bytes.fromhex(sid)[:8], 'big', signed=True)
    registered = False
    try:
        with psycopg.connect(**params, autocommit=True, connect_timeout=5) as conn:
            if not conn.execute('SELECT pg_try_advisory_lock(%s)',(key,)).fetchone()[0]:
                return {**report, 'error_code': 'snapshot_busy'}
            # Closing this session releases its lock on every success/error path.
            with conn.transaction():
                conn.execute('INSERT INTO parcel.source_snapshots(snapshot_id,contract_version,manifest) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING', (sid,CONTRACT,Jsonb(manifest)))
                existing = conn.execute('SELECT status,manifest FROM parcel.source_snapshots WHERE snapshot_id=%s',(sid,)).fetchone()
                if existing[1] != manifest:
                    raise ContractError('registered_manifest_mismatch')
                for e in manifest['files']:
                    conn.execute('INSERT INTO parcel.source_files VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                                 (sid,e['file_name'],e['sha256'],e['byte_count'],e['collected_at'],e['timestamp_basis']))
                # With the exclusive snapshot lock held, earlier running attempts no longer own it.
                conn.execute("UPDATE parcel.ingestion_runs SET status='abandoned',finished_at=clock_timestamp(),error_code='previous_session_ended' WHERE snapshot_id=%s AND status='running'",(sid,))
                skip = existing[0] == 'published'
                conn.execute('INSERT INTO parcel.ingestion_runs(run_id,snapshot_id,status,finished_at,counts) VALUES(%s,%s,%s,CASE WHEN %s THEN clock_timestamp() ELSE NULL END,%s)',
                             (run_id,sid,'skipped_existing' if skip else 'running',skip,Jsonb({'records_processed':0} if skip else {})))
            registered = True
            if skip:
                return {**report, 'status':'skipped_existing', 'counts':{'records_processed':0}}
            try:
                with conn.transaction():
                    counts = publish(conn,sid,run_id,manifest,folder)
            except ContractError as error:
                conn.execute("UPDATE parcel.ingestion_runs SET status='failed',finished_at=clock_timestamp(),error_code=%s WHERE run_id=%s",(str(error),run_id))
                return {**report, 'error_code':str(error)}
            return {**report, 'status':'succeeded', 'counts':counts}
    except (psycopg.Error, ContractError):
        # A broken connection during COMMIT is not proof of rollback. Run status
        # and observations commit together; inspect that state on a fresh session.
        if registered:
            try:
                with psycopg.connect(**params, autocommit=True, connect_timeout=5) as check:
                    row = check.execute('SELECT status,counts FROM parcel.ingestion_runs WHERE run_id=%s',(run_id,)).fetchone()
                    if row and row[0] == 'succeeded':
                        return {**report, 'status':'succeeded', 'counts':row[1], 'recovered_commit_result':True}
                    if row and row[0] == 'running':
                        check.execute("UPDATE parcel.ingestion_runs SET status='failed',finished_at=clock_timestamp(),error_code='database_error' WHERE run_id=%s AND status='running'",(run_id,))
            except psycopg.Error:
                return {**report, 'status':'unknown_commit', 'error_code':'database_state_unconfirmed'}
        return {**report, 'error_code':'database_error'}
