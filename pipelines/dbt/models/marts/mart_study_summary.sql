select {{ input_id('dataset_id') }}::text as dataset_id,
 {{ input_id('locker_snapshot_id') }}::text as locker_snapshot_id,
 {{ input_id('city_geoid') }}::text as city_geoid,
 (select count(*) from {{ ref('stg_lockers') }}) as regional_lockers,
 (select count(*) from {{ ref('mart_city_lockers') }}) as city_lockers,
 (select count(*) from {{ ref('stg_areas') }} where area_kind='block_group') as block_groups,
 (select count(*) from {{ ref('int_blockgroup_households') }} where wholly_in_city) as eligible_block_groups,
 (select count(*) from {{ ref('int_blockgroup_households') }} where not wholly_in_city) as excluded_border_groups,
 (select count(*) from {{ ref('mart_household_origins') }}) as census_blocks,
 (select count(*) from {{ ref('stg_demographics') }}) as demographic_estimates,
 (select count(*) from {{ ref('stg_map_features') }}) as map_features,
 (select sum(modeled_households) from {{ ref('mart_household_origins') }}) as modeled_households,
 (select coalesce(sum(households),0) from {{ ref('int_blockgroup_households') }}
  where wholly_in_city and block_housing_units=0) as households_without_housing_weights,
 (select count(*) from {{ ref('mart_household_origins') }}
  where allocation_status='unmatched_block_group') as unmatched_blocks
