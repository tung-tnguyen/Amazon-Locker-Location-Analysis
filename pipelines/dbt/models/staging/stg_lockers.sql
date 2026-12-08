select snapshot_id as locker_snapshot_id,locker_id,locker_name,longitude,latitude,
 city_label,postal_code,address,source_restriction_flag,public_access_status,reported_hours,
 public.ST_SetSRID(public.ST_MakePoint(longitude,latitude),4326) as geom
from {{ source('parcel','published_locker_observations') }}
where snapshot_id={{ input_id('locker_snapshot_id') }}
