"""Tests for the synthetic data generator.

They use a small configuration so the whole suite runs in a few seconds.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from generator.config import GeneratorConfig
from generator.pipeline import run

SMALL = GeneratorConfig(n_clients=1500, transaction_months=2)


def _hash_dir(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*.parquet"))
    }


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory) -> Path:
    d = tmp_path_factory.mktemp("data")
    run(SMALL, d, log=lambda *_: None)
    return d


@pytest.fixture(scope="session")
def db(data_dir):
    b = data_dir / "bronze"
    con = duckdb.connect()
    for name in ["clients", "loans", "products", "branches", "client_updates", "fx_rates"]:
        con.sql(f"create view {name} as select * from '{(b / name / (name + '.parquet')).as_posix()}'")
    for name in ["monthly_payments", "transactions"]:
        glob = f"{(b / name).as_posix()}/*/*/*.parquet"
        con.sql(f"create view {name} as select * from read_parquet('{glob}', hive_partitioning = true)")
    return con


def scalar(db, sql):
    return db.execute(sql).fetchone()[0]


def test_expected_files_exist(data_dir):
    b = data_dir / "bronze"
    for name in ["clients", "client_updates", "loans", "products", "branches", "expense_categories", "fx_rates"]:
        assert (b / name / f"{name}.parquet").exists()
    assert (b / "_manifest.json").exists()
    assert len(list((b / "transactions").glob("year=*/month=*/*.parquet"))) == 2
    assert len(list((b / "monthly_payments").glob("year=*/month=*/*.parquet"))) == 36


def test_default_rate_in_target_range(data_dir):
    truth = pd.read_parquet(data_dir / "ground_truth" / "loan_risk.parquet")
    eligible = truth[truth["eligible_at_observation"]]
    rate = eligible["default_12m_after_observation"].mean()
    assert 0.05 <= rate <= 0.10, rate


def test_primary_keys_unique_after_removing_exact_duplicates(db):
    assert scalar(db, "select count(*) - count(distinct loan_id) from loans") == 0
    for table, key in [("clients", "client_id"), ("transactions", "transaction_id")]:
        dedup = f"(select distinct * from {table})"
        assert scalar(db, f"select count(*) - count(distinct {key}) from {dedup}") == 0
    assert (
        scalar(
            db,
            "select count(*) - count(distinct (loan_id, snapshot_month)) "
            "from (select distinct * from monthly_payments)",
        )
        == 0
    )


def test_injected_duplicates_exist(db):
    assert scalar(db, "select count(*) - count(distinct client_id) from clients") > 0
    assert scalar(db, "select count(*) - count(distinct transaction_id) from transactions") > 0


def test_referential_integrity(db):
    assert scalar(db, "select count(*) from loans where client_id not in (select client_id from clients)") == 0
    assert scalar(db, "select count(*) from loans where branch_id not in (select branch_id from branches)") == 0
    assert scalar(db, "select count(*) from loans where product_id not in (select product_id from products)") == 0
    assert scalar(db, "select count(*) from monthly_payments where loan_id not in (select loan_id from loans)") == 0
    assert scalar(db, "select count(*) from transactions where client_id not in (select client_id from clients)") == 0


def test_payment_states_are_consistent(db):
    # Delinquent loans only move in 30-day steps; small delays are 1-29 days.
    bad = scalar(db, "select count(*) from monthly_payments where days_past_due >= 30 and days_past_due % 30 <> 0")
    assert bad == 0
    paid_off_with_balance = (
        "select count(*) from monthly_payments where loan_status = 'paid_off' and outstanding_balance <> 0"
    )
    assert scalar(db, paid_off_with_balance) == 0
    assert scalar(db, "select count(*) from monthly_payments where loan_status = 'charged_off'") > 0


def test_money_has_colones_and_dollars(db):
    assert scalar(db, "select count(*) from loans where currency = 'USD'") > 0
    assert scalar(db, "select count(*) from transactions where currency = 'USD'") > 0
    assert scalar(db, "select avg((currency = 'CRC')::int) from transactions") > 0.9


def test_noise_is_present(db):
    assert scalar(db, "select count(*) from clients where monthly_income is null") > 0
    assert scalar(db, "select count(*) from clients where birth_date like '%/%'") > 0
    assert scalar(db, "select count(*) from clients where province <> trim(province) or province = upper(province)") > 0
    assert scalar(db, "select count(*) from transactions where amount < 0") > 0


def test_every_category_is_generated(db):
    assert scalar(db, "select count(distinct category) from transactions") == 10


def test_same_seed_gives_identical_files(tmp_path, data_dir):
    run(SMALL, tmp_path, log=lambda *_: None)
    assert _hash_dir(tmp_path / "bronze") == _hash_dir(data_dir / "bronze")


def test_different_seed_gives_different_data(tmp_path, data_dir):
    run(replace(SMALL, seed=7), tmp_path, log=lambda *_: None)
    a = pd.read_parquet(tmp_path / "bronze" / "loans" / "loans.parquet")
    b = pd.read_parquet(data_dir / "bronze" / "loans" / "loans.parquet")
    assert not a.equals(b)
