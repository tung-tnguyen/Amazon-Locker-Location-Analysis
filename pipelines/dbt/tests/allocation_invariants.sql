select * from {{ ref('mart_household_origins') }}
where modeled_households<0 or modeled_households is null
 or (allocation_status<>'allocated' and modeled_households<>0)
 or (housing_units=0 and modeled_households<>0)
