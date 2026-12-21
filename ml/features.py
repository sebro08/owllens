"""Feature table for the credit risk model, built from the gold layer.

One row per (client, observation month). The observation month is the moment
we pretend to score the client: every feature uses only data from BEFORE it,
and the target looks only AFTER it. Mixing the two is "data leakage" and is
the most common way to build a model that looks great and fails in real life.

    ... payment history (12m) ... | bank movements (6m) |  obs  | target window (12m) ...
    --------------------------------------------------------^------------------------->
                     features: strictly before obs           target: obs .. obs + 11

The client attributes come from the SCD type 2 dimension, using the version
valid on the observation date (not today's version: that would leak future
income changes into the past).
"""

from __future__ import annotations

from datetime import date

import duckdb
import pandas as pd

from .config import MLConfig
from .data import connect

# Columns the models may use. Gender and region are kept in the table only to
# audit fairness; they are deliberately NOT model inputs.
NUMERIC_FEATURES = [
    # client (SCD2 version valid at the observation date)
    "age",
    "monthly_income_crc",
    "is_income_missing",
    "employment_tenure_years",
    "customer_tenure_months",
    # loans open at the observation date
    "n_active_loans",
    "total_installment_crc",
    "total_balance_crc",
    "debt_to_income",
    "avg_interest_rate",
    "min_months_on_book",
    "has_credit_card",
    "has_mortgage",
    "has_usd_loan",
    # payment history (last 12 months)
    "current_dpd",
    "max_dpd_12m",
    "late_months_12m",
    "delinquent_months_12m",
    "paid_to_due_6m",
    # bank movements (last 6 months)
    "avg_income_6m",
    "income_cv_6m",
    "income_trend_3m",
    "months_without_income_6m",
    "spend_to_income_6m",
    "fixed_costs_to_income_6m",
    "gambling_share_6m",
    "other_debt_share_6m",
    "avg_tx_per_month_6m",
]
CATEGORICAL_FEATURES = ["occupation", "employment_sector", "marital_status"]
FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES
TARGET = "default_12m"

# Plain-language names, used for the reasons shown to a credit officer.
FEATURE_LABELS_ES = {
    "age": "Edad",
    "monthly_income_crc": "Ingreso mensual declarado",
    "is_income_missing": "Ingreso no declarado",
    "employment_tenure_years": "Antigüedad laboral",
    "customer_tenure_months": "Antigüedad como cliente",
    "n_active_loans": "Cantidad de préstamos activos",
    "total_installment_crc": "Cuota mensual total",
    "total_balance_crc": "Saldo total adeudado",
    "debt_to_income": "Cuota sobre ingreso (DTI)",
    "avg_interest_rate": "Tasa de interés promedio",
    "min_months_on_book": "Meses desde el préstamo más reciente",
    "has_credit_card": "Tiene tarjeta de crédito",
    "has_mortgage": "Tiene hipoteca",
    "has_usd_loan": "Tiene préstamo en dólares",
    "current_dpd": "Días de atraso actuales",
    "max_dpd_12m": "Peor atraso en 12 meses",
    "late_months_12m": "Meses con atraso en 12 meses",
    "delinquent_months_12m": "Meses en mora (30+) en 12 meses",
    "paid_to_due_6m": "Pagado sobre cuota exigible (6 meses)",
    "avg_income_6m": "Ingreso promedio depositado (6 meses)",
    "income_cv_6m": "Inestabilidad del ingreso (6 meses)",
    "income_trend_3m": "Tendencia del ingreso (últimos 3 meses)",
    "months_without_income_6m": "Meses sin ingreso (6 meses)",
    "spend_to_income_6m": "Gasto sobre ingreso (6 meses)",
    "fixed_costs_to_income_6m": "Gastos fijos sobre ingreso (6 meses)",
    "gambling_share_6m": "Gasto en juegos de azar (6 meses)",
    "other_debt_share_6m": "Pagos a otras deudas (6 meses)",
    "avg_tx_per_month_6m": "Movimientos por mes (6 meses)",
    "occupation": "Ocupación",
    "employment_sector": "Sector laboral",
    "marital_status": "Estado civil",
}
AUDIT_COLUMNS = ["region", "age_band", "gender", "income_segment"]


def observation_months(con: duckdb.DuckDBPyConnection, cfg: MLConfig) -> list[date]:
    """Every month that has a full feature lookback AND a full target window."""
    tx_first, pay_last = con.execute(
        """
        select
            (select date_trunc('month', min(transaction_ts)) from fact_transactions),
            (select max(snapshot_month) from fact_monthly_payments)
        """
    ).fetchone()
    first = pd.Timestamp(tx_first) + pd.DateOffset(months=cfg.tx_lookback_months)
    last = pd.Timestamp(pay_last) - pd.DateOffset(months=cfg.horizon_months - 1)
    if first > last:
        raise ValueError(
            f"Not enough history: need {cfg.tx_lookback_months} months of movements before the first observation "
            f"and {cfg.horizon_months} months of payments after the last one. Generate more --tx-months."
        )
    return [m.date() for m in pd.date_range(first, last, freq="MS")]


FEATURE_SQL = """
with obs as (
    select unnest($obs_months::date[]) as obs_month
),

-- Loans still open at the end of the month before the observation date.
open_loans as (
    select o.obs_month, p.client_id, p.loan_id, p.days_past_due,
           p.outstanding_balance_crc, p.installment_due_crc, p.months_on_book,
           l.annual_interest_rate, l.currency, d.product_type
    from obs o
    join fact_monthly_payments p
      on p.snapshot_month = o.obs_month - interval 1 month
     and p.loan_status = 'active'
    join fact_loans l using (loan_id)
    join dim_product d on d.product_id = l.product_id
),

-- Eligible population: at least one open loan and not already in default.
population as (
    select obs_month, client_id,
           count(*)                                         as n_active_loans,
           max(days_past_due)                               as current_dpd,
           sum(installment_due_crc)                         as total_installment_crc,
           sum(outstanding_balance_crc)                     as total_balance_crc,
           avg(annual_interest_rate)                        as avg_interest_rate,
           min(months_on_book)                              as min_months_on_book,
           max(case when product_type = 'credit_card' then 1 else 0 end) as has_credit_card,
           max(case when product_type = 'mortgage' then 1 else 0 end)    as has_mortgage,
           max(case when currency = 'USD' then 1 else 0 end)             as has_usd_loan
    from open_loans
    group by 1, 2
    having max(days_past_due) < $default_dpd
),

-- TARGET: any of those loans reaches 90+ DPD in [obs, obs + horizon).
target as (
    select ol.obs_month, ol.client_id, max(case when p.is_90_plus then 1 else 0 end) as default_12m
    from open_loans ol
    join fact_monthly_payments p
      on p.loan_id = ol.loan_id
     and p.snapshot_month >= ol.obs_month
     and p.snapshot_month < ol.obs_month + to_months($horizon)
    group by 1, 2
),

-- Client attributes: the SCD2 version valid on the observation date.
client as (
    select o.obs_month, c.client_id,
           date_diff('year', c.birth_date, o.obs_month)                   as age,
           c.monthly_income_crc,
           case when c.is_income_missing then 1 else 0 end                as is_income_missing,
           -- Static dates can be later than an old observation date (they describe the
           -- client today). Clip at zero instead of letting negative tenures in.
           greatest(date_diff('month', c.employment_start_date, o.obs_month), 0) / 12.0 as employment_tenure_years,
           greatest(date_diff('month', c.customer_since, o.obs_month), 0)  as customer_tenure_months,
           c.occupation, c.employment_sector, c.marital_status,
           c.region, c.gender, c.income_segment,
           case
               when date_diff('year', c.birth_date, o.obs_month) < 25 then '18-24'
               when date_diff('year', c.birth_date, o.obs_month) < 35 then '25-34'
               when date_diff('year', c.birth_date, o.obs_month) < 45 then '35-44'
               when date_diff('year', c.birth_date, o.obs_month) < 60 then '45-59'
               else '60+'
           end                                                           as age_band
    from obs o
    join dim_client c
      on o.obs_month >= c.valid_from
     and o.obs_month <  c.valid_to
),

-- Payment behaviour in the 12 months before the observation date (all loans).
pay_hist as (
    select o.obs_month, p.client_id,
           max(p.days_past_due)                                          as max_dpd_12m,
           count(distinct case when p.days_past_due > 0 then p.snapshot_month end)   as late_months_12m,
           count(distinct case when p.days_past_due >= 30 then p.snapshot_month end) as delinquent_months_12m,
           sum(case when p.snapshot_month >= o.obs_month - interval 6 month then p.amount_paid_crc end)
             / nullif(sum(case when p.snapshot_month >= o.obs_month - interval 6 month
                               then p.installment_due_crc end), 0)      as paid_to_due_6m
    from obs o
    join fact_monthly_payments p
      on p.snapshot_month >= o.obs_month - to_months($pay_lookback)
     and p.snapshot_month <  o.obs_month
    group by 1, 2
),

-- Bank movements in the 6 months before the observation date, first per month...
tx_month as (
    select o.obs_month, t.client_id, date_trunc('month', t.transaction_ts) as tx_month,
           sum(case when t.category_code = 'income' then t.amount_crc else 0 end)                   as income,
           sum(case when t.transaction_type = 'debit' then t.amount_crc else 0 end)                 as spend,
           sum(case when t.category_code in ('housing', 'utilities', 'debt_payments')
                    then t.amount_crc else 0 end)                                                   as fixed_costs,
           sum(case when t.category_code = 'gambling' then t.amount_crc else 0 end)                 as gambling,
           sum(case when t.category_code = 'debt_payments' then t.amount_crc else 0 end)            as other_debt,
           count(*)                                                                                 as n_tx
    from obs o
    join fact_transactions t
      on t.transaction_ts >= o.obs_month - to_months($tx_lookback)
     and t.transaction_ts <  o.obs_month
    group by 1, 2, 3
),

-- ...then over a month spine, so a month with no movements counts as zero income.
spine as (
    select p.obs_month, p.client_id, m.k,
           p.obs_month - to_months(m.k) as tx_month
    from population p
    cross join range(1, $tx_lookback + 1) as m(k)
),

tx_full as (
    select s.obs_month, s.client_id, s.k,
           coalesce(t.income, 0) as income, coalesce(t.spend, 0) as spend,
           coalesce(t.fixed_costs, 0) as fixed_costs, coalesce(t.gambling, 0) as gambling,
           coalesce(t.other_debt, 0) as other_debt, coalesce(t.n_tx, 0) as n_tx
    from spine s
    left join tx_month t
      on t.obs_month = s.obs_month and t.client_id = s.client_id and t.tx_month = s.tx_month
),

behaviour as (
    select obs_month, client_id,
           avg(income)                                                   as avg_income_6m,
           stddev_pop(income) / nullif(avg(income), 0)                   as income_cv_6m,
           avg(case when k <= 3 then income end) / nullif(avg(case when k > 3 then income end), 0) as income_trend_3m,
           count(*) filter (where income = 0)                            as months_without_income_6m,
           sum(spend) / nullif(sum(income), 0)                           as spend_to_income_6m,
           sum(fixed_costs) / nullif(sum(income), 0)                     as fixed_costs_to_income_6m,
           sum(gambling) / nullif(sum(spend), 0)                         as gambling_share_6m,
           sum(other_debt) / nullif(sum(spend), 0)                       as other_debt_share_6m,
           avg(n_tx)                                                     as avg_tx_per_month_6m
    from tx_full
    group by 1, 2
)

select
    p.client_id,
    p.obs_month,
    t.default_12m,
    c.age, c.monthly_income_crc, c.is_income_missing, c.employment_tenure_years, c.customer_tenure_months,
    p.n_active_loans, p.current_dpd, p.total_installment_crc, p.total_balance_crc,
    p.total_installment_crc / nullif(c.monthly_income_crc, 0) as debt_to_income,
    p.avg_interest_rate, p.min_months_on_book, p.has_credit_card, p.has_mortgage, p.has_usd_loan,
    coalesce(h.max_dpd_12m, 0) as max_dpd_12m,
    coalesce(h.late_months_12m, 0) as late_months_12m,
    coalesce(h.delinquent_months_12m, 0) as delinquent_months_12m,
    h.paid_to_due_6m,
    b.avg_income_6m, b.income_cv_6m, b.income_trend_3m, b.months_without_income_6m,
    b.spend_to_income_6m, b.fixed_costs_to_income_6m, b.gambling_share_6m, b.other_debt_share_6m,
    b.avg_tx_per_month_6m,
    c.occupation, c.employment_sector, c.marital_status,
    c.region, c.age_band, c.gender, c.income_segment
from population p
left join target t using (obs_month, client_id)  -- empty when scoring today (no future yet)
join client c using (obs_month, client_id)
left join pay_hist h using (obs_month, client_id)
left join behaviour b using (obs_month, client_id)
order by p.obs_month, p.client_id
"""


def build_features(
    con: duckdb.DuckDBPyConnection,
    cfg: MLConfig,
    obs_months: list[date] | None = None,
    with_target: bool = True,
) -> pd.DataFrame:
    """Feature table for the given observation months.

    with_target=True (training): keep only rows whose 12-month future is known.
    with_target=False (batch scoring): the observation month is "today", the
    future does not exist yet, so the target column is left empty.
    """
    if obs_months is None:
        obs_months = observation_months(con, cfg)
    params = {
        "obs_months": obs_months,
        "default_dpd": cfg.default_dpd,
        "horizon": cfg.horizon_months,
        "pay_lookback": cfg.payment_lookback_months,
        "tx_lookback": cfg.tx_lookback_months,
    }
    df = con.execute(FEATURE_SQL, params).df()
    df["obs_month"] = pd.to_datetime(df["obs_month"])
    for col in CATEGORICAL_FEATURES + AUDIT_COLUMNS:
        df[col] = df[col].fillna("unknown").astype(str)
    if with_target:
        df = df[df[TARGET].notna()].reset_index(drop=True)
        df[TARGET] = df[TARGET].astype(int)
    else:
        df[TARGET] = df[TARGET].astype("Int64")
    return df


def run(cfg: MLConfig, log=print) -> pd.DataFrame:
    con = connect(cfg.gold_dir)
    months = observation_months(con, cfg)
    log(f"Observation months: {months[0]:%Y-%m} -> {months[-1]:%Y-%m} ({len(months)})")
    df = build_features(con, cfg, months)
    cfg.ml_dir.mkdir(parents=True, exist_ok=True)
    df.to_parquet(cfg.features_path, index=False)
    by_month = df.groupby("obs_month")[TARGET].agg(["size", "mean"])
    for m, row in by_month.iterrows():
        log(f"  {m:%Y-%m}: {int(row['size']):,} clients, default rate {row['mean']:.2%}")
    log(f"Features: {len(df):,} rows x {len(FEATURES)} model inputs -> {cfg.features_path}")
    return df
