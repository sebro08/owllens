/*
  Bank movements, one row per transaction_id.

  Fixes: exact duplicates dropped; description normalized (upper case, single
  spaces) while the raw text is kept for the ML text classifier; debits with a
  negative sign made positive and flagged; absurd amounts (more than 20 times
  the client's own median amount in that category) flagged, not deleted.
  The client-level median works better than a global one because amounts are
  very skewed: a normal supermarket bill for one client is huge for another.
*/
with source as (
    select distinct
        transaction_id,
        client_id,
        cast(transaction_ts as timestamp) as transaction_ts,
        amount,
        currency,
        transaction_type,
        channel,
        description,
        category,
        cast(year as integer)             as year,
        cast(month as integer)            as month
    from {{ bronze('transactions', partitioned=true) }}
),

converted as (
    select
        s.transaction_id,
        s.client_id,
        s.transaction_ts,
        cast(s.transaction_ts as date)                               as transaction_date,
        s.year,
        s.month,
        s.transaction_type,
        s.channel,
        s.description                                                as description_raw,
        upper(trim(regexp_replace(s.description, '\s+', ' ', 'g')))  as description,
        s.category                                                   as category_code,
        s.currency,
        abs(s.amount)                                                as amount,
        s.amount < 0                                                 as is_sign_corrected,
        {{ to_crc('abs(s.amount)', 's.currency', 'fx.usd_crc_rate') }} as amount_crc
    from source as s
    left join {{ ref('silver_fx_rates') }} as fx
        on fx.rate_month = {{ fx_month('s.transaction_ts') }}
),

client_reference as (
    select client_id, category_code, median(amount_crc) as median_amount_crc
    from converted
    group by all
)

select
    c.*,
    case when c.transaction_type = 'credit' then c.amount_crc else -c.amount_crc end as signed_amount_crc,
    c.amount_crc > 20 * r.median_amount_crc                                          as is_amount_outlier
from converted as c
left join client_reference as r using (client_id, category_code)
