"""Controlled data-quality problems.

Real source systems are messy. These functions inject *known* amounts of
noise so the silver layer (dbt) has real cleaning work to do and data tests
have something to catch. Rates live in ``NoiseConfig``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import NoiseConfig


def _pick(rng: np.random.Generator, n: int, rate: float) -> np.ndarray:
    return rng.random(n) < rate


def add_duplicates(df: pd.DataFrame, rate: float, rng: np.random.Generator, sort_by: list[str]) -> pd.DataFrame:
    dup = df[_pick(rng, len(df), rate)]
    return pd.concat([df, dup], ignore_index=True).sort_values(sort_by, kind="stable").reset_index(drop=True)


def noisy_clients(df: pd.DataFrame, nz: NoiseConfig, rng: np.random.Generator) -> pd.DataFrame:
    df = df.copy()
    n = len(df)

    df.loc[_pick(rng, n, nz.missing_income), "monthly_income"] = np.nan
    df.loc[_pick(rng, n, nz.missing_occupation), "occupation"] = None
    typo = _pick(rng, n, nz.income_typo_outliers)
    df.loc[typo, "monthly_income"] = df.loc[typo, "monthly_income"] * 100

    # Province typed by hand: upper case, no accents, trailing spaces...
    messy = _pick(rng, n, nz.messy_province_text)
    variants = [
        lambda s: s.upper(),
        lambda s: s.lower(),
        lambda s: s.replace("é", "e").replace("ó", "o").upper(),
        lambda s: f" {s} ",
        lambda s: s.replace("é", "e").replace("ó", "o"),
    ]
    choice = rng.integers(0, len(variants), n)
    df.loc[messy, "province"] = [variants[c](p) for p, c in zip(df.loc[messy, "province"], choice[messy], strict=False)]

    # Some birth dates come as DD/MM/YYYY.
    mixed = _pick(rng, n, nz.mixed_date_formats)
    df.loc[mixed, "birth_date"] = pd.to_datetime(df.loc[mixed, "birth_date"]).dt.strftime("%d/%m/%Y")

    # Phone numbers in several formats.
    messy_phone = _pick(rng, n, nz.messy_phone_format)
    fmt = rng.integers(0, 3, n)

    def _fmt(p, f):
        digits = p.replace("-", "")
        return [f"+506 {digits}", f"{digits[:4]} {digits[4:]}", digits][f]

    phones = zip(df.loc[messy_phone, "phone"], fmt[messy_phone], strict=True)
    df.loc[messy_phone, "phone"] = [_fmt(p, f) for p, f in phones]

    return add_duplicates(df, nz.duplicate_rows, rng, ["client_id"])


def noisy_payments(df: pd.DataFrame, nz: NoiseConfig, rng: np.random.Generator) -> pd.DataFrame:
    df = df.copy()
    df.loc[_pick(rng, len(df), nz.missing_amount_paid), "amount_paid"] = np.nan
    return add_duplicates(df, nz.duplicate_rows, rng, ["snapshot_month", "loan_id"])


def noisy_transactions(df: pd.DataFrame, nz: NoiseConfig, rng: np.random.Generator) -> pd.DataFrame:
    df = df.copy()
    n = len(df)
    messy = np.flatnonzero(_pick(rng, n, nz.messy_description))
    kind = rng.integers(0, 4, len(messy))
    desc = df["description"].to_numpy(dtype=object)
    for i, k in zip(messy, kind, strict=False):
        d = desc[i]
        if k == 0:
            desc[i] = d.lower()
        elif k == 1:
            desc[i] = d.replace(" ", "  ", 1) + " "
        elif k == 2:
            desc[i] = d[:22]  # truncated by the card processor
        else:
            desc[i] = d.title()
    df["description"] = desc

    neg = _pick(rng, n, nz.negative_debit_amount) & (df["transaction_type"] == "debit").to_numpy()
    df.loc[neg, "amount"] = -df.loc[neg, "amount"]
    out = _pick(rng, n, nz.amount_outliers)
    df.loc[out, "amount"] = df.loc[out, "amount"] * 50
    return add_duplicates(df, nz.duplicate_rows, rng, ["transaction_ts", "transaction_id"])
