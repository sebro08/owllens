/*
  Clean client master data. One row per client_id.

  Problems fixed here (all injected on purpose by the generator):
    - exact duplicate rows                      -> dropped
    - province typed by hand ("SAN JOSE", " San José ") -> matched to the canonical name
    - birth_date as DD/MM/YYYY                  -> parsed to DATE
    - phone in several formats                  -> normalized to ####-####
    - income with two extra zeros (x100)        -> divided by 100 and flagged
    - missing occupation                        -> 'unknown' and flagged
    - missing income                            -> kept NULL and flagged (no silent imputation)
*/
with source as (
    select distinct * from {{ bronze('clients') }}
),

-- Guard: if two different rows share a client_id, keep one deterministically.
deduped as (
    select *
    from source
    qualify row_number() over (partition by client_id order by customer_since, email) = 1
),

provinces as (
    select distinct province from {{ ref('cr_cantons') }}
),

typed as (
    select
        d.client_id,
        d.national_id,
        trim(d.first_name)                          as first_name,
        trim(d.last_name_1)                         as last_name_1,
        trim(d.last_name_2)                         as last_name_2,
        d.gender,
        {{ parse_mixed_date('d.birth_date') }}      as birth_date,
        d.marital_status,
        coalesce(d.occupation, 'unknown')           as occupation,
        d.occupation is null                        as is_occupation_missing,
        d.employment_sector,
        cast(d.employment_start_date as date)       as employment_start_date,
        d.monthly_income                            as monthly_income_raw,
        d.income_currency,
        p.province                                  as province,
        trim(d.canton)                              as canton,
        d.home_branch_id,
        lower(trim(d.email))                        as email,
        regexp_replace(d.phone, '[^0-9]', '', 'g')  as phone_digits,
        cast(d.customer_since as date)              as customer_since
    from deduped as d
    left join provinces as p
        on {{ text_key('d.province') }} = {{ text_key('p.province') }}
),

-- Typical income per occupation and currency, to spot the "x100" typos.
income_reference as (
    select
        occupation,
        income_currency,
        median(monthly_income_raw) as median_income
    from typed
    where monthly_income_raw is not null
    group by all
)

select
    t.client_id,
    t.national_id,
    t.first_name,
    t.last_name_1,
    t.last_name_2,
    t.gender,
    t.birth_date,
    t.marital_status,
    t.occupation,
    t.is_occupation_missing,
    t.employment_sector,
    t.employment_start_date,
    case
        when t.monthly_income_raw > 20 * r.median_income then t.monthly_income_raw / 100
        else t.monthly_income_raw
    end                                                       as monthly_income,
    t.income_currency,
    t.monthly_income_raw is null                              as is_income_missing,
    coalesce(t.monthly_income_raw > 20 * r.median_income, false) as is_income_corrected,
    t.province,
    t.canton,
    t.home_branch_id,
    t.email,
    -- Local numbers have 8 digits; drop the +506 country code when present.
    case
        when length(t.phone_digits) = 11 and t.phone_digits like '506%' then
            substr(t.phone_digits, 4, 4) || '-' || substr(t.phone_digits, 8, 4)
        when length(t.phone_digits) = 8 then
            substr(t.phone_digits, 1, 4) || '-' || substr(t.phone_digits, 5, 4)
    end                                                       as phone,
    t.customer_since
from typed as t
left join income_reference as r
    on t.occupation = r.occupation
   and t.income_currency = r.income_currency
