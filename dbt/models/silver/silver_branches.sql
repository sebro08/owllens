-- Branch catalog. One row per branch.
select
    branch_id,
    trim(branch_name) as branch_name,
    trim(canton)      as canton,
    trim(province)    as province,
    trim(region)      as region
from {{ bronze('branches') }}
