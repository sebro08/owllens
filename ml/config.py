"""Settings for the ML stage. A run is fully described by (data + this config)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[1]


def default_data_dir() -> Path:
    """Same convention as dbt: OWL_DATA_DIR if set, otherwise <repo>/data."""
    return Path(os.environ.get("OWL_DATA_DIR", REPO_DIR / "data"))


@dataclass(frozen=True)
class MLConfig:
    data_dir: Path = field(default_factory=default_data_dir)
    seed: int = 42

    # --- Target definition ------------------------------------------------
    # default_12m = any loan the client holds at the observation date reaches
    # 90+ days past due within the following `horizon_months` months.
    horizon_months: int = 12
    default_dpd: int = 90

    # --- Features ---------------------------------------------------------
    # Months of bank movements and payment history looked at before each
    # observation date. Nothing on or after the observation date is used.
    tx_lookback_months: int = 6
    payment_lookback_months: int = 12

    # --- Cost matrix used to pick the decision threshold ----------------------
    # Approving a client who then defaults costs much more (lost principal)
    # than rejecting a good client (lost interest margin).
    cost_false_negative: float = 5.0  # approve a future defaulter
    cost_false_positive: float = 1.0  # reject a client who would have paid

    # --- Scorecard scaling (industry convention) ------------------------------
    # 600 points = odds of 50 good : 1 bad; every 20 points the odds double.
    score_base: float = 600.0
    score_base_odds: float = 50.0
    score_pdo: float = 20.0

    # --- Transaction classifier ------------------------------------------------
    # Months held out at the end for the test set, and sample sizes so the
    # classifier trains in seconds on a laptop.
    clf_test_months: int = 2
    clf_train_rows: int = 300_000
    clf_test_rows: int = 100_000

    # --- Tracking ---------------------------------------------------------------
    mlflow_experiment_risk: str = "owllens-credit-risk"
    mlflow_experiment_clf: str = "owllens-transaction-classifier"

    @property
    def gold_dir(self) -> Path:
        return self.data_dir / "gold"

    @property
    def ml_dir(self) -> Path:
        return self.data_dir / "ml"

    @property
    def models_dir(self) -> Path:
        return self.ml_dir / "models"

    @property
    def reports_dir(self) -> Path:
        return self.ml_dir / "reports"

    @property
    def scores_dir(self) -> Path:
        """Batch scoring output (week 4): read by the dashboard."""
        return self.data_dir / "scores"

    @property
    def features_path(self) -> Path:
        return self.ml_dir / "features.parquet"


def mlflow_tracking_uri() -> str:
    """Local MLflow store: a SQLite file in <repo>/mlruns (no server needed).

    Override with the standard MLFLOW_TRACKING_URI variable.
    """
    uri = os.environ.get("MLFLOW_TRACKING_URI") or f"sqlite:///{(REPO_DIR / 'mlruns' / 'mlflow.db').as_posix()}"
    if uri.startswith("sqlite:///"):
        # SQLite creates the file but not its folder.
        Path(uri.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return uri


def mlflow_artifact_root() -> str:
    root = Path(os.environ.get("OWL_MLFLOW_ARTIFACTS", REPO_DIR / "mlruns" / "artifacts"))
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve().as_uri()
