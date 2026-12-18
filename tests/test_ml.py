"""Tests for the ML stage.

Unit tests check the maths (KS, WoE, scorecard points, cost threshold).
The end-to-end test builds a small dataset with dbt, then checks the two
things that matter most in credit modelling: no data leakage, and a
train / validation / test split without shared clients.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import pytest

from generator.config import GeneratorConfig
from generator.pipeline import run as generate
from ml.config import MLConfig
from ml.features import FEATURES, TARGET, build_features, observation_months
from ml.metrics import best_threshold, ks_statistic
from ml.risk_model import temporal_split
from ml.scorecard import ScorecardModel, WoEBinner, pd_to_score
from ml.tx_classifier import merchant_key, normalize

# ------------------------------------------------------------------ unit tests


def test_ks_perfect_and_random():
    y = np.array([0, 0, 0, 1, 1, 1])
    assert ks_statistic(y, [0.1, 0.2, 0.3, 0.7, 0.8, 0.9]) == pytest.approx(1.0)
    assert ks_statistic(y, [0.5] * 6) == pytest.approx(0.0)


def test_cost_threshold_close_to_theory():
    # With calibrated PDs the optimal cut-off is cost_fp / (cost_fp + cost_fn).
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 0.6, 200_000)
    y = (rng.random(len(p)) < p).astype(int)
    thr, _ = best_threshold(y, p, cost_fn=5, cost_fp=1)
    assert thr == pytest.approx(1 / 6, abs=0.02)


def _toy(n: int = 4000, seed: int = 0) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(seed)
    risk = rng.normal(size=n)
    X = pd.DataFrame(
        {
            "risky": risk + rng.normal(0, 0.5, n),
            "noise": rng.normal(size=n),
            "job": rng.choice(["a", "b", "c"], n),
        }
    )
    y = pd.Series((rng.random(n) < 1 / (1 + np.exp(-(risk * 1.5 - 2.5)))).astype(int))
    return X, y


def test_woe_sign_and_iv():
    X, y = _toy()
    b = WoEBinner().fit(X, y, categorical=["job"])
    t = b.bins_["risky"].table
    # More risk -> higher bad rate -> lower WoE, and bins are monotonic.
    assert t["bad_rate"].is_monotonic_increasing
    assert t["woe"].is_monotonic_decreasing
    iv = b.iv_table().set_index("variable")["iv"]
    assert iv["risky"] > 0.3 and iv["noise"] < 0.05


def test_scorecard_points_add_up_to_score():
    X, y = _toy()
    sc = ScorecardModel(categorical=["job"]).fit(X, y)
    assert "risky" in sc.selected_ and "job" not in sc.selected_  # job is pure noise (IV ~ 0)
    pd_ = sc.predict_proba(X)[:, 1]
    # Points per variable add up exactly to the score implied by the PD.
    np.testing.assert_allclose(sc.credit_score(X), pd_to_score(pd_), atol=1e-6)
    # Higher PD = lower score.
    assert pd.Series(pd_).corr(pd.Series(sc.credit_score(X)), method="spearman") < -0.999


def test_text_normalization():
    assert normalize("  Súper  el Trébol ") == "SUPER EL TREBOL"
    assert merchant_key("sinpe movil a M ROJAS") == "SINPE MOVIL"


# ---------------------------------------------------------------- end to end

dbt_main = pytest.importorskip("dbt.cli.main")
DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"
# 20 months of movements: just enough for a 6-month lookback before the first
# observation month and 12 months of payments after the last one.
SMALL = GeneratorConfig(n_clients=2000, transaction_months=20)


@pytest.fixture(scope="module")
def gold(tmp_path_factory) -> Path:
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


@pytest.fixture(scope="module")
def feats(gold) -> pd.DataFrame:
    from ml.data import connect

    cfg = MLConfig(data_dir=gold)
    return build_features(connect(cfg.gold_dir), cfg)


def test_feature_table_shape(feats):
    assert len(feats) > 1000
    assert not feats.duplicated(["client_id", "obs_month"]).any()
    assert set(FEATURES) <= set(feats.columns)
    assert feats["obs_month"].nunique() == 3  # 2025-10, 2025-11, 2025-12
    assert 0.03 < feats[TARGET].mean() < 0.15
    # Nobody in the population is already 90+ days late.
    assert feats["current_dpd"].max() < 90


def test_no_data_leakage(gold, feats):
    """Recompute the features with every fact AFTER the observation month deleted.

    If any feature changes, it was looking into the future.
    """
    from ml.data import connect

    cfg = MLConfig(data_dir=gold)
    obs = feats["obs_month"].max()
    con = connect(cfg.gold_dir)
    pay = con.execute("select * from fact_monthly_payments").df()
    tx = con.execute("select * from fact_transactions where transaction_ts < $o", {"o": obs}).df()
    past = pay[pd.to_datetime(pay["snapshot_month"]) < obs]
    assert len(past) < len(pay)
    # The target needs one future month per loan; add a fake one (its value does not matter,
    # we only compare features).
    last = past[pd.to_datetime(past["snapshot_month"]) == obs - pd.DateOffset(months=1)]
    fake = last.assign(snapshot_month=obs.date(), is_90_plus=False)
    pay_cut = pd.concat([past, fake], ignore_index=True)

    # Same SQL, but the fact tables now contain only the past.
    cut = duckdb.connect()
    cut.execute("set enable_progress_bar = false")
    for name in ["dim_client", "dim_product", "dim_expense_category", "fact_loans"]:
        cut.execute(f"create view {name} as select * from read_parquet('{(cfg.gold_dir / name).as_posix()}.parquet')")
    cut.register("pay_cut", pay_cut)
    cut.register("tx_cut", tx)
    cut.execute("create view fact_monthly_payments as select * replace (snapshot_month::date as snapshot_month) "
                "from pay_cut")  # fmt: skip
    cut.execute("create view fact_transactions as select * from tx_cut")
    obs = obs.date()
    past_only = build_features(cut, cfg, [obs])

    now = feats[feats["obs_month"] == pd.Timestamp(obs)].set_index("client_id")[FEATURES].sort_index()
    past_only = past_only.set_index("client_id")[FEATURES].sort_index()
    assert now.index.equals(past_only.index)
    pd.testing.assert_frame_equal(now, past_only, check_dtype=False)


def test_split_has_no_shared_clients(feats):
    split = temporal_split(feats, horizon_months=12)
    tr, va, te = (set(d["client_id"]) for d in (split.train, split.valid, split.test))
    assert not (tr & va) and not (tr & te) and not (va & te)
    assert split.train["obs_month"].max() < split.valid["obs_month"].min() <= split.test["obs_month"].min()


def test_training_end_to_end(gold, tmp_path, monkeypatch, feats):
    from ml import risk_model

    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'mlflow.db').as_posix()}")
    monkeypatch.setenv("OWL_MLFLOW_ARTIFACTS", str(tmp_path / "artifacts"))
    cfg = replace(MLConfig(data_dir=gold))
    cfg.ml_dir.mkdir(parents=True, exist_ok=True)
    feats.to_parquet(cfg.features_path, index=False)
    summary = risk_model.run(cfg, log=lambda *_: None)

    assert summary["champion"] in {"scorecard", "lightgbm"}
    for r in summary["results"].values():
        assert r["test"]["auc"] > 0.6  # clearly better than a coin
    assert (cfg.models_dir / "risk_champion.joblib").exists()
    meta = json.loads((cfg.models_dir / "risk_champion.json").read_text())
    assert meta["features"] == FEATURES
    assert (cfg.reports_dir / "scorecard_points.csv").exists()
    assert (cfg.reports_dir / "fairness_region.csv").exists()


def test_observation_months_need_history(gold):
    from ml.data import connect

    cfg = MLConfig(data_dir=gold, tx_lookback_months=24)
    with pytest.raises(ValueError, match="Not enough history"):
        observation_months(connect(cfg.gold_dir), cfg)
