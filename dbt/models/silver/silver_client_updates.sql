-- Change log of slowly changing client attributes (income, marital status, canton).
-- Feeds the SCD type 2 dimension dim_client.
select distinct
    change_id,
    client_id,
    cast(changed_at as timestamp) as changed_at,
    field_name,
    old_value,
    new_value
from {{ bronze('client_updates') }}
