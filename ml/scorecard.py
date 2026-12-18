"""Credit scorecard: Weight of Evidence (WoE) binning + logistic regression.

This is how banks have built application and behaviour scorecards for
decades, and regulators still like it because every point can be explained:

1. Cut every variable into a few bins (cut points found by a tiny decision
   tree for numbers, the categories themselves for text). Missing values get their own bin.
2. Replace each bin by its Weight of Evidence:
       WoE = ln( share of good clients in the bin / share of bad clients in the bin )
   WoE > 0: safer than average. WoE < 0: riskier than average.
3. Fit a logistic regression on the WoE values (one coefficient per variable).
4. Turn log-odds into points: score = offset + factor * ln(odds good:bad),
   with factor = PDO / ln(2). The score splits exactly into points per
   variable and bin, which is the "points table" a credit officer reads.

Information Value (IV) summarises how much a variable separates good from
bad: < 0.02 useless, 0.02-0.1 weak, 0.1-0.3 medium, > 0.3 strong.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.linear_model import LogisticRegression
from sklearn.tree import DecisionTreeClassifier

MISSING = "missing"


@dataclass
class VariableBins:
    name: str
    kind: str  # "numeric" or "categorical"
    edges: list[float] = field(default_factory=list)  # inner cut points (numeric)
    woe: dict[str, float] = field(default_factory=dict)  # bin label -> WoE
    iv: float = 0.0
    table: pd.DataFrame | None = None


class WoEBinner:
    """Learns bins and WoE on the training data only, then transforms any data."""

    def __init__(self, n_bins: int = 6, min_bin_share: float = 0.03, smoothing: float = 0.5):
        self.n_bins = n_bins
        self.min_bin_share = min_bin_share
        self.smoothing = smoothing  # avoids ln(0) in bins with no defaults
        self.bins_: dict[str, VariableBins] = {}

    # -------------------------------------------------------------- binning
    def _labels(self, x: pd.Series, vb: VariableBins) -> pd.Series:
        if vb.kind == "numeric":
            codes = np.searchsorted(vb.edges, x.to_numpy(dtype=float), side="left")
            labels = pd.Series([_interval_label(vb.edges, int(c)) for c in codes], index=x.index)
            return labels.where(x.notna(), MISSING)
        return x.fillna(MISSING).astype(str)

    def _fit_numeric(self, name: str, x: pd.Series, y: pd.Series) -> VariableBins:
        """Supervised binning: a small decision tree on this one variable finds the
        cut points that best separate good from bad (a common "optimal binning").
        Each bin keeps at least min_bin_share of the rows so its WoE is stable."""
        known = x.notna()
        tree = DecisionTreeClassifier(
            max_leaf_nodes=self.n_bins,
            min_samples_leaf=max(int(self.min_bin_share * known.sum()), 1),
            random_state=0,
        )
        tree.fit(x[known].to_numpy(dtype=float).reshape(-1, 1), y[known])
        t = tree.tree_
        edges = sorted({round(float(v), 6) for v, f in zip(t.threshold, t.feature, strict=True) if f >= 0})
        edges = self._make_monotonic(x[known].to_numpy(dtype=float), y[known].to_numpy(), edges)
        return VariableBins(name, "numeric", edges=edges)

    @staticmethod
    def _make_monotonic(x: np.ndarray, y: np.ndarray, edges: list[float]) -> list[float]:
        """Merge neighbouring bins until the default rate only goes one way.

        A scorecard where "more gambling" sometimes gives MORE points is hard to
        defend in front of a credit committee, and usually just noise. The
        direction (up or down) is the sign of the correlation with the target.
        """
        edges = list(edges)
        direction = np.sign(np.corrcoef(x, y)[0, 1]) or 1.0
        while edges:
            codes = np.searchsorted(edges, x, side="left")
            rates = np.array([y[codes == k].mean() for k in range(len(edges) + 1)])
            steps = np.diff(rates) * direction
            bad = np.flatnonzero(steps < 0)
            if not len(bad):
                break
            # Remove the cut point with the smallest violation first.
            i = bad[np.argmin(np.abs(steps[bad]))]
            del edges[i]
        return edges

    def fit(self, X: pd.DataFrame, y: pd.Series, categorical: list[str]) -> WoEBinner:
        y = pd.Series(np.asarray(y), index=X.index)
        n_bad, n_good = y.sum(), (1 - y).sum()
        for name in X.columns:
            x = X[name]
            if name in categorical:
                vb = VariableBins(name, "categorical")
                # Rare categories are merged into "other" so their WoE is stable.
                share = x.fillna(MISSING).value_counts(normalize=True)
                rare = set(share[share < self.min_bin_share].index)
                labels = self._labels(x, vb).where(lambda s, r=rare: ~s.isin(r), "other")
            else:
                vb = self._fit_numeric(name, x, y)
                labels = self._labels(x, vb)
            g = pd.DataFrame({"bin": labels, "bad": y}).groupby("bin")["bad"].agg(["size", "sum"])
            g.columns = ["n", "bad"]
            g["good"] = g["n"] - g["bad"]
            s = self.smoothing
            g["dist_good"] = (g["good"] + s) / (n_good + s * len(g))
            g["dist_bad"] = (g["bad"] + s) / (n_bad + s * len(g))
            g["woe"] = np.log(g["dist_good"] / g["dist_bad"])
            g["iv"] = (g["dist_good"] - g["dist_bad"]) * g["woe"]
            g["bad_rate"] = g["bad"] / g["n"]
            if vb.kind == "numeric":  # keep bins in numeric order (missing last), not alphabetical
                order = [_interval_label(vb.edges, k) for k in range(len(vb.edges) + 1)] + [MISSING]
                g = g.reindex([b for b in order if b in g.index])
            vb.woe = g["woe"].to_dict()
            vb.iv = float(g["iv"].sum())
            vb.table = g.reset_index()
            self.bins_[name] = vb
        return self

    def bin_labels(self, X: pd.DataFrame) -> pd.DataFrame:
        out = {}
        for name, vb in self.bins_.items():
            labels = self._labels(X[name], vb)
            if vb.kind == "categorical":
                known = set(vb.woe)
                labels = labels.where(labels.isin(known), "other" if "other" in known else MISSING)
            out[name] = labels
        return pd.DataFrame(out, index=X.index)

    def transform(self, X: pd.DataFrame) -> pd.DataFrame:
        labels = self.bin_labels(X)
        # Unseen bins (a category never seen in training) get WoE 0 = neutral.
        return pd.DataFrame(
            {name: labels[name].map(vb.woe).fillna(0.0).astype(float) for name, vb in self.bins_.items()},
            index=X.index,
        )

    def iv_table(self) -> pd.DataFrame:
        return (
            pd.DataFrame({"variable": list(self.bins_), "iv": [vb.iv for vb in self.bins_.values()]})
            .sort_values("iv", ascending=False)
            .reset_index(drop=True)
        )


def _interval_label(edges: list[float], code: int) -> str:
    lo = "-inf" if code == 0 else f"{edges[code - 1]:g}"
    hi = "inf" if code == len(edges) else f"{edges[code]:g}"
    return f"({lo}, {hi}]"


class ScorecardModel(BaseEstimator, ClassifierMixin):
    """WoE binning + logistic regression, with a points table.

    Variables whose IV is below ``min_iv`` are dropped: they add noise and
    points nobody can justify.
    """

    def __init__(
        self,
        categorical: list[str] | None = None,
        n_bins: int = 6,
        min_iv: float = 0.02,
        C: float = 1.0,
        class_weight: str | None = None,
        base: float = 600.0,
        base_odds: float = 50.0,
        pdo: float = 20.0,
    ):
        self.categorical = categorical
        self.n_bins = n_bins
        self.min_iv = min_iv
        self.C = C
        self.class_weight = class_weight
        self.base = base
        self.base_odds = base_odds
        self.pdo = pdo

    def fit(self, X: pd.DataFrame, y) -> ScorecardModel:
        self.binner_ = WoEBinner(n_bins=self.n_bins).fit(X, y, self.categorical or [])
        iv = self.binner_.iv_table()
        self.selected_ = iv.loc[iv["iv"] >= self.min_iv, "variable"].tolist()
        self.lr_ = LogisticRegression(C=self.C, class_weight=self.class_weight, max_iter=1000)
        self.lr_.fit(self.binner_.transform(X)[self.selected_], np.asarray(y))
        self.classes_ = self.lr_.classes_
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.lr_.predict_proba(self.binner_.transform(X)[self.selected_])

    # ---------------------------------------------------------------- points
    @property
    def factor(self) -> float:
        return self.pdo / np.log(2)

    @property
    def offset(self) -> float:
        return self.base - self.factor * np.log(self.base_odds)

    def points_table(self) -> pd.DataFrame:
        """Points for every (variable, bin). Score = sum of the points of a client's bins."""
        k = len(self.selected_)
        b0 = self.lr_.intercept_[0]
        rows = []
        for coef, name in zip(self.lr_.coef_[0], self.selected_, strict=True):
            vb = self.binner_.bins_[name]
            for _, r in vb.table.iterrows():
                pts = -self.factor * coef * r["woe"] + (self.offset - self.factor * b0) / k
                rows.append(
                    {
                        "variable": name,
                        "bin": r["bin"],
                        "n": int(r["n"]),
                        "bad_rate": r["bad_rate"],
                        "woe": r["woe"],
                        "points": round(pts, 1),
                    }
                )
        return pd.DataFrame(rows)

    def points(self, X: pd.DataFrame) -> pd.DataFrame:
        """Points per variable for each client (rows) -- the scorecard explanation."""
        k = len(self.selected_)
        b0 = self.lr_.intercept_[0]
        woe = self.binner_.transform(X)[self.selected_]
        pts = -self.factor * woe * self.lr_.coef_[0] + (self.offset - self.factor * b0) / k
        return pts

    def credit_score(self, X: pd.DataFrame) -> np.ndarray:
        """Credit score: higher = safer. Same information as the PD, on a points scale."""
        return self.points(X).sum(axis=1).to_numpy()


def pd_to_score(pd_: np.ndarray, base: float = 600.0, base_odds: float = 50.0, pdo: float = 20.0) -> np.ndarray:
    """Map any model's probability of default onto the scorecard scale."""
    p = np.clip(pd_, 1e-6, 1 - 1e-6)
    factor = pdo / np.log(2)
    return base - factor * np.log(base_odds) + factor * np.log((1 - p) / p)
