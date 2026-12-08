-- Estimated weights, not observed household locations; older housing stock is a proxy.
select b.dataset_id,b.block_geoid,b.block_group_geoid,b.population,b.housing_units,
 b.interior_point,g.release_id,g.wholly_in_city,g.households as block_group_households,
 g.household_margin_of_error as block_group_household_moe,
 case when g.wholly_in_city and g.block_housing_units>0
      then g.households*b.housing_units::numeric/g.block_housing_units else 0::numeric end as modeled_households,
 case when g.block_group_geoid is null then 'unmatched_block_group'
      when not g.wholly_in_city then 'excluded_border'
      when g.households is null then 'missing_household_estimate'
      when g.block_housing_units=0 then 'no_housing_weights'
      else 'allocated' end as allocation_status
from {{ ref('int_block_membership') }} b
left join {{ ref('int_blockgroup_households') }} g
 on b.dataset_id=g.dataset_id and b.block_group_geoid=g.block_group_geoid
