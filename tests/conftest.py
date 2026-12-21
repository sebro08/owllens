"""Shared fixtures: one small synthetic dataset, built once per test session.

    gold     generator (2,000 clients, 20 months of movements) + dbt models -> data/gold
    trained  ML features + risk model trained on it (MLflow in a temp folder)
    scored   batch scoring of that portfolio -> data/scores

Building them takes about a minute; every ML, scoring and dashboard test reuses them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from generator.config import GeneratorConfig
from generator.pipeline import run as generate

DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"
# 20 months of movements: just enough for a 6-month lookback before the first
# observation month and 12 months of payments after the last one.
SMALL = GeneratorConfig(n_clients=2000, transaction_months=20)


@pytest.fixture(scope="session")
def gold(tmp_path_factory) -> Path:
    dbt_main = pytest.importorskip("dbt.cli.main")
    data = tmp_path_factory.mktemp("ml_data")
    generate(SMALL, data, log=lambda *_: None)
    (data / "warehouse").mkdir()
    (data / "gold").mkdir()
    mp = pytest.MonkeyPatch()
    mp.setenv("OWL_DATA_DIR", data.as_posix())
    args = [
        "build",
        "--project-dir", str(DBT_DIR),
        "--profiles-dir", str(DBT_DIR),
        "--target-path", str(data / "dbt_target"),
        "--log-path", str(data / "dbt_logs"),
        "--exclude", "test_type:data",  # data tests already run in test_dbt.py
        "--quiet",
    ]  # fmt: skip
    result = dbt_main.dbtRunner().invoke(args)
    mp.undo()
    assert result.success, f"dbt build failed: {result.exception or result.result}"
    return data


@pytest.fixture(scope="session")
def trained(gold, tmp_path_factory):
    from ml import features, risk_model
    from ml.config import MLConfig

    tracking = tmp_path_factory.mktemp("mlflow")
    mp = pytest.MonkeyPatch()
    mp.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tracking / 'mlflow.db').as_posix()}")
    mp.setenv("OWL_MLFLOW_ARTIFACTS", str(tracking / "artifacts"))
    cfg = MLConfig(data_dir=gold)
    features.run(cfg, log=lambda *_: None)
    summary = risk_model.run(cfg, log=lambda *_: None)
    mp.undo()
    return cfg, summary


@pytest.fixture(scope="session")
def scored(trained):
    from ml import scoring

    cfg, _ = trained
    meta = scoring.run(cfg, log=lambda *_: None)
    return cfg, meta
