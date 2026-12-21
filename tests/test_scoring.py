"""Tests for batch scoring (week 4).

They check the contract the dashboard (and a future front end) rely on:
one row per client, valid probabilities, explanations that add up, a
model version on every row, and an idempotent re-run.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from ml.features import FEATURES
from ml.scoring import RISK_BANDS, risk_band, summarize


def test_risk_band_edges():
    p = np.array([0.0, 0.0199, 0.02, 0.049, 0.05, 0.1, 0.19, 0.2, 0.99])
    assert list(risk_band(p)) == ["A", "A", "B", "B", "C", "D", "D", "E", "E"]
    assert [b[0] for b in RISK_BANDS] == ["A", "B", "C", "D", "E"]


def test_summarize_keeps_only_risk_raising_drivers():
    contrib = pd.DataFrame({"current_dpd": [1.2, -0.5], "age": [-0.1, -0.2], "income_cv_6m": [0.3, -0.1]})
    out = summarize(contrib)
    assert list(out.loc[0, ["driver_1", "driver_2", "driver_3"]]) == ["current_dpd", "income_cv_6m", ""]
    assert out.loc[0, "explanation"].startswith("Días de atraso actuales (+1.20)")
    assert out.loc[1, "explanation"] == ""  # nothing pushes this client's risk up


def _read(cfg, name: str, meta: dict) -> pd.DataFrame:
    return pd.read_parquet(cfg.data_dir / meta["files"][name])


def test_scores_contract(scored):
    cfg, meta = scored
    scores = _read(cfg, "scores", meta)
    assert len(scores) == meta["n_clients"] > 500
    assert scores["client_id"].is_unique
    assert scores["pd_12m"].between(0, 1).all()
    assert set(scores["risk_band"]) <= {"A", "B", "C", "D", "E"}
    assert (scores["model_version"] == meta["model_version"]).all()
    # Higher PD = lower score, and the alert flag follows the training threshold.
    assert scores["pd_12m"].corr(scores["score"], method="spearman") < -0.99
    assert (scores["early_warning"] == (scores["pd_12m"] >= meta["threshold"])).all()
    # The scoring date is the month after the last payment snapshot: no target exists yet.
    assert meta["as_of_month"].endswith("-01")
    assert sum(b["clients"] for b in meta["risk_bands"].values()) == len(scores)


def test_explanations_add_up_to_the_pd(scored):
    cfg, meta = scored
    scores = _read(cfg, "scores", meta).set_index("client_id")
    expl = _read(cfg, "explanations", meta)
    assert len(expl) == len(scores) * len(FEATURES)
    if not meta["explanation_unit"].startswith("log-odds"):
        pytest.skip("scorecard champion: contributions are points, not log-odds")
    logit = meta["explanation_base_value"] + expl.groupby("client_id")["contribution"].sum()
    pd_from_shap = 1 / (1 + np.exp(-logit))
    np.testing.assert_allclose(pd_from_shap.sort_index(), scores["pd_12m"].sort_index(), atol=1e-4)


def test_rescoring_is_idempotent(scored):
    from ml import scoring

    cfg, meta = scored
    again = scoring.run(cfg, log=lambda *_: None)
    assert again["as_of_month"] == meta["as_of_month"]
    parts = list((cfg.scores_dir / "portfolio_scores").glob("as_of_month=*/*.parquet"))
    assert len(parts) == 1  # same month overwrites its partition
    latest = json.loads((cfg.scores_dir / "latest_run.json").read_text(encoding="utf-8"))
    assert latest["model_version"] == meta["model_version"]
