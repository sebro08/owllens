"""OwlLens end-to-end pipeline: synthetic data -> bronze -> silver -> gold -> ML.

Each task is a shell command, the same one you would type by hand, so the DAG
is easy to read and to debug. dbt runs one layer at a time: if silver fails its
tests, gold is not built and the failed task shows exactly where it broke.

After gold, the ML stage builds the feature table, trains the transaction
classifier and the credit risk model (both tracked in MLflow). The last task
scores the whole portfolio with the champion model (week 4); the dashboard
reads that output.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Param

REPO = os.environ.get("OWL_REPO_DIR", "/opt/owllens")
DATA = os.environ.get("OWL_DATA_DIR", f"{REPO}/data")
VENV = os.environ.get("OWL_VENV", "/opt/owl-venv")

PY = f"{VENV}/bin/python"
DBT = f"{VENV}/bin/dbt"
# Every dbt call runs from the dbt folder with the project's own profiles.yml.
DBT_CMD = f"cd {REPO}/dbt && {DBT} --no-use-colors"
DBT_ARGS = "--profiles-dir ."
# MLflow store for runs made inside the container. It is kept apart from the
# one on Windows (mlruns/mlflow.db) because MLflow stores absolute artifact
# paths, and /opt/owllens/... does not exist on Windows (nor C:/... in Linux).
MLRUNS = f"{REPO}/mlruns/airflow"
ENV = {
    "OWL_DATA_DIR": DATA,
    "PATH": f"{VENV}/bin:/usr/local/bin:/usr/bin:/bin",
    "MLFLOW_TRACKING_URI": f"sqlite:///{MLRUNS}/mlflow.db",
    "OWL_MLFLOW_ARTIFACTS": f"{MLRUNS}/artifacts",
}

with DAG(
    dag_id="owllens_pipeline",
    description="Synthetic credit data -> dbt silver and gold -> ML models -> batch scoring of the portfolio",
    start_date=datetime(2026, 1, 1),
    schedule=None,  # manual trigger: the data is synthetic, there is nothing new to wait for
    catchup=False,
    max_active_runs=1,  # DuckDB allows a single writer at a time
    default_args={"retries": 1, "retry_delay": timedelta(minutes=1)},
    params={
        "clients": Param(10_000, type="integer", minimum=100, description="Number of synthetic clients"),
        "seed": Param(42, type="integer", description="Random seed (same seed = same data)"),
    },
    tags=["owllens"],
) as dag:
    generate_bronze = BashOperator(
        task_id="generate_bronze",
        bash_command=(
            f"cd {REPO} && {PY} -m generator --data-dir {DATA} "
            "--clients {{ params.clients }} --seed {{ params.seed }}"
        ),
        env=ENV,
    )

    prepare_folders = BashOperator(
        task_id="prepare_folders",
        bash_command=f"mkdir -p {DATA}/warehouse {DATA}/gold",
        env=ENV,
    )

    dbt_seed = BashOperator(
        task_id="dbt_seed",
        bash_command=f"{DBT_CMD} seed {DBT_ARGS}",
        env=ENV,
    )

    # "dbt build" = run the models and their tests, in dependency order.
    dbt_build_silver = BashOperator(
        task_id="dbt_build_silver",
        bash_command=f"{DBT_CMD} build {DBT_ARGS} --select silver",
        env=ENV,
    )

    dbt_build_gold = BashOperator(
        task_id="dbt_build_gold",
        bash_command=f"{DBT_CMD} build {DBT_ARGS} --select gold",
        env=ENV,
    )

    dbt_docs = BashOperator(
        task_id="dbt_docs_generate",
        bash_command=f"{DBT_CMD} docs generate {DBT_ARGS}",
        env=ENV,
    )

    # ML reads only the gold Parquet files (read-only), so these tasks can run
    # in parallel with the dbt docs.
    ml_features = BashOperator(
        task_id="ml_features",
        bash_command=f"cd {REPO} && {PY} -m ml features",
        env=ENV,
    )

    ml_classify = BashOperator(
        task_id="ml_transaction_classifier",
        bash_command=f"cd {REPO} && {PY} -m ml classify",
        env=ENV,
    )

    ml_train = BashOperator(
        task_id="ml_train_risk_model",
        bash_command=f"cd {REPO} && {PY} -m ml train",
        env=ENV,
    )

    # Batch scoring: every client with an open loan gets PD, score, risk band and
    # its top risk drivers, written to data/scores (Parquet + run metadata).
    ml_score = BashOperator(
        task_id="ml_batch_scoring",
        bash_command=f"cd {REPO} && {PY} -m ml score",
        env=ENV,
    )

    generate_bronze >> prepare_folders >> dbt_seed >> dbt_build_silver >> dbt_build_gold
    dbt_build_gold >> [dbt_docs, ml_features, ml_classify]
    ml_features >> ml_train >> ml_score
