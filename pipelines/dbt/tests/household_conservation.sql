with totals as (
 select dataset_id,block_group_geoid,sum(modeled_households) as allocated
 from {{ ref('mart_household_origins') }} group by 1,2
)
select g.*
from {{ ref('int_blockgroup_households') }} g
left join totals t using(dataset_id,block_group_geoid)
where g.wholly_in_city and g.block_housing_units>0
 and abs(coalesce(t.allocated,0)-g.households)>0.000001
