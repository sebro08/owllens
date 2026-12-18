"""MLflow set-up: local SQLite store in <repo>/mlruns, no server needed.

See the runs with:  .\\owl mlflow-ui   (or: mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db)
"""

from __future__ import annotations

import logging
import os
import warnings

from .config import mlflow_artifact_root, mlflow_tracking_uri


def start(experiment: str):
    """Point MLflow at the local store and select (or create) an experiment."""
    os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")  # no git warning when git is not on PATH
    os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")  # 100% local: no usage data sent anywhere
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    logging.getLogger("mlflow").setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", module="mlflow")
    mlflow.set_tracking_uri(mlflow_tracking_uri())
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, artifact_location=f"{mlflow_artifact_root()}/{experiment}")
    mlflow.set_experiment(experiment)
    return mlflow
