-- OLAP integrity: the monthly grand total of the delinquency cube (all
-- dimensions rolled up) must equal the same sums computed straight from the fact.
with fact as (
    select
        snapshot_month,
        count(*) filter (where is_active)                       as active_loans,
        sum(outstanding_balance_crc) filter (where is_active)   as active_balance_crc
    from {{ ref('fact_monthly_payments') }}
    group by 1
),

cube as (
    select snapshot_month, active_loans, active_balance_crc
    from {{ ref('cube_delinquency') }}
    where grouping_level = 3
)

select f.snapshot_month, f.active_loans, c.active_loans as cube_active_loans
from fact as f
full outer join cube as c using (snapshot_month)
where f.active_loans is distinct from c.active_loans
   or abs(coalesce(f.active_balance_crc, 0) - coalesce(c.active_balance_crc, 0)) > 1
