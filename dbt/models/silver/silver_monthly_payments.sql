/*
  Monthly payment snapshot: one row per loan and month.

  Fixes: exact duplicates dropped; amount_paid NULL is kept NULL and flagged
  (we do not invent payments). Adds CRC amounts and a delinquency bucket.
*/
with source as (
    select distinct
        loan_id,
        cast(snapshot_month as date)  as snapshot_month,
        installment_due,
        amount_paid,
        outstanding_balance,
        cast(days_past_due as integer) as days_past_due,
        loan_status,
        currency,
        cast(year as integer)          as year,
        cast(month as integer)         as month
    from {{ bronze('monthly_payments', partitioned=true) }}
)

select
    s.loan_id,
    s.snapshot_month,
    s.year,
    s.month,
    s.currency,
    s.installment_due,
    s.amount_paid,
    s.amount_paid is null                                              as is_amount_paid_missing,
    s.outstanding_balance,
    {{ to_crc('s.installment_due', 's.currency', 'fx.usd_crc_rate') }}     as installment_due_crc,
    {{ to_crc('s.amount_paid', 's.currency', 'fx.usd_crc_rate') }}         as amount_paid_crc,
    {{ to_crc('s.outstanding_balance', 's.currency', 'fx.usd_crc_rate') }} as outstanding_balance_crc,
    s.days_past_due,
    case
        when s.days_past_due = 0  then '0 current'
        when s.days_past_due < 30 then '1-29'
        when s.days_past_due < 60 then '30-59'
        when s.days_past_due < 90 then '60-89'
        else '90+'
    end                                                                as delinquency_bucket,
    s.loan_status
from source as s
left join {{ ref('silver_fx_rates') }} as fx
    on fx.rate_month = {{ fx_month('s.snapshot_month') }}
