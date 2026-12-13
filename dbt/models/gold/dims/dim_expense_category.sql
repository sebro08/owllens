-- Spending categories for bank movements. is_risky marks categories that the
-- risk model treats as warning signs (gambling, payments to other lenders).
select
    category_code,
    category_name_es,
    is_risky,
    category_code = 'income' as is_income
from {{ ref('silver_expense_categories') }}
