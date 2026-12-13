-- Spending categories used to label bank movements.
select
    category_code,
    category_name_es,
    cast(is_risky as boolean) as is_risky
from {{ bronze('expense_categories') }}
