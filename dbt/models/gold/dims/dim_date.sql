-- Calendar dimension. One row per day from 2020-01-01 to 2026-12-31.
-- date_key (YYYYMMDD integer) is the key used by every fact table.
with days as (
    select cast(d as date) as full_date
    from generate_series(date '2020-01-01', date '2026-12-31', interval 1 day) as t(d)
)

select
    cast(strftime(d.full_date, '%Y%m%d') as integer)  as date_key,
    d.full_date,
    year(d.full_date)                                 as year,
    quarter(d.full_date)                              as quarter,
    month(d.full_date)                                as month,
    strftime(d.full_date, '%Y-%m')                    as year_month,
    date_trunc('month', d.full_date)::date            as month_start,
    day(d.full_date)                                  as day_of_month,
    isodow(d.full_date)                               as day_of_week,      -- 1 = Monday
    dayname(d.full_date)                              as day_name,
    isodow(d.full_date) in (6, 7)                     as is_weekend,
    h.holiday_date is not null                        as is_holiday,
    h.holiday_name
from days as d
left join {{ ref('cr_holidays') }} as h
    on h.holiday_date = d.full_date
