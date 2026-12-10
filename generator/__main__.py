"""Command line entry point: ``python -m generator --help``."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from .config import GeneratorConfig
from .pipeline import run


def main(argv: list[str] | None = None) -> None:
    defaults = GeneratorConfig()
    p = argparse.ArgumentParser(
        prog="python -m generator",
        description="Generate the OwlLens synthetic dataset into <data-dir>/bronze as Parquet.",
    )
    p.add_argument("--data-dir", type=Path, default=Path("data"), help="output root (default: data)")
    p.add_argument("--seed", type=int, default=defaults.seed, help="random seed (default: 42)")
    p.add_argument("--clients", type=int, default=defaults.n_clients, help="number of clients (default: 10000)")
    p.add_argument(
        "--tx-months", type=int, default=defaults.transaction_months, help="months of bank movements (default: 24)"
    )
    p.add_argument(
        "--default-rate",
        type=float,
        default=defaults.target_default_rate,
        help="target 12-month default rate (default: 0.07)",
    )
    args = p.parse_args(argv)

    cfg = replace(
        defaults,
        seed=args.seed,
        n_clients=args.clients,
        transaction_months=args.tx_months,
        target_default_rate=args.default_rate,
    )
    run(cfg, args.data_dir)


if __name__ == "__main__":
    main()
