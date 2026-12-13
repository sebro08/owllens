{{ config(options={"partition_by": "year, month", "overwrite": true}) }}

-- Grain: one row per bank movement. Partitioned by year and month in Parquet.
select
    t.transaction_id,
    c.client_sk,
    t.client_id,
    cast(strftime(t.transaction_date, '%Y%m%d') as integer) as date_key,
    t.transaction_ts,
    t.category_code,
    t.transaction_type,
    t.channel,
    t.description,
    t.currency,
    t.amount,
    t.amount_crc,
    t.signed_amount_crc,
    t.is_amount_outlier,
    t.year,
    t.month
from {{ ref('silver_transactions') }} as t
left join {{ ref('dim_client') }} as c
    on c.client_id = t.client_id
   and t.transaction_ts >= c.valid_from
   and t.transaction_ts <  c.valid_to
