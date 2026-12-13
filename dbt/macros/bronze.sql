{#
  Read a bronze table straight from its Parquet files.
  Partitioned tables (year=/month=) are read with hive_partitioning, so a
  filter on year/month only opens the matching folders.
#}
{% macro bronze(table, partitioned=false) -%}
    {%- set root = var('data_dir') ~ '/bronze/' ~ table -%}
    {%- if partitioned -%}
        read_parquet('{{ root }}/*/*/*.parquet', hive_partitioning = true)
    {%- else -%}
        read_parquet('{{ root }}/*.parquet')
    {%- endif -%}
{%- endmacro %}
