-- Match the established analysis: interior points strictly within a 2024 block group.
-- A missing match is retained; duplicate spatial matches fail the uniqueness test.
select b.dataset_id,b.geoid as block_geoid,g.geoid as block_group_geoid,
 b.population,b.housing_units,b.interior_point
from {{ ref('stg_blocks') }} b
left join {{ ref('stg_areas') }} g
 on b.dataset_id=g.dataset_id and g.area_kind='block_group'
 and public.ST_Within(b.interior_point,g.geom)
