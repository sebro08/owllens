"""Bank account movements (fact_transactions), generated one month at a time.

Spending behaviour carries the risk signal on purpose: in the months before a
client falls into delinquency their income deposits shrink or disappear and
gambling / other-debt payments grow. Some clients who never default also go
through a stress episode, so the signal is useful but not perfect.
"""

from __future__ import annotations

import calendar

import numpy as np
import pandas as pd

from . import catalogs as cat
from .clients import _ascii

CAT_CODES = [c[0] for c in cat.DEBIT_CATEGORIES]
CAT_WEIGHTS = np.array([c[3] for c in cat.DEBIT_CATEGORIES])
CAT_SHARE = np.array([c[4] for c in cat.DEBIT_CATEGORIES])
GAMBLING = CAT_CODES.index("gambling")
DEBT = CAT_CODES.index("debt_payments")
HOUSING = CAT_CODES.index("housing")


def stress_windows(traits: pd.DataFrame, first_enter_client: np.ndarray, rng: np.random.Generator):
    """(start, end) window index of each client's stress episode, or (-1, -1)."""
    n = len(traits)
    start = np.full(n, -10_000)
    end = np.full(n, -10_000)
    has = first_enter_client >= 0
    start[has] = first_enter_client[has] - rng.integers(3, 7, size=has.sum())
    end[has] = first_enter_client[has] + 12
    # False alarms: a few good clients also go through a rough patch.
    fake = ~has & (rng.random(n) < 0.04)
    start[fake] = rng.integers(0, 36, size=fake.sum())
    end[fake] = start[fake] + rng.integers(2, 6, size=fake.sum())
    return start, end


def generate_month(
    t: int,
    month: pd.Timestamp,
    clients: pd.DataFrame,
    traits: pd.DataFrame,
    stress: tuple[np.ndarray, np.ndarray],
    usd_rate: float,
    usd_tx_share: float,
    rng: np.random.Generator,
) -> pd.DataFrame:
    n = len(clients)
    days_in_month = calendar.monthrange(month.year, month.month)[1]
    income = traits["income_crc"].to_numpy()
    vol = traits["income_volatility"].to_numpy()
    self_emp = traits["self_employed"].to_numpy()
    retired = clients["occupation"].to_numpy() == "retired"
    usd_income = clients["income_currency"].to_numpy() == "USD"
    in_stress = (t >= stress[0]) & (t <= stress[1])

    parts = []

    # --- Income credits ---------------------------------------------------
    income_factor = np.where(in_stress, rng.uniform(0.45, 0.85, n), 1.0)
    lost_income = in_stress & (rng.random(n) < 0.25)
    month_income = income * income_factor * np.clip(1 + rng.normal(0, vol), 0.3, 2.0)
    month_income = np.where(lost_income, 0, month_income)

    n_dep = np.where(retired, 1, np.where(self_emp, rng.integers(1, 5, n), 2))
    n_dep = np.where(month_income > 0, n_dep, 0)
    c_idx = np.repeat(np.arange(n), n_dep)
    if len(c_idx):
        k = n_dep[c_idx]
        # split income: equal halves for salaried, random shares for self-employed
        share = np.where(self_emp[c_idx], rng.uniform(0.4, 1.6, len(c_idx)), 1.0)
        share_sum = pd.Series(share).groupby(c_idx).transform("sum").to_numpy()
        amount = month_income[c_idx] * share / share_sum
        pos = _position_within_client(c_idx)
        day = np.where(
            self_emp[c_idx],
            rng.integers(1, days_in_month + 1, len(c_idx)),
            np.where((k == 1) | (pos == 1), days_in_month, 15),
        )
        employer = traits["employer"].to_numpy()[c_idx]
        desc = np.where(
            self_emp[c_idx],
            np.char.add("DEPOSITO ", employer.astype(str)),
            np.char.add("DEP SALARIO ", employer.astype(str)),
        )
        parts.append(
            _frame(
                c_idx,
                day,
                rng.integers(4, 7, len(c_idx)),
                amount,
                desc,
                "income",
                "credit",
                "payroll",
                usd_income[c_idx],
                usd_rate,
                rng,
                clients,
            )
        )

    # Occasional SINPE transfers received (family, friends, sales).
    n_sinpe = rng.poisson(0.8, n)
    c_idx = np.repeat(np.arange(n), n_sinpe)
    if len(c_idx):
        amount = income[c_idx] * 0.03 * rng.lognormal(0, 0.8, len(c_idx))
        desc = np.array([f"SINPE MOVIL DE {nm}" for nm in _random_people(rng, len(c_idx))])
        parts.append(
            _frame(
                c_idx,
                rng.integers(1, days_in_month + 1, len(c_idx)),
                _hours(rng, len(c_idx)),
                amount,
                desc,
                "income",
                "credit",
                "transfer",
                np.zeros(len(c_idx), bool),
                usd_rate,
                rng,
                clients,
            )
        )

    # --- Rent (renters pay it early in the month) ---------------------------
    renter = traits["is_renter"].to_numpy() & (month_income > 0)
    c_idx = np.flatnonzero(renter)
    if len(c_idx):
        rent = income[c_idx] * traits["rent_share"].to_numpy()[c_idx]
        desc = np.array([f"PAGO ALQUILER {nm}" for nm in _random_people(rng, len(c_idx))])
        parts.append(
            _frame(
                c_idx,
                rng.integers(1, 6, len(c_idx)),
                _hours(rng, len(c_idx)),
                rent,
                desc,
                "housing",
                "debit",
                "transfer",
                np.zeros(len(c_idx), bool),
                usd_rate,
                rng,
                clients,
            )
        )

    # --- Everyday debits -----------------------------------------------------
    n_tx = rng.poisson(traits["tx_rate"].to_numpy())
    n_debits = np.clip(n_tx - n_dep - n_sinpe - renter, 5, None)
    c_idx = np.repeat(np.arange(n), n_debits)
    m = len(c_idx)

    w = np.tile(CAT_WEIGHTS, (n, 1))
    stress_mult = np.where(in_stress, 2.5, 1.0)
    w[:, GAMBLING] *= (1 + 40 * traits["gambling_propensity"].to_numpy()) * stress_mult
    w[:, DEBT] *= (1 + 10 * traits["other_debt_propensity"].to_numpy()) * stress_mult
    cw = np.cumsum(w, axis=1)
    cw /= cw[:, -1:]
    u = rng.random(m)
    cat_idx = (u[:, None] > cw[c_idx]).sum(axis=1)

    # Spending shrinks a bit when income is gone (but debt and gambling do not).
    spend_scale = np.where(month_income > 0, 1.0, 0.6)[c_idx]
    amount = CAT_SHARE[cat_idx] * income[c_idx] * rng.lognormal(0, 0.7, m) * spend_scale

    desc, channel = _describe(cat_idx, c_idx, clients, rng)
    is_usd = (channel == "online") & np.isin(cat_idx, [CAT_CODES.index("leisure"), CAT_CODES.index("other")])
    is_usd &= rng.random(m) < min(1.0, usd_tx_share * 6)
    debit = _frame(
        c_idx,
        rng.integers(1, days_in_month + 1, m),
        _hours(rng, m),
        amount,
        desc,
        np.array(CAT_CODES)[cat_idx],
        "debit",
        channel,
        is_usd,
        usd_rate,
        rng,
        clients,
    )
    parts.append(debit)

    df = pd.concat(parts, ignore_index=True)
    ts = (
        pd.Timestamp(month)
        + pd.to_timedelta(df.pop("_day") - 1, unit="D")
        + pd.to_timedelta(df.pop("_hour"), unit="h")
        + pd.to_timedelta(rng.integers(0, 3600, len(df)), unit="s")
    )
    df.insert(1, "transaction_ts", ts)
    df = df.sort_values(["transaction_ts", "client_id"], kind="stable").reset_index(drop=True)
    df.insert(0, "transaction_id", [f"TX{month:%Y%m}{i:07d}" for i in range(1, len(df) + 1)])
    df["transaction_ts"] = df["transaction_ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _frame(c_idx, day, hour, amount_crc, desc, category, tx_type, channel, is_usd, usd_rate, rng, clients):
    amount = np.where(is_usd, amount_crc / usd_rate, amount_crc)
    amount = np.where(is_usd, np.round(amount, 2), np.maximum(np.round(amount, 0), 100))
    m = len(c_idx)
    return pd.DataFrame(
        {
            "client_id": clients["client_id"].to_numpy()[c_idx],
            "amount": amount.astype(float),
            "currency": np.where(is_usd, "USD", "CRC"),
            "transaction_type": tx_type,
            "channel": np.broadcast_to(channel, m),
            "description": desc,
            "category": np.broadcast_to(category, m),
            "_day": day,
            "_hour": hour,
        }
    )


def _describe(cat_idx, c_idx, clients, rng):
    canton = np.array([_ascii(c).upper() for c in clients["canton"].to_numpy()])[c_idx]
    desc = np.empty(len(cat_idx), dtype=object)
    channel = np.empty(len(cat_idx), dtype=object)
    for k, code in enumerate(CAT_CODES):
        rows = np.flatnonzero(cat_idx == k)
        if not len(rows):
            continue
        templates = cat.MERCHANTS[code]
        pick = rng.integers(0, len(templates), len(rows))
        names = _random_people(rng, len(rows))
        for j, (r, p) in enumerate(zip(rows, pick, strict=False)):
            tmpl, ch = templates[p]
            desc[r] = tmpl.replace("{m}", canton[r]).replace("{n}", names[j])
            channel[r] = ch
    return desc, channel


def _random_people(rng, k):
    first = rng.choice(cat.FIRST_NAMES_F + cat.FIRST_NAMES_M, k)
    last = rng.choice(cat.LAST_NAMES, k)
    return [f"{_ascii(f)[0]} {_ascii(ln).upper()}" for f, ln in zip(first, last, strict=False)]


def _hours(rng, k):
    return rng.choice(np.arange(6, 23), k)


def _position_within_client(c_idx):
    return pd.Series(c_idx).groupby(c_idx).cumcount().to_numpy()
