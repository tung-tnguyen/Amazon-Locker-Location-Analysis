-- These views show only published data. Keep dataset IDs explicit when comparing releases.
SELECT dataset_id,status,published_at FROM parcel.dataset_snapshots ORDER BY published_at DESC;
SELECT dataset_id,area_kind,count(*) FROM parcel.published_areas GROUP BY dataset_id,area_kind;
SELECT dataset_id,feature_kind,count(*) FROM parcel.published_map_features GROUP BY dataset_id,feature_kind;
SELECT dataset_id,area_kind,release_id,count(*) FROM parcel.published_demographics GROUP BY dataset_id,area_kind,release_id;
SELECT dataset_id,locker_snapshot_id,count(*) AS lockers_in_detroit
FROM parcel.locker_city_membership GROUP BY dataset_id,locker_snapshot_id;
