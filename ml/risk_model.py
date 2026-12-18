"""Credit risk model: scorecard (WoE + logistic regression) against LightGBM.

Steps
-----
1. Temporal split of the feature table by observation month:
   train (oldest months) -> validation (next) -> test (latest, "out of time").
   Never a random split: the model must predict a future it has not seen.
2. Four candidates, to compare model families and class-imbalance handling:
   scorecard and LightGBM, each without and with class weighting.
3. Champion = best validation AUC among the models whose probabilities stay
   calibrated (class weighting inflates PDs; see docs/ml.md).
4. Decision threshold from a cost matrix (validation), then everything is
   reported once on the untouched test set: AUC, KS, Brier, calibration,
   precision / recall at the threshold, SHAP, points table and fairness.
5. Every model is a run in MLflow (params, metrics, charts); the champion is
   saved to data/ml/models for the batch scoring of week 4.
"""

from __future__ import annotations

import hashlib
import json
import time
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd

from . import __version__, plots
from .config import MLConfig
from .features import CATEGORICAL_FEATURES, FEATURE_LABELS_ES, FEATURES, NUMERIC_FEATURES, TARGET
from .metrics import best_threshold, bootstrap_auc_ci, calibration_table, classification_metrics, fairness_table
from .scorecard import ScorecardModel, pd_to_score
from .tracking import start

# --------------------------------------------------------------------------- split


@dataclass
class Split:
    train: pd.DataFrame
    valid: pd.DataFrame
    test: pd.DataFrame
    mode: str  # "strict" (training targets end before the test month) or "overlapping"

    def describe(self) -> dict[str, str]:
        def rng(d: pd.DataFrame) -> str:
            return f"{d['obs_month'].min():%Y-%m}..{d['obs_month'].max():%Y-%m}"

        return {"train": rng(self.train), "valid": rng(self.valid), "test": rng(self.test), "mode": self.mode}


def client_group(client_id: pd.Series, shares: tuple[float, float] = (0.6, 0.2), salt: str = "") -> pd.Series:
    """Stable train / valid / test group per client (hash of the id, same every run)."""
    h = client_id.map(lambda c: int(hashlib.md5((salt + c).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF)
    return pd.Series(
        np.select([h < shares[0], h < shares[0] + shares[1]], ["train", "valid"], "test"), index=client_id.index
    )


def temporal_split(df: pd.DataFrame, horizon_months: int) -> Split:
    """Split by time AND by client, so the test has months and clients the model never saw.

    By time: the latest observation month is the test ("out of time"), older
    months train the model. If a training row is observed at month m its
    target looks at m .. m+11; a strict test needs m + 12 <= test month, so
    training targets end before the test starts. With 24 months of movements
    there is not enough history for that, so we fall back to an
    "overlapping" split and say so (generate with --tx-months 36 for strict).

    By client: the same client appears every month with almost the same
    features and the same future default. Without this, a flexible model
    memorises clients (train AUC 1.0) and the test looks much better than
    reality. Each client belongs to exactly one of train / valid / test.
    """
    months = sorted(df["obs_month"].unique())
    if len(months) < 3:
        raise ValueError("Need at least 3 observation months (train, validation, test).")
    test_m = months[-1]
    strict = [m for m in months if m + pd.DateOffset(months=horizon_months) <= test_m]
    if len(strict) >= 3:
        train_m, valid_m, mode = strict[:-2], strict[-2:], "strict"
    else:
        n_valid = 2 if len(months) >= 5 else 1
        train_m, valid_m, mode = months[: -1 - n_valid], months[-1 - n_valid : -1], "overlapping"
    group = client_group(df["client_id"])
    in_months = df["obs_month"].isin
    return Split(
        train=df[in_months(train_m) & (group == "train")],
        valid=df[in_months(valid_m) & (group == "valid")],
        test=df[(df["obs_month"] == test_m) & (group == "test")],
        mode=mode,
    )


# -------------------------------------------------------------------------- models


def _as_lgb_frame(X: pd.DataFrame, categories: dict[str, list[str]]) -> pd.DataFrame:
    """LightGBM handles categories natively if they are pandas 'category' columns
    with the SAME category list in train, validation, test and scoring."""
    X = X.copy()
    for c, cats in categories.items():
        X[c] = pd.Categorical(X[c], categories=cats)
    return X


class LightGBMModel:
    """Thin wrapper so both model families share fit / predict_proba."""

    def __init__(self, seed: int, scale_pos_weight: float = 1.0):
        self.seed = seed
        self.scale_pos_weight = scale_pos_weight
        self.params = {
            "n_estimators": 2000,  # upper bound; early stopping picks the real number
            "learning_rate": 0.03,
            "num_leaves": 15,
            "min_child_samples": 50,
            "subsample": 0.8,
            "subsample_freq": 1,
            "colsample_bytree": 0.8,
            "reg_lambda": 1.0,
        }

    def fit(self, X: pd.DataFrame, y, client_id: pd.Series) -> LightGBMModel:
        """Early stopping needs its own data. If it used the validation set, the
        validation AUC would be optimistic (the number of trees was chosen to
        maximise it) and the comparison with the scorecard would be unfair.
        So 15% of the TRAINING clients are set aside just for early stopping."""
        self.categories_ = {c: sorted(X[c].unique()) for c in CATEGORICAL_FEATURES}
        es = client_group(client_id, shares=(0.85, 0.15), salt="early-stopping") != "train"
        y = pd.Series(np.asarray(y), index=X.index)
        self.model_ = lgb.LGBMClassifier(
            **self.params, scale_pos_weight=self.scale_pos_weight, random_state=self.seed, verbose=-1
        )
        warnings.filterwarnings("ignore", message=".*eval_set.*deprecated", category=Warning)
        self.model_.fit(
            _as_lgb_frame(X[~es], self.categories_),
            y[~es],
            eval_set=[(_as_lgb_frame(X[es], self.categories_), y[es])],
            eval_metric="auc",
            callbacks=[lgb.early_stopping(100, verbose=False)],
        )
        return self

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.model_.predict_proba(_as_lgb_frame(X, self.categories_))

    def shap_values(self, X: pd.DataFrame):
        import shap

        explainer = shap.TreeExplainer(self.model_)
        return explainer(_as_lgb_frame(X, self.categories_))


@dataclass
class Candidate:
    name: str
    family: str
    class_weighting: str
    calibrated: bool  # class weighting distorts probabilities
    model: object = None


def make_candidates(cfg: MLConfig, y_train: pd.Series) -> list[Candidate]:
    ratio = float((1 - y_train).sum() / max(y_train.sum(), 1))
    sc = {
        "categorical": CATEGORICAL_FEATURES,
        "base": cfg.score_base,
        "base_odds": cfg.score_base_odds,
        "pdo": cfg.score_pdo,
    }
    return [
        Candidate("scorecard", "scorecard", "none", True, ScorecardModel(**sc)),
        Candidate("scorecard_balanced", "scorecard", "balanced", False, ScorecardModel(**sc, class_weight="balanced")),
        Candidate("lightgbm", "lightgbm", "none", True, LightGBMModel(cfg.seed)),
        Candidate(
            "lightgbm_balanced",
            "lightgbm",
            f"scale_pos_weight={ratio:.1f}",
            False,
            LightGBMModel(cfg.seed, scale_pos_weight=ratio),
        ),
    ]


def fit_candidate(c: Candidate, split: Split) -> None:
    X, y = split.train[FEATURES], split.train[TARGET]
    if c.family == "lightgbm":
        c.model.fit(X, y, split.train["client_id"])
    else:
        c.model.fit(X, y)


def predict_pd(model, X: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(X[FEATURES])[:, 1]


# --------------------------------------------------------------------- explanations


def reason_codes_from_contrib(contrib: pd.DataFrame, top: int = 3) -> pd.DataFrame:
    """Top variables pushing each client's risk UP (largest positive contribution)."""
    vals = contrib.to_numpy()
    cols = np.array(contrib.columns)
    order = np.argsort(-vals, axis=1)[:, :top]
    out = {}
    for k in range(top):
        idx = order[:, k]
        v = vals[np.arange(len(vals)), idx]
        names = np.array([FEATURE_LABELS_ES.get(c, c) for c in cols[idx]])
        out[f"reason_{k + 1}"] = np.where(v > 0, names, "")
        out[f"reason_{k + 1}_impact"] = np.round(np.where(v > 0, v, 0.0), 4)
    return pd.DataFrame(out, index=contrib.index)


def scorecard_contrib(model: ScorecardModel, X: pd.DataFrame) -> pd.DataFrame:
    """Risk contribution per variable = points the client LOSES versus the best bin."""
    pts = model.points(X)
    table = model.points_table()
    best = table.groupby("variable")["points"].max()
    return best[pts.columns] - pts


# ---------------------------------------------------------------------------- main


def run(cfg: MLConfig, log=print) -> dict:
    t0 = time.perf_counter()
    if not cfg.features_path.exists():
        raise FileNotFoundError(f"{cfg.features_path} not found. Run first: python -m ml features")
    df = pd.read_parquet(cfg.features_path)
    split = temporal_split(df, cfg.horizon_months)
    sd = split.describe()
    log(
        f"Split ({sd['mode']}): train {sd['train']} ({len(split.train):,}) | "
        f"valid {sd['valid']} ({len(split.valid):,}) | test {sd['test']} ({len(split.test):,})"
    )
    if split.mode == "overlapping":
        log(
            "  Note: training targets overlap the test months in calendar time (24 months of movements). "
            "Clients are still disjoint. Use --tx-months 36 for a strict out-of-time test."
        )

    reports = cfg.reports_dir
    reports.mkdir(parents=True, exist_ok=True)
    cfg.models_dir.mkdir(parents=True, exist_ok=True)
    mlflow = start(cfg.mlflow_experiment_risk)

    candidates = make_candidates(cfg, split.train[TARGET])
    results: dict[str, dict] = {}
    preds_test: dict[str, np.ndarray] = {}

    with mlflow.start_run(run_name=f"train-{datetime.now():%Y%m%d-%H%M%S}") as parent:
        mlflow.log_params({f"split_{k}": v for k, v in sd.items()})
        mlflow.log_params(
            {
                "n_features": len(FEATURES),
                "horizon_months": cfg.horizon_months,
                "tx_lookback_months": cfg.tx_lookback_months,
                "cost_fn": cfg.cost_false_negative,
                "cost_fp": cfg.cost_false_positive,
                "ml_version": __version__,
            }
        )

        for c in candidates:
            with mlflow.start_run(run_name=c.name, nested=True) as child:
                fit_candidate(c, split)
                p_valid = predict_pd(c.model, split.valid)
                p_test = predict_pd(c.model, split.test)
                thr, _ = best_threshold(split.valid[TARGET], p_valid, cfg.cost_false_negative, cfg.cost_false_positive)
                m_valid = classification_metrics(split.valid[TARGET], p_valid, thr)
                m_test = classification_metrics(split.test[TARGET], p_test, thr)
                m_test["auc_ci_low"], m_test["auc_ci_high"] = bootstrap_auc_ci(
                    split.test[TARGET], p_test, seed=cfg.seed
                )
                params = {"family": c.family, "class_weighting": c.class_weighting}
                if c.family == "lightgbm":
                    params.update(c.model.params)
                    params["best_iteration"] = c.model.model_.best_iteration_
                else:
                    params.update(
                        {
                            "n_bins": c.model.n_bins,
                            "min_iv": c.model.min_iv,
                            "C": c.model.C,
                            "n_selected": len(c.model.selected_),
                        }
                    )
                mlflow.log_params(params)
                mlflow.log_metrics({f"valid_{k}": v for k, v in m_valid.items()})
                mlflow.log_metrics({f"test_{k}": v for k, v in m_test.items()})
                results[c.name] = {
                    "run_id": child.info.run_id,
                    "threshold": thr,
                    "valid": m_valid,
                    "test": m_test,
                    "calibrated": c.calibrated,
                    "params": params,
                }
                preds_test[c.name] = p_test
                log(
                    f"  {c.name:<20} valid AUC {m_valid['auc']:.3f}  test AUC {m_test['auc']:.3f} "
                    f"[{m_test['auc_ci_low']:.3f}-{m_test['auc_ci_high']:.3f}]  "
                    f"KS {m_test['ks']:.3f}  Brier {m_test['brier']:.4f}  mean PD {m_test['mean_pd']:.3f} "
                    f"(observed {m_test['default_rate']:.3f})"
                )

        # ---- comparison -------------------------------------------------------
        rows = []
        for name, r in results.items():
            for part in ("valid", "test"):
                rows.append({"model": name, "split": part, **r[part]})
        comparison = pd.DataFrame(rows)
        comparison.to_csv(reports / "model_comparison.csv", index=False)

        champion_name = max(
            (n for n, r in results.items() if r["calibrated"]), key=lambda n: results[n]["valid"]["auc"]
        )
        champ = next(c for c in candidates if c.name == champion_name)
        thr = results[champion_name]["threshold"]
        log(f"Champion: {champion_name} (threshold PD >= {thr:.3f})")

        y_test = split.test[TARGET].to_numpy()
        plots.roc_plot({n: (y_test, p) for n, p in preds_test.items()}, reports / "roc.png")
        plots.calibration_plot(
            {n: calibration_table(y_test, p) for n, p in preds_test.items()}, reports / "calibration.png"
        )
        _, cost_curve = best_threshold(
            split.valid[TARGET], predict_pd(champ.model, split.valid), cfg.cost_false_negative, cfg.cost_false_positive
        )
        plots.cost_plot(cost_curve, thr, reports / "cost_curve.png")

        # ---- scorecard: IV and points table (always, it is the interpretable model)
        sc = next(c for c in candidates if c.name == "scorecard").model
        iv = sc.binner_.iv_table()
        iv.to_csv(reports / "information_value.csv", index=False)
        plots.bar_plot(iv.set_index("variable")["iv"], "Information Value (train)", reports / "information_value.png")
        sc.points_table().to_csv(reports / "scorecard_points.csv", index=False)

        # ---- SHAP on LightGBM (global importance + beeswarm) ------------------
        lgbm = next(c for c in candidates if c.name == "lightgbm").model
        sample = split.test.sample(min(3000, len(split.test)), random_state=cfg.seed)
        sv = lgbm.shap_values(sample[FEATURES])
        shap_imp = pd.Series(np.abs(sv.values).mean(axis=0), index=FEATURES, name="mean_abs_shap")
        shap_imp.sort_values(ascending=False).to_csv(reports / "shap_importance.csv")
        plots.bar_plot(shap_imp, "Mean |SHAP| (LightGBM, log-odds)", reports / "shap_importance.png")
        _shap_beeswarm(sv, reports / "shap_beeswarm.png")

        # ---- champion on the full test set: scores, reasons, fairness ---------
        test = split.test.copy()
        test["pd"] = preds_test[champion_name]
        test["score"] = pd_to_score(test["pd"].to_numpy(), cfg.score_base, cfg.score_base_odds, cfg.score_pdo)
        test["decision"] = np.where(test["pd"] >= thr, "reject", "approve")
        if champ.family == "lightgbm":
            contrib = pd.DataFrame(champ.model.shap_values(test[FEATURES]).values, columns=FEATURES, index=test.index)
        else:
            contrib = scorecard_contrib(champ.model, test[FEATURES])
        reasons = reason_codes_from_contrib(contrib)
        explained = pd.concat([test[["client_id", "obs_month", TARGET, "pd", "score", "decision"]], reasons], axis=1)
        explained.sort_values("pd", ascending=False).to_csv(reports / "test_scores_explained.csv", index=False)

        fairness = {}
        for col in ["region", "age_band", "gender"]:
            ft = fairness_table(test, col, "pd", TARGET, thr)
            ft.to_csv(reports / f"fairness_{col}.csv", index=False)
            fairness[col] = {
                "min_approval_ratio": float(ft["approval_ratio"].min()),
                "auc_range": float(ft["auc"].max() - ft["auc"].min()),
            }

        oracle = _oracle_auc(cfg, split.test)
        summary = {
            "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "ml_version": __version__,
            "split": sd,
            "rows": {"train": len(split.train), "valid": len(split.valid), "test": len(split.test)},
            "champion": champion_name,
            "champion_run_id": results[champion_name]["run_id"],
            "threshold": thr,
            "results": {n: {k: r[k] for k in ("valid", "test", "calibrated", "threshold")} for n, r in results.items()},
            "fairness": fairness,
            "oracle_auc_test": oracle,
        }
        (reports / "summary.json").write_text(json.dumps(summary, indent=2, default=str))

        # ---- save the champion for batch scoring ----------------------------------
        bundle = {
            "model": champ.model,
            "name": champion_name,
            "family": champ.family,
            "threshold": thr,
            "features": FEATURES,
            "numeric": NUMERIC_FEATURES,
            "categorical": CATEGORICAL_FEATURES,
            "score_scale": {"base": cfg.score_base, "base_odds": cfg.score_base_odds, "pdo": cfg.score_pdo},
            "run_id": results[champion_name]["run_id"],
            "trained_at": summary["trained_at"],
        }
        joblib.dump(bundle, cfg.models_dir / "risk_champion.joblib")
        (cfg.models_dir / "risk_champion.json").write_text(
            json.dumps({k: v for k, v in bundle.items() if k != "model"}, indent=2)
        )

        mlflow.set_tags({"champion": champion_name, "split_mode": split.mode})
        mlflow.log_metrics({f"champion_test_{k}": v for k, v in results[champion_name]["test"].items()})
        if oracle is not None:
            mlflow.log_metric("oracle_auc_test", oracle)
        mlflow.log_artifacts(str(reports), artifact_path="reports")
        mlflow.log_artifact(str(cfg.models_dir / "risk_champion.joblib"), artifact_path="model")
        summary["parent_run_id"] = parent.info.run_id

    log(f"Reports in {reports}  |  model in {cfg.models_dir}  ({time.perf_counter() - t0:.0f} s)")
    if oracle is not None:
        log(f"Reference: AUC of the generator's hidden origination PD on the test set = {oracle:.3f}")
    return summary


def _shap_beeswarm(sv, path) -> None:
    import matplotlib.pyplot as plt
    import shap

    shap.plots.beeswarm(sv, max_display=15, show=False)
    fig = plt.gcf()
    fig.set_size_inches(8, 6.5)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def _oracle_auc(cfg: MLConfig, test: pd.DataFrame) -> float | None:
    """AUC of the generator's hidden PD: only possible because the data is synthetic.

    Client PD = 1 - prod(1 - loan PD) over the client's loans open at the
    observation date. That PD is fixed when the loan is created, so it is the
    ceiling for a model that only sees the client at origination. A behaviour
    model can beat it: recent payments and bank movements show how that hidden
    risk is actually playing out (a client already 60 days late is very likely
    to reach 90).
    """
    truth = cfg.data_dir / "ground_truth" / "loan_risk.parquet"
    if not truth.exists():
        return None
    from sklearn.metrics import roc_auc_score

    from .data import connect

    con = connect(cfg.gold_dir)
    obs = test["obs_month"].iloc[0].date()
    con.register("truth", pd.read_parquet(truth, columns=["loan_id", "latent_pd_12m"]))
    pdc = con.execute(
        """
        select p.client_id, 1 - exp(sum(ln(1 - t.latent_pd_12m))) as oracle_pd
        from fact_monthly_payments p join truth t using (loan_id)
        where p.snapshot_month = $obs::date - interval 1 month and p.loan_status = 'active'
        group by 1
        """,
        {"obs": obs},
    ).df()
    d = test[["client_id", TARGET]].merge(pdc, on="client_id", how="inner")
    return float(roc_auc_score(d[TARGET], d["oracle_pd"]))
