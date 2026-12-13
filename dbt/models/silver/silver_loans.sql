/*
  Loans, typed, with amounts also expressed in colones (CRC).
  USD loans are converted with the exchange rate of the disbursement month.
  Loans disbursed before the first available rate use the earliest rate.
*/
with loans as (
    select
        loan_id,
        client_id,
        product_id,
        branch_id,
        cast(disbursement_date as date)          as disbursement_date,
        principal_amount,
        currency,
        cast(term_months as integer)             as term_months,
        annual_interest_rate,
        monthly_installment
    from {{ bronze('loans') }}
)

select
    l.*,
    date_trunc('month', l.disbursement_date)::date            as disbursement_month,
    {{ to_crc('l.principal_amount', 'l.currency', 'fx.usd_crc_rate') }}     as principal_amount_crc,
    {{ to_crc('l.monthly_installment', 'l.currency', 'fx.usd_crc_rate') }}  as monthly_installment_crc
from loans as l
left join {{ ref('silver_fx_rates') }} as fx
    on fx.rate_month = {{ fx_month('l.disbursement_date') }}
