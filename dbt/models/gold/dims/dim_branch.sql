-- Branches with their geography (canton -> province, and planning region).
select
    branch_id,
    branch_name,
    canton,
    province,
    region
from {{ ref('silver_branches') }}
