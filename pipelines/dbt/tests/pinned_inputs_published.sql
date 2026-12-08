select 'dataset_not_published' as problem
where not exists(select 1 from {{ source('parcel','dataset_snapshots') }}
 where dataset_id={{ input_id('dataset_id') }} and status='published')
union all
select 'lockers_not_published'
where not exists(select 1 from {{ source('parcel','source_snapshots') }}
 where snapshot_id={{ input_id('locker_snapshot_id') }} and status='published')
union all
select 'missing_city'
where (select count(*) from {{ ref('stg_areas') }}
 where area_kind='city' and geoid={{ input_id('city_geoid') }})<>1
