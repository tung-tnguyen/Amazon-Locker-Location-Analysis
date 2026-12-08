with housing as (
 select dataset_id,block_group_geoid,sum(housing_units) as block_housing_units
 from {{ ref('int_block_membership') }} group by 1,2
)
select a.dataset_id,a.geoid as block_group_geoid,
 (a.attributes->>'whole_blockgroup_within_city')::boolean as wholly_in_city,
 d.release_id,d.estimate as households,d.margin_of_error as household_margin_of_error,
 coalesce(h.block_housing_units,0) as block_housing_units
from {{ ref('stg_areas') }} a
left join {{ ref('stg_demographics') }} d
 on d.dataset_id=a.dataset_id and d.geoid=a.geoid
 and d.area_kind='block_group' and d.variable_id='B11001001'
left join housing h on a.dataset_id=h.dataset_id and a.geoid=h.block_group_geoid
where a.area_kind='block_group'
