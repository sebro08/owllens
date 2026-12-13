-- Monthly USD -> CRC exchange rate, typed.
select
    cast(rate_month as date)     as rate_month,
    cast(usd_crc_rate as double) as usd_crc_rate
from {{ bronze('fx_rates') }}
