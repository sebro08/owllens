"""DuckDB views over the gold layer (Parquet), so the ML code speaks SQL."""

from __future__ import annotations

from pathlib import Path

import duckdb

GOLD_TABLES = [
    "dim_client",
    "dim_product",
    "dim_expense_category",
    "fact_loans",
    "fact_monthly_payments",
]


def connect(gold_dir: Path) -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with one view per gold table. Nothing is copied."""
    if not (gold_dir / "fact_loans.parquet").exists():
        raise FileNotFoundError(f"No gold layer in {gold_dir}. Run first: .\\owl pipeline (or make generate dbt)")
    con = duckdb.connect()
    con.execute("set enable_progress_bar = false")
    for name in GOLD_TABLES:
        path = (gold_dir / f"{name}.parquet").as_posix()
        con.execute(f"create view {name} as select * from read_parquet('{path}')")
    tx = (gold_dir / "fact_transactions").as_posix()
    con.execute(
        f"create view fact_transactions as select * from read_parquet('{tx}/*/*/*.parquet', hive_partitioning = true)"
    )
    return con
