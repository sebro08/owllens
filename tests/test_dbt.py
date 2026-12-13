"""End-to-end test of the dbt project on a small synthetic dataset.

Generates bronze data in a temporary folder, runs "dbt build" (seeds, silver,
gold and all data tests) against it, and checks the gold Parquet output.
Takes about half a minute.
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pytest

from generator.config import GeneratorConfig
from generator.pipeline import run

dbt_main = pytest.importorskip("dbt.cli.main")

DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"
SMALL = GeneratorConfig(n_clients=1500, transaction_months=2)


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    data = tmp_path_factory.mktemp("dbt_data")
    run(SMALL, data, log=lambda *_: None)
    (data / "warehouse").mkdir()
    (data / "gold").mkdir()

    mp = pytest.MonkeyPatch()
    mp.setenv("OWL_DATA_DIR", data.as_posix())
    # A small sample has a noisier default rate: widen the business check.
    small_vars = json.dumps({"default_rate_min": 0.03, "default_rate_max": 0.12})
    args = [
        "build",
        "--project-dir", str(DBT_DIR),
        "--profiles-dir", str(DBT_DIR),
        "--target-path", str(data / "dbt_target"),
        "--log-path", str(data / "dbt_logs"),
        "--vars", small_vars,
        "--quiet",
    ]  # fmt: skip
    result = dbt_main.dbtRunner().invoke(args)
    mp.undo()
    assert result.success, f"dbt build failed: {result.exception or result.result}"
    return data


def gold(data: Path, name: str) -> str:
    path = data / "gold" / f"{name}.parquet"
    return f"read_parquet('{path.as_posix()}')"


def test_gold_files_written(built):
    for name in ["dim_client", "dim_date", "dim_product", "fact_loans", "fact_monthly_payments", "cube_delinquency"]:
        assert (built / "gold" / f"{name}.parquet").exists()
    assert len(list((built / "gold" / "fact_transactions").glob("year=*/month=*/*.parquet"))) == 2


def test_one_current_version_per_client(built):
    n_clients, n_current = duckdb.sql(
        f"select count(distinct client_id), count(*) filter (where is_current) from {gold(built, 'dim_client')}"
    ).fetchall()[0]
    assert n_clients == SMALL.n_clients
    assert n_current == SMALL.n_clients


def test_silver_removed_duplicates(built):
    bronze = (built / "bronze" / "transactions").as_posix() + "/*/*/*.parquet"
    n_bronze, n_distinct = duckdb.sql(
        f"select count(*), count(distinct transaction_id) from read_parquet('{bronze}')"
    ).fetchall()[0]
    n_gold = duckdb.sql(
        f"select count(*) from read_parquet('{(built / 'gold' / 'fact_transactions').as_posix()}/*/*/*.parquet')"
    ).fetchall()[0][0]
    assert n_bronze > n_distinct  # the generator injected duplicates
    assert n_gold == n_distinct


def test_cube_has_monthly_totals(built):
    sql = f"select count(*) from {gold(built, 'cube_delinquency')} where grouping_level = 3"
    months = duckdb.sql(sql).fetchall()[0][0]
    assert months == SMALL.payment_history_months
