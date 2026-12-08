-- Both input IDs are exposed; source access flags do not verify public availability.
select a.dataset_id,l.*,a.geoid as city_geoid
from {{ ref('stg_lockers') }} l
join {{ ref('stg_areas') }} a on a.area_kind='city'
 and a.geoid={{ input_id('city_geoid') }} and public.ST_Covers(a.geom,l.geom)
