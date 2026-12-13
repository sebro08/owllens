-- Cleaning must remove duplicates, never real clients: silver has exactly one
-- row per distinct client_id found in bronze.
select
    (select count(distinct client_id) from {{ bronze('clients') }}) as bronze_clients,
    (select count(*) from {{ ref('silver_clients') }})               as silver_clients
where bronze_clients <> silver_clients
