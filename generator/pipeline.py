"""Orchestrates a full generator run and writes the bronze layer."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import __version__
from . import catalogs as cat
from .clients import build_branches, build_client_updates, build_clients
from .config import GeneratorConfig
from .loans import build_loans, build_products, calibrate_and_simulate, make_window
from .noise import noisy_clients, noisy_payments, noisy_transactions
from .transactions import generate_month, stress_windows


def _write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), path, compression="snappy")


def _write_partitioned(df: pd.DataFrame, root: Path, month: pd.Timestamp) -> None:
    """Hive-style partition: root/year=2026/month=5/part-0.parquet."""
    _write(df, root / f"year={month.year}" / f"month={month.month}" / "part-0.parquet")


def run(cfg: GeneratorConfig, data_dir: Path, log=print) -> dict:
    t0 = time.perf_counter()
    bronze = data_dir / "bronze"
    truth = data_dir / "ground_truth"
    for d in (bronze, truth):
        if d.exists():
            shutil.rmtree(d)

    # One independent random stream per component: changing the number of
    # transaction months does not change the clients or the loans.
    ss = np.random.SeedSequence(cfg.seed)
    (s_clients, s_updates, s_loans, s_sim, s_stress, s_noise_c, s_noise_p, s_fx, s_tx) = ss.spawn(9)

    window = make_window(cfg)
    log(f"Window: {window.months[0]:%Y-%m} -> {window.months[-1]:%Y-%m}, observation {cfg.observation_month:%Y-%m}")

    # --- Dimensions ----------------------------------------------------------
    branches = build_branches()
    products = build_products()
    categories = pd.DataFrame(
        [{"category_code": c[0], "category_name_es": c[1], "is_risky": c[2]} for c in cat.CATEGORIES]
    )
    clients, traits = build_clients(cfg, np.random.default_rng(s_clients), branches)
    updates = build_client_updates(clients, cfg, np.random.default_rng(s_updates))
    log(f"Clients: {len(clients):,}  |  client updates: {len(updates):,}")

    # --- Loans and payment history ------------------------------------------
    loans = build_loans(cfg, np.random.default_rng(s_loans), clients, traits, window)
    snaps, info = calibrate_and_simulate(cfg, loans, traits, window, s_sim)
    log(f"Loans: {len(loans):,}  |  payment snapshots: {len(snaps):,}")
    log(
        f"Default rate (90+ DPD within 12m of observation): {info['default_rate']:.2%} "
        f"(target {cfg.target_default_rate:.0%})"
    )

    # Exchange rates: a gentle random walk around the starting rate.
    fx_rng = np.random.default_rng(s_fx)
    fx = cfg.usd_crc_start * np.exp(np.cumsum(fx_rng.normal(0, 0.008, window.n_months)))
    fx_rates = pd.DataFrame(
        {"rate_month": [m.date().isoformat() for m in window.months], "usd_crc_rate": np.round(fx, 2)}
    )

    # --- Write dimensions and loans -----------------------------------------
    _write(branches, bronze / "branches" / "branches.parquet")
    _write(products, bronze / "products" / "products.parquet")
    _write(categories, bronze / "expense_categories" / "expense_categories.parquet")
    clients_raw = noisy_clients(clients, cfg.noise, np.random.default_rng(s_noise_c))
    _write(clients_raw, bronze / "clients" / "clients.parquet")
    _write(updates, bronze / "client_updates" / "client_updates.parquet")
    _write(loans.drop(columns=[c for c in loans.columns if c.startswith("_")]), bronze / "loans" / "loans.parquet")
    _write(fx_rates, bronze / "fx_rates" / "fx_rates.parquet")

    snaps = noisy_payments(snaps, cfg.noise, np.random.default_rng(s_noise_p))
    month_of = pd.to_datetime(snaps["snapshot_month"])
    for month, part in snaps.groupby(month_of, sort=True):
        _write_partitioned(part.reset_index(drop=True), bronze / "monthly_payments", month)

    # --- Transactions, month by month (keeps memory low) ----------------------
    owner = loans["_owner_idx"].to_numpy()
    fe = info["first_enter_idx"]
    first_enter_client = np.full(len(clients), -1)
    has = fe >= 0
    s = pd.Series(fe[has]).groupby(owner[has]).min()
    first_enter_client[s.index.to_numpy()] = s.to_numpy()
    stress = stress_windows(traits, first_enter_client, np.random.default_rng(s_stress))

    n_tx_months = min(cfg.transaction_months, window.n_months)
    tx_seeds = s_tx.spawn(window.n_months)
    tx_total = 0
    for t in range(window.n_months - n_tx_months, window.n_months):
        month = window.months[t]
        rng = np.random.default_rng(tx_seeds[t])
        tx = generate_month(
            t, month, clients, traits, stress, float(fx_rates["usd_crc_rate"].iloc[t]), cfg.usd_tx_share, rng
        )
        tx = noisy_transactions(tx, cfg.noise, rng)
        _write_partitioned(tx, bronze / "transactions", month)
        tx_total += len(tx)
        log(f"  transactions {month:%Y-%m}: {len(tx):,}")

    # --- Ground truth (for validation only, NEVER as a model feature) ---------
    f90 = info["first_90_idx"]
    eligible = info["open_at_obs"] & (info["dpd_before_obs"] < 90)
    target = (f90 >= window.obs_idx) & (f90 < window.obs_idx + 12)
    idx_to_month = lambda a: [window.months[i].date().isoformat() if i >= 0 else None for i in a]  # noqa: E731
    _write(
        pd.DataFrame(
            {
                "loan_id": loans["loan_id"],
                "client_id": loans["client_id"],
                "latent_pd_12m": np.round(info["pd_12m"], 6),
                "first_delinquency_month": idx_to_month(fe),
                "first_90dpd_month": idx_to_month(f90),
                "eligible_at_observation": eligible,
                "default_12m_after_observation": target & eligible,
            }
        ),
        truth / "loan_risk.parquet",
    )
    _write(traits, truth / "client_traits.parquet")

    manifest = {
        "generator_version": __version__,
        "config": cfg.to_dict(),
        "window": {
            "first_month": window.months[0].date().isoformat(),
            "last_month": window.months[-1].date().isoformat(),
            "observation_month": cfg.observation_month.isoformat(),
        },
        "calibration": {
            "intercept": round(float(info["intercept"]), 6),
            "default_rate_12m_after_observation": round(info["default_rate"], 6),
        },
        "row_counts": {
            "branches": len(branches),
            "products": len(products),
            "expense_categories": len(categories),
            "clients": len(clients_raw),
            "client_updates": len(updates),
            "loans": len(loans),
            "monthly_payments": len(snaps),
            "transactions": int(tx_total),
            "fx_rates": len(fx_rates),
        },
    }
    (bronze / "_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"Done in {time.perf_counter() - t0:.1f}s -> {bronze}")
    return manifest
