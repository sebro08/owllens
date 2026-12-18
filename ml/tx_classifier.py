"""ML phase 1: classify a bank movement into a spending category from its text.

Input: the description ("SUPER EL TREBOL HEREDIA", "SINPE MOVIL A M ROJAS").
Output: category_code (food, transport, gambling, ...).

Labels come from the generator (in a real bank: from a merchant catalogue or
from people tagging movements). Model: TF-IDF over character n-grams plus
words, then a multinomial logistic regression -- a strong, fast baseline for
short, noisy text (typos, truncation, upper case).

Two test sets, because they answer different questions:
- temporal: the last months, never seen in training. "Does it keep working
  next month?" Same merchants, so the score is very high.
- unseen merchants: a second, diagnostic model is trained with ~20% of the
  merchants hidden and tested only on them. "What happens with a shop the
  model has never seen?" With this synthetic data the answer is: badly. The
  model learns a merchant catalogue, not the meaning of words (see docs/ml.md).
Metric: macro-F1 (the average F1 of every class), so small classes such as
gambling count as much as food.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.pipeline import FeatureUnion, Pipeline

from . import plots
from .config import MLConfig
from .data import connect
from .tracking import start


def normalize(text: str) -> str:
    """Upper case, no accents, single spaces: 'Súper  el Trébol ' -> 'SUPER EL TREBOL'."""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", t).strip().upper()


def merchant_key(text: str) -> str:
    """First two words identify the merchant / template ('SUPER EL', 'SINPE MOVIL')."""
    return " ".join(normalize(text).split()[:2])


def build_pipeline(seed: int) -> Pipeline:
    features = FeatureUnion(
        [
            # Character n-grams survive typos and truncation ("SUPERMERC", "SUPER MERCADO").
            ("chars", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=3, sublinear_tf=True)),
            ("words", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
        ]
    )
    clf = LogisticRegression(C=5.0, max_iter=1000, random_state=seed)
    return Pipeline([("tfidf", features), ("clf", clf)])


def load(cfg: MLConfig) -> pd.DataFrame:
    con = connect(cfg.gold_dir)
    months = [
        r[0]
        for r in con.execute(
            "select distinct date_trunc('month', transaction_ts) m from fact_transactions order by 1"
        ).fetchall()
    ]
    cutoff = months[-cfg.clf_test_months]
    df = con.execute(
        f"""
        -- Filter first, then sample (USING SAMPLE applies to the FROM it is attached to).
        (select * from (select description, category_code, false as is_test_period from fact_transactions
                        where transaction_ts < $cutoff)
         using sample {cfg.clf_train_rows} rows (reservoir, {cfg.seed}))
        union all
        (select * from (select description, category_code, true as is_test_period from fact_transactions
                        where transaction_ts >= $cutoff)
         using sample {cfg.clf_test_rows} rows (reservoir, {cfg.seed}))
        """,
        {"cutoff": cutoff},
    ).df()
    df["text"] = df["description"].map(normalize)
    df["merchant"] = df["description"].map(merchant_key)
    return df


def unseen_merchants(df: pd.DataFrame, share: float = 0.2) -> set[str]:
    """Hide ~20% of the merchants of every category that has at least 3 of them,
    so no category disappears completely from training."""
    hidden = set()
    for _, g in df.groupby("category_code"):
        keys = sorted(g["merchant"].unique())
        if len(keys) < 3:
            continue
        for k in keys:
            if int(hashlib.md5(k.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < share:
                hidden.add(k)
    return hidden


def run(cfg: MLConfig, log=print) -> dict:
    t0 = time.perf_counter()
    df = load(cfg)
    hidden = unseen_merchants(df)
    is_hidden = df["merchant"].isin(hidden)
    train = df[~df["is_test_period"]]
    test_time = df[df["is_test_period"]]
    log(
        f"Movements: train {len(train):,} | temporal test {len(test_time):,} | "
        f"{len(hidden)} merchants hidden for the unseen-merchant check"
    )

    reports = cfg.reports_dir
    reports.mkdir(parents=True, exist_ok=True)
    cfg.models_dir.mkdir(parents=True, exist_ok=True)
    mlflow = start(cfg.mlflow_experiment_clf)
    labels = sorted(df["category_code"].unique())

    with mlflow.start_run(run_name=f"tfidf-logreg-{datetime.now():%Y%m%d-%H%M%S}") as run_:
        # 1) The production model: every merchant, older months -> newest months.
        model = build_pipeline(cfg.seed)
        model.fit(train["text"], train["category_code"])
        # 2) A diagnostic copy trained WITHOUT the hidden merchants, tested only on them.
        diag = build_pipeline(cfg.seed)
        diag.fit(train.loc[~is_hidden, "text"], train.loc[~is_hidden, "category_code"])
        test_unseen = df[is_hidden]

        results = {}
        for name, mdl, part in [("temporal", model, test_time), ("unseen_merchants", diag, test_unseen)]:
            pred = mdl.predict(part["text"])
            results[name] = {
                "macro_f1": f1_score(part["category_code"], pred, average="macro", labels=labels, zero_division=0),
                "accuracy": float((pred == part["category_code"]).mean()),
                "n": len(part),
            }
            report = classification_report(
                part["category_code"], pred, labels=labels, zero_division=0, output_dict=True
            )
            pd.DataFrame(report).T.to_csv(reports / f"tx_classifier_report_{name}.csv")
            cm = confusion_matrix(part["category_code"], pred, labels=labels)
            plots.confusion_plot(
                cm,
                labels,
                reports / f"tx_classifier_confusion_{name}.png",
                f"Transaction classifier ({name.replace('_', ' ')})",
            )
            log(f"  {name:<17} macro-F1 {results[name]['macro_f1']:.3f}  accuracy {results[name]['accuracy']:.3f}")

        # Examples the model gets wrong on unseen merchants: the most useful thing to read.
        pred = diag.predict(test_unseen["text"])
        proba = diag.predict_proba(test_unseen["text"]).max(axis=1)
        errors = (
            test_unseen.assign(predicted=pred, confidence=np.round(proba, 3))
            .loc[
                lambda d: d["predicted"] != d["category_code"],
                ["description", "category_code", "predicted", "confidence"],
            ]
            .drop_duplicates("description")
            .head(40)
        )
        errors.to_csv(reports / "tx_classifier_errors.csv", index=False)

        params = {
            "vectorizer": "char_wb(2,4) + word(1,2) tf-idf",
            "C": 5.0,
            "train_rows": len(train),
            "hidden_merchants": len(hidden),
            "test_months": cfg.clf_test_months,
        }
        mlflow.log_params(params)
        for name, r in results.items():
            mlflow.log_metrics({f"{name}_macro_f1": r["macro_f1"], f"{name}_accuracy": r["accuracy"]})
        for p in reports.glob("tx_classifier_*"):
            mlflow.log_artifact(str(p), artifact_path="reports")

        joblib.dump(
            {"model": model, "labels": labels, "run_id": run_.info.run_id}, cfg.models_dir / "tx_classifier.joblib"
        )
        summary = {"run_id": run_.info.run_id, "results": results, "params": params}
        (reports / "tx_classifier_summary.json").write_text(json.dumps(summary, indent=2))

    log(f"Classifier saved to {cfg.models_dir / 'tx_classifier.joblib'} ({time.perf_counter() - t0:.0f} s)")
    return summary


def predict(texts: list[str] | pd.Series, cfg: MLConfig | None = None) -> np.ndarray:
    """Classify new movements with the saved model (what production would do)."""
    cfg = cfg or MLConfig()
    bundle = joblib.load(cfg.models_dir / "tx_classifier.joblib")
    return bundle["model"].predict(pd.Series(texts).map(normalize))
