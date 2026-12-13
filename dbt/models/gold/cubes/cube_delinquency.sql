/*
  Delinquency cube: share of the active portfolio 30+, 60+ and 90+ days past due,
  by month, product type, income segment and region.

  GROUP BY snapshot_month, CUBE(...) computes every combination of the three
  dimensions (2^3 = 8 grouping sets) for each month in a single pass:
  product x segment x region, product only, region only, ..., and the monthly total.
  A rolled-up dimension shows 'Total'; grouping_level says how many dimensions
  were rolled up (0 = most detailed, 3 = monthly total).

  Rates are by balance (what risk teams usually report) and by number of loans.
*/
with base as (
    select
        f.snapshot_month,
        p.product_type,
        c.income_segment,
        c.region,
        f.is_active,
        f.is_30_plus,
        f.is_60_plus,
        f.is_90_plus,
        f.is_charged_off,
        f.outstanding_balance_crc
    from {{ ref('fact_monthly_payments') }} as f
    inner join {{ ref('dim_product') }} as p using (product_id)
    inner join {{ ref('dim_client') }}  as c using (client_sk)
)

select
    snapshot_month,
    coalesce(product_type, 'Total')                                          as product_type,
    coalesce(income_segment, 'Total')                                        as income_segment,
    coalesce(region, 'Total')                                                as region,
    grouping(product_type) + grouping(income_segment) + grouping(region)     as grouping_level,
    count(*) filter (where is_active)                                        as active_loans,
    count(*) filter (where is_30_plus)                                       as loans_30_plus,
    count(*) filter (where is_60_plus)                                       as loans_60_plus,
    count(*) filter (where is_90_plus)                                       as loans_90_plus,
    count(*) filter (where is_charged_off)                                   as loans_charged_off,
    round(sum(outstanding_balance_crc) filter (where is_active), 2)          as active_balance_crc,
    round(sum(outstanding_balance_crc) filter (where is_30_plus), 2)         as balance_30_plus_crc,
    round(sum(outstanding_balance_crc) filter (where is_60_plus), 2)         as balance_60_plus_crc,
    round(sum(outstanding_balance_crc) filter (where is_90_plus), 2)         as balance_90_plus_crc,
    round(sum(outstanding_balance_crc) filter (where is_charged_off), 2)     as charged_off_balance_crc,
    round(coalesce(sum(outstanding_balance_crc) filter (where is_30_plus), 0)
          / nullif(sum(outstanding_balance_crc) filter (where is_active), 0), 6) as delinquency_rate_30,
    round(coalesce(sum(outstanding_balance_crc) filter (where is_60_plus), 0)
          / nullif(sum(outstanding_balance_crc) filter (where is_active), 0), 6) as delinquency_rate_60,
    round(coalesce(sum(outstanding_balance_crc) filter (where is_90_plus), 0)
          / nullif(sum(outstanding_balance_crc) filter (where is_active), 0), 6) as delinquency_rate_90,
    round(count(*) filter (where is_30_plus)
          / nullif(count(*) filter (where is_active), 0), 6)                 as delinquency_rate_30_count
from base
group by snapshot_month, cube (product_type, income_segment, region)
