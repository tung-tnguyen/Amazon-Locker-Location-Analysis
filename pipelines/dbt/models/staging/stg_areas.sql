select a.*
from {{ source('parcel','geographic_areas') }} a
join {{ source('parcel','dataset_snapshots') }} s using(dataset_id)
where s.status='published' and a.dataset_id={{ input_id('dataset_id') }}
