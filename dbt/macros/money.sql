{# Convert an amount to colones. USD amounts use the given exchange rate. #}
{% macro to_crc(amount, currency, rate) -%}
    round(case when {{ currency }} = 'USD' then {{ amount }} * {{ rate }} else {{ amount }} end, 2)
{%- endmacro %}

{#
  Month to look up in silver_fx_rates for a given date. Dates outside the rate
  window are clamped to the first or last available month.
#}
{% macro fx_month(date_expr) -%}
    least(
        greatest(
            date_trunc('month', {{ date_expr }})::date,
            (select min(rate_month) from {{ ref('silver_fx_rates') }})
        ),
        (select max(rate_month) from {{ ref('silver_fx_rates') }})
    )
{%- endmacro %}
