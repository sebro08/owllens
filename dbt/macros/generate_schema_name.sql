{#
  By default dbt names custom schemas "<target_schema>_<custom>" (main_silver).
  We want the plain layer names: silver, gold, ref.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
