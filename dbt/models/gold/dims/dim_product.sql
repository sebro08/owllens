-- Loan products. Natural key product_id (e.g. PRD-VEH-USD) is short and stable,
-- so it is used directly as the dimension key.
select
    product_id,
    product_type,
    case product_type
        when 'personal'    then 'Personal'
        when 'vehicle'     then 'Vehicular'
        when 'mortgage'    then 'Hipotecario'
        when 'credit_card' then 'Tarjeta de crédito'
    end                 as product_type_es,
    currency,
    min_amount,
    max_amount,
    min_term_months,
    max_term_months,
    min_annual_rate,
    max_annual_rate
from {{ ref('silver_products') }}
