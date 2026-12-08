select 'blocks_missing_from_mart' as problem
where (select count(*) from {{ ref('stg_blocks') }} )<>
 (select count(*) from {{ ref('mart_household_origins') }})
union all
select 'empty_blocks' where not exists(select 1 from {{ ref('stg_blocks') }})
union all
select 'empty_block_groups' where not exists(select 1 from {{ ref('int_blockgroup_households') }})
