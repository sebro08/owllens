/*
  Grain: one row per loan and month (periodic snapshot).
  The client version is the one valid at the end of the snapshot month.
*/
with payments as (
    select
        p.*,
        l.client_id,
        l.product_id,
        l.branch_id,
        l.disbursement_month
    from {{ ref('silver_monthly_payments') }} as p
    inner join {{ ref('silver_loans') }} as l using (loan_id)
)

select
    p.loan_id,
    p.snapshot_month,
    cast(strftime(p.snapshot_month, '%Y%m%d') as integer)       as snapshot_date_key,
    c.client_sk,
    p.client_id,
    p.product_id,
    p.branch_id,
    p.disbursement_month                                         as cohort_month,
    date_diff('month', p.disbursement_month, p.snapshot_month)   as months_on_book,
    p.currency,
    p.installment_due,
    p.installment_due_crc,
    p.amount_paid,
    p.amount_paid_crc,
    p.is_amount_paid_missing,
    p.outstanding_balance,
    p.outstanding_balance_crc,
    p.days_past_due,
    p.delinquency_bucket,
    p.loan_status,
    p.loan_status = 'active'                                     as is_active,
    p.loan_status = 'active' and p.days_past_due >= 30           as is_30_plus,
    p.loan_status = 'active' and p.days_past_due >= 60           as is_60_plus,
    p.loan_status = 'active' and p.days_past_due >= 90           as is_90_plus,
    p.loan_status = 'charged_off'                                as is_charged_off,
    p.year,
    p.month
from payments as p
left join {{ ref('dim_client') }} as c
    on c.client_id = p.client_id
   and last_day(p.snapshot_month) >= c.valid_from
   and last_day(p.snapshot_month) <  c.valid_to
