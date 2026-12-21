"""Batch scoring: apply the champion model to the whole portfolio.

Training answers "how good is the model?" on past months whose future we
already know. Scoring answers the business question: "which of today's
clients are likely to default in the next 12 months?". The steps:

1. Pick the scoring date ("as of"): the month after the latest payment
   snapshot in gold. It plays the role of the observation month in training,
   but now the future is unknown, so there is no target.
2. Build the SAME features with the SAME SQL as training (features.py). Using
   one code path for both is what prevents "training / serving skew".
3. Load data/ml/models/risk_champion.joblib and compute PD, score (300-850
   style scale from the scorecard), risk band and an early-warning flag at
   the cost-based threshold chosen in training.
4. Explain every client: SHAP values (LightGBM) or points lost per variable
   (scorecard). The top three risk drivers go into a short text summary.
5. Write Parquet files partitioned by scoring month, plus a JSON with the run
   metadata (model version, threshold, distribution). Re-scoring the same
   month overwrites its partition, so the job is idempotent.

Outputs (data/scores):

    portfolio_scores/as_of_month=YYYY-MM-01/scores.parquet          one row per client
    client_explanations/as_of_month=YYYY-MM-01/explanations.parquet one row per client and feature
    runs/YYYY-MM.json, latest_run.json                              run metadata

The dashboard (and a future React front end) read only these files.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, date, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import __version__
from .config import MLConfig
from .data import connect
from .features import AUDIT_COLUMNS, FEATURE_LABELS_ES, TARGET, build_features
from .risk_model import scorecard_contrib
from .scorecard import pd_to_score

# Risk bands on the probability of default (12 months). Fixed cut-offs, not
# quantiles: a band must mean the same risk every month, so a portfolio that
# gets worse shows more clients in D and E instead of the same 20% per band.
RISK_BANDS = [
    ("A", 0.00, 0.02, "Muy bajo"),
    ("B", 0.02, 0.05, "Bajo"),
    ("C", 0.05, 0.10, "Medio"),
    ("D", 0.10, 0.20, "Alto"),
    ("E", 0.20, 1.01, "Muy alto"),
]

# Columns carried into the scores table so the dashboard can filter and
# segment without joining anything (these are NOT model inputs for the audit columns).
CONTEXT_COLUMNS = [
    "age",
    "monthly_income_crc",
    "n_active_loans",
    "total_balance_crc",
    "total_installment_crc",
    "debt_to_income",
    "current_dpd",
    "max_dpd_12m",
]


def risk_band(pd_: np.ndarray) -> np.ndarray:
    edges = [b[2] for b in RISK_BANDS[:-1]]
    return np.array([b[0] for b in RISK_BANDS])[np.searchsorted(edges, pd_, side="right")]


def default_as_of(con) -> date:
    """Month after the latest payment snapshot: features see every month up to it."""
    last = con.execute("select max(snapshot_month) from fact_monthly_payments").fetchone()[0]
    return (pd.Timestamp(last) + pd.DateOffset(months=1)).date()


def model_version(bundle: dict, model_path: Path) -> str:
    """Readable and unique: <family>-<training date>-<first 8 chars of the file hash>.

    The hash ties every score to the exact model file that produced it, even if
    MLflow is not available where the scores are read.
    """
    digest = hashlib.sha256(model_path.read_bytes()).hexdigest()[:8]
    trained = pd.Timestamp(bundle["trained_at"]).strftime("%Y%m%d")
    return f"{bundle['name']}-{trained}-{digest}"


def explain(bundle: dict, X: pd.DataFrame) -> tuple[pd.DataFrame, float, str]:
    """Per-client contribution of every feature to the risk.

    Positive = pushes the risk UP. Returns (contributions, base value, unit).
    - LightGBM: SHAP values in log-odds. base + sum(contributions) = logit(PD).
    - Scorecard: points the client loses versus the best bin of each variable.
    """
    model = bundle["model"]
    if bundle["family"] == "lightgbm":
        sv = model.shap_values(X[bundle["features"]])
        contrib = pd.DataFrame(sv.values, columns=bundle["features"], index=X.index)
        base = float(np.ravel(sv.base_values)[0])
        return contrib, base, "log-odds (SHAP)"
    contrib = scorecard_contrib(model, X[bundle["features"]])
    contrib = contrib.reindex(columns=bundle["features"], fill_value=0.0)
    return contrib, 0.0, "puntos perdidos"


def summarize(contrib: pd.DataFrame, top: int = 3) -> pd.DataFrame:
    """Top `top` risk drivers per client: feature code, Spanish label, impact, and one text line."""
    vals = contrib.to_numpy()
    cols = np.array(contrib.columns)
    order = np.argsort(-vals, axis=1)[:, :top]
    out: dict[str, np.ndarray] = {}
    parts = []
    for k in range(top):
        idx = order[:, k]
        v = vals[np.arange(len(vals)), idx]
        code = np.where(v > 0, cols[idx], "")
        label = np.array([FEATURE_LABELS_ES.get(c, c) if c else "" for c in code])
        out[f"driver_{k + 1}"] = code
        out[f"driver_{k + 1}_label"] = label
        out[f"driver_{k + 1}_impact"] = np.round(np.where(v > 0, v, 0.0), 4)
        parts.append([f"{lab} (+{imp:.2f})" if lab else "" for lab, imp in zip(label, v, strict=True)])
    out["explanation"] = np.array(["; ".join(p for p in row if p) for row in zip(*parts, strict=True)])
    return pd.DataFrame(out, index=contrib.index)


def explanations_long(feats: pd.DataFrame, contrib: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """One row per (client, feature): value and contribution. Feeds the client view."""
    n = len(feats)
    num_cols = [c for c in features if pd.api.types.is_numeric_dtype(feats[c])]
    values = feats[features]
    value_num = values[num_cols].reindex(columns=features).to_numpy(dtype=float)
    value_text = values.astype(str).to_numpy()
    long = pd.DataFrame(
        {
            "client_id": np.repeat(feats["client_id"].to_numpy(), len(features)),
            "feature": np.tile(features, n),
            "feature_label": np.tile([FEATURE_LABELS_ES.get(f, f) for f in features], n),
            "value_num": value_num.ravel(),
            "value_text": value_text.ravel(),
            "contribution": contrib[features].to_numpy().ravel(),
        }
    )
    long["rank"] = (
        long.assign(a=long["contribution"].abs())
        .groupby("client_id")["a"]
        .rank(ascending=False, method="first")
        .astype(int)
    )
    return long


def _write_partition(df: pd.DataFrame, root: Path, as_of: date, name: str) -> Path:
    """Hive-style partition (folder as_of_month=...). The month lives in the folder
    name, not inside the file: DuckDB, pandas and Athena add it back as a column."""
    part = root / f"as_of_month={as_of:%Y-%m-01}"
    part.mkdir(parents=True, exist_ok=True)
    path = part / name
    df.drop(columns="as_of_month").to_parquet(path, index=False)
    return path


def run(cfg: MLConfig, as_of: date | None = None, log=print) -> dict:
    t0 = time.perf_counter()
    model_path = cfg.models_dir / "risk_champion.joblib"
    if not model_path.exists():
        raise FileNotFoundError(f"{model_path} not found. Train first: python -m ml train")
    bundle = joblib.load(model_path)
    version = model_version(bundle, model_path)

    con = connect(cfg.gold_dir)
    as_of = as_of or default_as_of(con)
    log(f"Scoring date (as of): {as_of:%Y-%m-%d}  |  model {version}")

    feats = build_features(con, cfg, [as_of], with_target=False)
    if feats.empty:
        raise ValueError(f"No clients with open loans before {as_of}. Is the scoring date inside the data?")
    features = bundle["features"]

    p = bundle["model"].predict_proba(feats[features])[:, 1]
    scale = bundle["score_scale"]
    score = pd_to_score(p, scale["base"], scale["base_odds"], scale["pdo"])
    contrib, base_value, unit = explain(bundle, feats)
    drivers = summarize(contrib)

    scored_at = datetime.now(UTC).isoformat(timespec="seconds")
    scores = pd.concat(
        [
            feats[["client_id"]].assign(as_of_month=pd.Timestamp(as_of)),
            pd.DataFrame(
                {
                    "pd_12m": np.round(p, 6),
                    "score": np.round(score).astype(int),
                    "risk_band": risk_band(p),
                    "early_warning": p >= bundle["threshold"],
                },
                index=feats.index,
            ),
            drivers,
            feats[AUDIT_COLUMNS + CONTEXT_COLUMNS],
        ],
        axis=1,
    )
    scores["pd_rank"] = scores["pd_12m"].rank(ascending=False, method="first").astype(int)
    scores["model_name"] = bundle["name"]
    scores["model_version"] = version
    scores["explanation_unit"] = unit
    scores["scored_at"] = scored_at

    long = explanations_long(feats, contrib, features)
    long.insert(1, "as_of_month", pd.Timestamp(as_of))

    out = cfg.scores_dir
    scores_path = _write_partition(scores, out / "portfolio_scores", as_of, "scores.parquet")
    expl_path = _write_partition(long, out / "client_explanations", as_of, "explanations.parquet")

    bands = scores["risk_band"].value_counts().reindex([b[0] for b in RISK_BANDS], fill_value=0)
    meta = {
        "as_of_month": f"{as_of:%Y-%m-%d}",
        "scored_at": scored_at,
        "model_name": bundle["name"],
        "model_family": bundle["family"],
        "model_version": version,
        "model_run_id": bundle.get("run_id"),
        "model_trained_at": bundle["trained_at"],
        "ml_version": __version__,
        "threshold": bundle["threshold"],
        "explanation_unit": unit,
        "explanation_base_value": base_value,
        "n_clients": len(scores),
        "mean_pd": float(scores["pd_12m"].mean()),
        "expected_defaults": float(scores["pd_12m"].sum()),
        "early_warning_clients": int(scores["early_warning"].sum()),
        "risk_bands": {
            b: {"label": lab, "pd_from": lo, "pd_to": min(hi, 1.0), "clients": int(bands[b])}
            for b, lo, hi, lab in RISK_BANDS
        },
        "files": {
            "scores": scores_path.relative_to(cfg.data_dir).as_posix(),
            "explanations": expl_path.relative_to(cfg.data_dir).as_posix(),
        },
        "columns": {"target_not_available": TARGET},
    }
    runs = out / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    text = json.dumps(meta, indent=2, ensure_ascii=False)
    (runs / f"{as_of:%Y-%m}.json").write_text(text, encoding="utf-8")
    (out / "latest_run.json").write_text(text, encoding="utf-8")

    log(
        f"Scored {len(scores):,} clients: mean PD {meta['mean_pd']:.2%}, "
        f"expected defaults {meta['expected_defaults']:.0f}, early warning {meta['early_warning_clients']:,} "
        f"(PD >= {bundle['threshold']:.3f})"
    )
    log("  Bands: " + "  ".join(f"{b} {n:,}" for b, n in bands.items()))
    log(f"Scores in {out}  ({time.perf_counter() - t0:.0f} s)")
    return meta
