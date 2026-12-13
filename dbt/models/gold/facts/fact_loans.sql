-- Grain: one row per loan, at disbursement.
-- client_sk points to the client version valid on the disbursement date.
select
    l.loan_id,
    c.client_sk,
    l.client_id,
    l.product_id,
    l.branch_id,
    cast(strftime(l.disbursement_date, '%Y%m%d') as integer) as disbursement_date_key,
    l.disbursement_date,
    l.disbursement_month,
    l.currency,
    l.principal_amount,
    l.principal_amount_crc,
    l.term_months,
    l.annual_interest_rate,
    l.monthly_installment,
    l.monthly_installment_crc,
    -- Debt-to-income at origination: installment over the income known at that time.
    round(l.monthly_installment_crc / nullif(c.monthly_income_crc, 0), 4) as installment_to_income
from {{ ref('silver_loans') }} as l
left join {{ ref('dim_client') }} as c
    on c.client_id = l.client_id
   and l.disbursement_date >= c.valid_from
   and l.disbursement_date <  c.valid_to
