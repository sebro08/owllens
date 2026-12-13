-- Loan product catalog, typed. One row per product (type + currency).
select
    product_id,
    product_type,
    currency,
    min_amount,
    max_amount,
    cast(min_term_months as integer) as min_term_months,
    cast(max_term_months as integer) as max_term_months,
    min_annual_rate,
    max_annual_rate
from {{ bronze('products') }}
