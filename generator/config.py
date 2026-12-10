"""Configuration for the OwlLens synthetic data generator.

All knobs live here so a run is fully described by (config + seed).
Two runs with the same config produce byte-identical Parquet files.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date


@dataclass(frozen=True)
class GeneratorConfig:
    # --- Reproducibility -------------------------------------------------
    seed: int = 42

    # --- Volume ----------------------------------------------------------
    n_clients: int = 10_000
    # Share of clients that hold at least one loan with the bank.
    loan_holder_share: float = 0.85
    # Bank-account movements per client and month (uniform range per client).
    tx_per_month_min: int = 20
    tx_per_month_max: int = 40

    # --- Time windows ----------------------------------------------------
    # Last closed month of data (inclusive). Everything is monthly-grained.
    end_month: date = date(2026, 11, 1)
    # Months of monthly payment snapshots (fact_monthly_payments).
    payment_history_months: int = 36
    # Months of bank movements (fact_transactions), ending at end_month.
    transaction_months: int = 24
    # Observation date used for the ML target definition:
    # default = 90+ days past due within the 12 months after this date.
    observation_month: date = date(2025, 12, 1)

    # --- Risk ------------------------------------------------------------
    # Target share of loans (active at observation_month) that reach 90+ DPD
    # within the next 12 months. The generator calibrates itself to hit it.
    target_default_rate: float = 0.07

    # --- Money -----------------------------------------------------------
    # Initial USD -> CRC exchange rate (it then follows a small random walk).
    usd_crc_start: float = 505.0
    # Share of loans in USD (only vehicle and mortgage products).
    usd_loan_share: float = 0.18
    # Share of card purchases made in USD (online shopping, travel...).
    usd_tx_share: float = 0.04

    # --- Data quality noise (so the silver layer has work to do) -------------
    noise: NoiseConfig = field(default_factory=lambda: NoiseConfig())

    def to_dict(self) -> dict:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, date):
                d[k] = v.isoformat()
        return d


@dataclass(frozen=True)
class NoiseConfig:
    duplicate_rows: float = 0.004  # exact duplicate records
    missing_income: float = 0.02  # clients without monthly_income
    missing_occupation: float = 0.015
    income_typo_outliers: float = 0.002  # income x100 (extra zeros typed)
    messy_province_text: float = 0.06  # "SAN JOSE", "san josé ", ...
    mixed_date_formats: float = 0.05  # "12/05/1990" instead of ISO
    messy_phone_format: float = 0.20  # "8888 8888", "+506 88888888"...
    missing_amount_paid: float = 0.004  # payments with null amount_paid
    messy_description: float = 0.06  # casing / whitespace / truncation
    negative_debit_amount: float = 0.002  # wrong sign convention
    amount_outliers: float = 0.0005  # absurdly large movements
