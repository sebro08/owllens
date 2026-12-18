"""Command line entry point: ``python -m ml --help``.

python -m ml features   # gold -> data/ml/features.parquet
python -m ml classify   # transaction classifier (TF-IDF + logistic regression)
python -m ml train      # credit risk: scorecard vs LightGBM, SHAP, fairness
python -m ml all        # the three, in order
"""

from __future__ import annotations

import argparse
import time
from dataclasses import replace
from pathlib import Path

from . import features, risk_model, tx_classifier
from .config import MLConfig


def main(argv: list[str] | None = None) -> None:
    defaults = MLConfig()
    p = argparse.ArgumentParser(prog="python -m ml", description="OwlLens ML: features, classifier and risk model.")
    p.add_argument("step", choices=["features", "classify", "train", "all"], nargs="?", default="all")
    p.add_argument("--data-dir", type=Path, default=defaults.data_dir, help="data root (default: OWL_DATA_DIR or data)")
    p.add_argument("--seed", type=int, default=defaults.seed)
    p.add_argument(
        "--cost-fn",
        type=float,
        default=defaults.cost_false_negative,
        help="cost of approving a client who defaults (default: 5)",
    )
    p.add_argument(
        "--cost-fp",
        type=float,
        default=defaults.cost_false_positive,
        help="cost of rejecting a client who would have paid (default: 1)",
    )
    args = p.parse_args(argv)
    cfg = replace(
        defaults,
        data_dir=args.data_dir,
        seed=args.seed,
        cost_false_negative=args.cost_fn,
        cost_false_positive=args.cost_fp,
    )

    t0 = time.perf_counter()
    if args.step in ("features", "all"):
        print("== Features ==")
        features.run(cfg)
    if args.step in ("classify", "all"):
        print("== Transaction classifier ==")
        tx_classifier.run(cfg)
    if args.step in ("train", "all"):
        print("== Credit risk model ==")
        risk_model.run(cfg)
    print(f"Done in {time.perf_counter() - t0:.0f} s. See the runs with: .\\owl mlflow-ui")


if __name__ == "__main__":
    main()
