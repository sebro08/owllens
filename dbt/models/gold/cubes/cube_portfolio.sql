/*
  Portfolio evolution by month: balance that is current, late (1-29 days),
  delinquent (30+), charged off in the month, and new disbursements.

  ROLLUP(product_type, product_id) follows the product hierarchy:
  product (e.g. PRD-VEH-USD) -> product type (vehicle) -> all products.
  That is a roll-up; reading it the other way round is a drill-down.
*/
with balances as (
    select
        f.snapshot_month,
        p.product_type,
        f.product_id,
        sum(f.outstanding_balance_crc) filter (where f.is_active and f.days_past_due = 0)  as current_balance_crc,
        sum(f.outstanding_balance_crc) filter (where f.is_active and f.days_past_due between 1 and 29) as late_balance_crc,
        sum(f.outstanding_balance_crc) filter (where f.is_30_plus)                         as delinquent_balance_crc,
        sum(f.outstanding_balance_crc) filter (where f.is_charged_off)                     as charged_off_balance_crc,
        count(*) filter (where f.is_active)                                                as active_loans
    from {{ ref('fact_monthly_payments') }} as f
    inner join {{ ref('dim_product') }} as p using (product_id)
    group by all
),

disbursements as (
    select
        l.disbursement_month as snapshot_month,
        l.product_id,
        count(*)                    as new_loans,
        sum(l.principal_amount_crc) as disbursed_crc
    from {{ ref('fact_loans') }} as l
    group by all
),

monthly as (
    select
        b.*,
        coalesce(d.new_loans, 0)     as new_loans,
        coalesce(d.disbursed_crc, 0) as disbursed_crc
    from balances as b
    left join disbursements as d using (snapshot_month, product_id)
)

select
    snapshot_month,
    coalesce(product_type, 'Total')                     as product_type,
    coalesce(product_id, 'Total')                       as product_id,
    grouping(product_type) + grouping(product_id)       as grouping_level,
    sum(active_loans)                                   as active_loans,
    round(coalesce(sum(current_balance_crc), 0), 2)     as current_balance_crc,
    round(coalesce(sum(late_balance_crc), 0), 2)        as late_balance_crc,
    round(coalesce(sum(delinquent_balance_crc), 0), 2)  as delinquent_balance_crc,
    round(coalesce(sum(charged_off_balance_crc), 0), 2) as charged_off_balance_crc,
    sum(new_loans)                                      as new_loans,
    round(sum(disbursed_crc), 2)                        as disbursed_crc
from monthly
group by snapshot_month, rollup (product_type, product_id)
