/*
  Vintage (cohort) analysis: for loans disbursed in the same month (the cohort),
  the share that has ever reached 30+ or 90+ days past due after N months on book.
  Comparing cohorts at the same age shows whether newer lending is better or
  worse than older lending, without waiting for loans to mature.

  Only cohorts disbursed inside the payment history window are included,
  because older loans have no history from month 0.

  GROUPING SETS: one set per product type and one for all products ('Total').
*/
with history as (
    select min(snapshot_month) as first_month, max(snapshot_month) as last_month
    from {{ ref('fact_monthly_payments') }}
),

-- One row per loan: its cohort and the first month on book it hit 30+ / 90+.
loans as (
    select
        f.loan_id,
        f.cohort_month,
        p.product_type,
        min(f.months_on_book) filter (where f.days_past_due >= 30) as first_30_mob,
        min(f.months_on_book) filter (where f.days_past_due >= 90) as first_90_mob
    from {{ ref('fact_monthly_payments') }} as f
    inner join {{ ref('dim_product') }} as p using (product_id)
    cross join history as h
    where f.cohort_month >= h.first_month
    group by all
),

-- Every cohort is observed from month 0 up to its age at the last snapshot.
grid as (
    select
        l.*,
        mob.months_on_book
    from loans as l
    cross join history as h
    cross join lateral (
        select unnest(range(0, date_diff('month', l.cohort_month, h.last_month) + 1)) as months_on_book
    ) as mob
)

select
    cohort_month,
    coalesce(product_type, 'Total')                                       as product_type,
    months_on_book,
    count(*)                                                              as cohort_loans,
    count(*) filter (where first_30_mob <= months_on_book)                as loans_ever_30_plus,
    count(*) filter (where first_90_mob <= months_on_book)                as loans_ever_90_plus,
    round(count(*) filter (where first_30_mob <= months_on_book) / count(*), 6) as ever_30_plus_rate,
    round(count(*) filter (where first_90_mob <= months_on_book) / count(*), 6) as ever_90_plus_rate
from grid
group by grouping sets ((cohort_month, product_type, months_on_book), (cohort_month, months_on_book))
