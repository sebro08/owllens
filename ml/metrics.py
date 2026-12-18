"""Evaluation helpers for a probability-of-default model.

- AUC: probability that a random defaulter gets a higher PD than a random
  good client. Ranking quality only; says nothing about calibration.
- KS: biggest gap between the cumulative PD distributions of bad and good
  clients. Very common in banking; for a binary target it is a monotone
  cousin of AUC (both measure separation).
- Brier score / calibration curve: do the probabilities mean what they say?
  If the model says 10%, about 10 out of 100 such clients should default.
  Needed to price loans and to compute expected loss (PD x LGD x EAD).
- Cost matrix threshold: the PD cut-off that minimises the expected cost of
  the two errors, which are not equally expensive in lending.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)


def ks_statistic(y_true, y_score) -> float:
    y = np.asarray(y_true)
    s = np.asarray(y_score)
    order = np.argsort(s, kind="mergesort")
    y_sorted = y[order]
    s_sorted = s[order]
    cum_bad = np.cumsum(y_sorted) / max(y.sum(), 1)
    cum_good = np.cumsum(1 - y_sorted) / max((1 - y).sum(), 1)
    # Only compare at the end of each run of tied scores.
    last_of_tie = np.r_[s_sorted[1:] != s_sorted[:-1], True]
    return float(np.max(np.abs(cum_bad - cum_good)[last_of_tie]))


def classification_metrics(y_true, pd_, threshold: float | None = None) -> dict[str, float]:
    y = np.asarray(y_true)
    p = np.clip(np.asarray(pd_), 1e-6, 1 - 1e-6)
    out = {
        "auc": roc_auc_score(y, p),
        "gini": 2 * roc_auc_score(y, p) - 1,
        "ks": ks_statistic(y, p),
        "pr_auc": average_precision_score(y, p),
        "brier": brier_score_loss(y, p),
        "log_loss": log_loss(y, p),
        "mean_pd": float(p.mean()),
        "default_rate": float(y.mean()),
    }
    if threshold is not None:
        pred = (p >= threshold).astype(int)
        out.update(
            {
                "threshold": threshold,
                "precision": precision_score(y, pred, zero_division=0),
                "recall": recall_score(y, pred, zero_division=0),
                "approval_rate": float(1 - pred.mean()),
                "bad_rate_approved": float(y[pred == 0].mean()) if (pred == 0).any() else 0.0,
            }
        )
    return {k: float(v) for k, v in out.items()}


def expected_cost(y_true, pd_, threshold: float, cost_fn: float, cost_fp: float) -> float:
    """Average cost per client of rejecting everyone with PD >= threshold."""
    y = np.asarray(y_true)
    reject = np.asarray(pd_) >= threshold
    fn = np.sum(~reject & (y == 1))  # approved, then defaulted
    fp = np.sum(reject & (y == 0))  # rejected, would have paid
    return float((cost_fn * fn + cost_fp * fp) / len(y))


def best_threshold(y_true, pd_, cost_fn: float, cost_fp: float) -> tuple[float, pd.DataFrame]:
    """Scan PD cut-offs and keep the one with the lowest expected cost.

    With calibrated probabilities the theory says the answer is close to
    cost_fp / (cost_fp + cost_fn): reject when PD * cost_fn > (1 - PD) * cost_fp.
    """
    grid = np.round(np.arange(0.01, 0.80, 0.005), 3)
    costs = [expected_cost(y_true, pd_, t, cost_fn, cost_fp) for t in grid]
    curve = pd.DataFrame({"threshold": grid, "expected_cost": costs})
    return float(curve.loc[curve["expected_cost"].idxmin(), "threshold"]), curve


def calibration_table(y_true, pd_, n_bins: int = 10) -> pd.DataFrame:
    """Observed default rate against mean predicted PD, by PD decile."""
    df = pd.DataFrame({"y": np.asarray(y_true), "pd": np.asarray(pd_)})
    df["bin"] = pd.qcut(df["pd"].rank(method="first"), n_bins, labels=False)
    t = df.groupby("bin").agg(n=("y", "size"), mean_pd=("pd", "mean"), observed=("y", "mean")).reset_index()
    return t


def fairness_table(df: pd.DataFrame, group_col: str, pd_col: str, y_col: str, threshold: float) -> pd.DataFrame:
    """Model quality and decisions per group (region, age band...).

    approval_ratio compares each group's approval rate with the best-treated
    group; the classic "four-fifths rule" flags ratios under 0.8.
    """
    rows = []
    for g, d in df.groupby(group_col, observed=True):
        y = d[y_col].to_numpy()
        p = d[pd_col].to_numpy()
        reject = p >= threshold
        auc = roc_auc_score(y, p) if 0 < y.sum() < len(y) else np.nan
        rows.append(
            {
                group_col: g,
                "n": len(d),
                "default_rate": y.mean(),
                "mean_pd": p.mean(),
                "auc": auc,
                "approval_rate": 1 - reject.mean(),
                # Of the clients who did pay, how many did we wrongly reject?
                "false_rejection_rate": reject[y == 0].mean() if (y == 0).any() else np.nan,
                # Of the clients who defaulted, how many did we catch?
                "recall": reject[y == 1].mean() if (y == 1).any() else np.nan,
            }
        )
    t = pd.DataFrame(rows)
    t["approval_ratio"] = t["approval_rate"] / t["approval_rate"].max()
    return t


def bootstrap_auc_ci(y_true, pd_, n: int = 300, seed: int = 0) -> tuple[float, float]:
    """95% confidence interval of the AUC by resampling the test set.

    A test set with ~80 defaults gives an AUC that can move by +-0.03 just by
    chance: the interval tells you whether two models really differ.
    """
    rng = np.random.default_rng(seed)
    y = np.asarray(y_true)
    p = np.asarray(pd_)
    aucs = []
    for _ in range(n):
        idx = rng.integers(0, len(y), len(y))
        if 0 < y[idx].sum() < len(idx):
            aucs.append(roc_auc_score(y[idx], p[idx]))
    lo, hi = np.percentile(aucs, [2.5, 97.5])
    return float(lo), float(hi)
