{# Upper case, no accents, single spaces: a stable key to match hand-typed text. #}
{% macro text_key(col) -%}
    upper(trim(regexp_replace(strip_accents({{ col }}), '\s+', ' ', 'g')))
{%- endmacro %}

{# Parse a date that may come as ISO (YYYY-MM-DD) or as DD/MM/YYYY. #}
{% macro parse_mixed_date(col) -%}
    coalesce(
        try_strptime({{ col }}, '%Y-%m-%d'),
        try_strptime({{ col }}, '%d/%m/%Y')
    )::date
{%- endmacro %}
