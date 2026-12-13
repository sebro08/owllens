-- SCD type 2 rules for dim_client:
--   1. every client has exactly one current version;
--   2. versions of the same client do not overlap and leave no gaps.
-- Returns the offending rows (a passing test returns nothing).
with ordered as (
    select
        client_id,
        valid_from,
        valid_to,
        is_current,
        lead(valid_from) over (partition by client_id order by valid_from) as next_valid_from
    from {{ ref('dim_client') }}
),

bad_chain as (
    select client_id, 'gap or overlap' as problem
    from ordered
    where next_valid_from is not null and next_valid_from <> valid_to
       or valid_from >= valid_to
),

bad_current as (
    select client_id, 'current versions = ' || count(*) filter (where is_current) as problem
    from ordered
    group by client_id
    having count(*) filter (where is_current) <> 1
)

select * from bad_chain
union all
select * from bad_current
