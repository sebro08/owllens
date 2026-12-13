/*
  OLAP examples on the gold star schema (for study and interviews).
  Compile with:  dbt compile --select olap_examples
  and run the SQL in target/compiled/... with DuckDB, or copy the queries.

  1) Roll-up with ROLLUP: region -> province -> canton -> total.
     Active balance at the last month, aggregated along the geography hierarchy.
*/
select
    coalesce(c.region,   'Total') as region,
    coalesce(c.province, 'Total') as province,
    coalesce(c.canton,   'Total') as canton,
    count(*)                                  as active_loans,
    round(sum(f.outstanding_balance_crc), 0)  as active_balance_crc
from {{ ref('fact_monthly_payments') }} as f
inner join {{ ref('dim_client') }} as c using (client_sk)
where f.snapshot_month = (select max(snapshot_month) from {{ ref('fact_monthly_payments') }})
  and f.is_active
group by rollup (c.region, c.province, c.canton)
order by region, province, canton;

/*
  2) Drill-down: start at the total 30+ rate of the last month, then open it by
     product type, then by income segment inside one product. Same cube, more detail.
*/
select product_type, income_segment, delinquency_rate_30, active_loans
from {{ ref('cube_delinquency') }}
where snapshot_month = (select max(snapshot_month) from {{ ref('cube_delinquency') }})
  and region = 'Total'
  and (product_type = 'Total' or income_segment = 'Total' or product_type = 'personal')
order by grouping_level desc, product_type, income_segment;

/*
  3) GROUPING SETS: spending by category, by quarter and by the two together,
     in one query. Only the sets you ask for are computed (cheaper than CUBE).
*/
select
    d.year,
    d.quarter,
    coalesce(e.category_name_es, 'Total') as category,
    round(sum(t.amount_crc), 0)            as spent_crc
from {{ ref('fact_transactions') }} as t
inner join {{ ref('dim_date') }} as d using (date_key)
inner join {{ ref('dim_expense_category') }} as e using (category_code)
where t.transaction_type = 'debit'
  and not t.is_amount_outlier
group by grouping sets ((d.year, d.quarter, e.category_name_es), (d.year, d.quarter), (e.category_name_es))
order by d.year, d.quarter, category;
