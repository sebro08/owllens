/*
  Client dimension, SCD type 2.

  Every time a tracked attribute changes (monthly income, marital status or
  canton) the client gets a new row ("version"). Each version is valid in
  [valid_from, valid_to). Facts join to the version that was valid when the
  event happened, so a payment from 2024 sees the client's 2024 income, not
  today's. That keeps history honest and avoids leaking future information.

  The first version starts at 1900-01-01 so that any fact always finds a version.
  The current version ends at 9999-12-31 and has is_current = true.
*/
with base as (
    select * from {{ ref('silver_clients') }}
),

-- Running state after each change: the latest value of every tracked field.
changes as (
    select
        client_id,
        change_id,
        changed_at,
        last_value(case when field_name = 'monthly_income' then new_value end ignore nulls) over w as income_value,
        last_value(case when field_name = 'marital_status' then new_value end ignore nulls) over w as marital_value,
        last_value(case when field_name = 'canton'         then new_value end ignore nulls) over w as canton_value
    from {{ ref('silver_client_updates') }}
    window w as (
        partition by client_id
        order by changed_at, change_id
        rows between unbounded preceding and current row
    )
),

-- If a client has two changes at the same timestamp, keep the state after the last one.
change_versions as (
    select *
    from changes
    qualify row_number() over (partition by client_id, changed_at order by change_id desc) = 1
),

versions as (
    select
        b.client_id,
        timestamp '1900-01-01'  as valid_from,
        b.monthly_income,
        b.marital_status,
        b.canton
    from base as b

    union all

    select
        b.client_id,
        c.changed_at                                              as valid_from,
        coalesce(try_cast(c.income_value as double), b.monthly_income) as monthly_income,
        coalesce(c.marital_value, b.marital_status)               as marital_status,
        coalesce(c.canton_value, b.canton)                        as canton
    from change_versions as c
    inner join base as b using (client_id)
),

timed as (
    select
        *,
        coalesce(
            lead(valid_from) over (partition by client_id order by valid_from),
            timestamp '9999-12-31'
        ) as valid_to,
        row_number() over (partition by client_id order by valid_from) as version_number
    from versions
),

with_money as (
    select
        t.*,
        b.income_currency,
        {{ to_crc('t.monthly_income', 'b.income_currency', 'fx.usd_crc_rate') }} as monthly_income_crc
    from timed as t
    inner join base as b using (client_id)
    left join {{ ref('silver_fx_rates') }} as fx
        -- Income in USD is valued at the rate of the month the version starts.
        on fx.rate_month = {{ fx_month("greatest(t.valid_from, timestamp '2000-01-01')") }}
)

select
    md5(m.client_id || '|' || cast(m.valid_from as varchar))  as client_sk,
    m.client_id,
    m.version_number,
    m.valid_from,
    m.valid_to,
    m.valid_to = timestamp '9999-12-31'                       as is_current,
    b.national_id,
    b.first_name || ' ' || b.last_name_1 || ' ' || b.last_name_2 as full_name,
    b.gender,
    b.birth_date,
    date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) as age_at_observation,
    case
        when date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) < 25 then '18-24'
        when date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) < 35 then '25-34'
        when date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) < 45 then '35-44'
        when date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) < 55 then '45-54'
        when date_diff('year', b.birth_date, cast('{{ var("observation_month") }}' as date)) < 65 then '55-64'
        else '65+'
    end                                                       as age_band,
    m.marital_status,
    b.occupation,
    b.employment_sector,
    b.employment_start_date,
    m.monthly_income,
    m.income_currency,
    m.monthly_income_crc,
    case
        when m.monthly_income_crc is null    then 'unknown'
        when m.monthly_income_crc < 500000   then '1 low (<500k)'
        when m.monthly_income_crc < 1000000  then '2 lower-middle (500k-1M)'
        when m.monthly_income_crc < 2000000  then '3 middle (1M-2M)'
        when m.monthly_income_crc < 4000000  then '4 upper-middle (2M-4M)'
        else '5 high (4M+)'
    end                                                       as income_segment,
    m.canton,
    geo.province,
    geo.region,
    b.home_branch_id,
    b.customer_since,
    b.is_income_missing,
    b.is_income_corrected,
    b.is_occupation_missing
from with_money as m
inner join base as b using (client_id)
left join {{ ref('cr_cantons') }} as geo
    on geo.canton = m.canton
