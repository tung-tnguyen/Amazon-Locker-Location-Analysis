-- Run against locker_analytics as locker_loader after installing/loading parcel data.
SELECT snapshot_id, count(*) AS regional_locker_observations,
       count(*) FILTER (WHERE public_access_status='unverified') AS access_unverified
FROM parcel.published_locker_observations GROUP BY snapshot_id;

SELECT run_id, snapshot_id, status, error_code, counts
FROM parcel.ingestion_runs ORDER BY started_at DESC LIMIT 10;

SELECT count(*) AS staging_records_remaining FROM parcel.staging_records;
