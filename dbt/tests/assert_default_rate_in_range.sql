-- Business sanity check: among loans active and below 90 days past due at the
-- observation month, the share that reaches 90+ within the next 12 months must
-- fall inside the target range of the project plan (5% to 10% by default).
-- Recomputed from the gold fact, independently of the generator's ground truth.
with population as (
    select loan_id
    from {{ ref('fact_monthly_payments') }}
    where snapshot_month = cast('{{ var("observation_month") }}' as date)
      and is_active
      and days_past_due < 90
),

defaults as (
    select distinct loan_id
    from {{ ref('fact_monthly_payments') }}
    where snapshot_month >= cast('{{ var("observation_month") }}' as date)
      and snapshot_month <  cast('{{ var("observation_month") }}' as date) + interval 12 month
      and days_past_due >= 90
),

rate as (
    select avg(case when d.loan_id is not null then 1.0 else 0.0 end) as default_rate
    from population as p
    left join defaults as d using (loan_id)
)

select *
from rate
where default_rate not between {{ var('default_rate_min', 0.05) }} and {{ var('default_rate_max', 0.10) }}
