"""Clients, branches and the hidden behavioural traits that drive risk."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from . import catalogs as cat
from .config import GeneratorConfig


def build_branches() -> pd.DataFrame:
    geo = {c[1]: (c[0], c[2]) for c in cat.CANTONS}
    rows = []
    for i, canton in enumerate(cat.BRANCH_CANTONS, start=1):
        province, region = geo[canton]
        rows.append(
            {
                "branch_id": f"BR{i:03d}",
                "branch_name": f"Sucursal {canton}",
                "canton": canton,
                "province": province,
                "region": region,
            }
        )
    return pd.DataFrame(rows)


def _branch_for_canton(branches: pd.DataFrame) -> dict[str, str]:
    by_canton = dict(zip(branches["canton"], branches["branch_id"], strict=False))
    first_in_province = branches.drop_duplicates("province").set_index("province")["branch_id"]
    mapping = {}
    for province, canton, _region, _w in cat.CANTONS:
        mapping[canton] = by_canton.get(canton, first_in_province[province])
    return mapping


def build_clients(cfg: GeneratorConfig, rng: np.random.Generator, branches: pd.DataFrame):
    """Return (clients, traits).

    clients: the clean client table (noise is added later, in noise.py).
    traits:  hidden per-client behaviour used by the simulation. It is NOT
             written to the bronze layer (only to ground_truth/ for checks).
    """
    n = cfg.n_clients
    ids = np.array([f"C{i:06d}" for i in range(1, n + 1)])

    # --- Geography -------------------------------------------------------
    provinces = list(cat.PROVINCE_WEIGHTS)
    p_w = np.array(list(cat.PROVINCE_WEIGHTS.values()))
    province = rng.choice(provinces, size=n, p=p_w / p_w.sum())
    canton = np.empty(n, dtype=object)
    for prov in provinces:
        rows = [c for c in cat.CANTONS if c[0] == prov]
        w = np.array([r[3] for r in rows])
        mask = province == prov
        canton[mask] = rng.choice([r[1] for r in rows], size=mask.sum(), p=w / w.sum())
    branch_map = _branch_for_canton(branches)
    home_branch = np.array([branch_map[c] for c in canton])

    # --- Demographics ----------------------------------------------------
    gender = rng.choice(["F", "M"], size=n)
    first = np.where(
        gender == "F",
        rng.choice(cat.FIRST_NAMES_F, size=n),
        rng.choice(cat.FIRST_NAMES_M, size=n),
    )
    last1 = rng.choice(cat.LAST_NAMES, size=n)
    last2 = rng.choice(cat.LAST_NAMES, size=n)

    occ_idx = rng.choice(len(cat.OCCUPATIONS), size=n, p=_norm([o[5] for o in cat.OCCUPATIONS]))
    occ = [cat.OCCUPATIONS[i] for i in occ_idx]
    is_retired = np.array([o[0] == "retired" for o in occ])

    ref = cfg.end_month
    age = np.where(
        is_retired,
        rng.integers(60, 82, size=n),
        np.clip(rng.normal(38, 11, size=n).round(), 19, 70),
    ).astype(int)
    birth_offset_days = rng.integers(0, 365, size=n)
    birth_date = [
        date(ref.year - a, 1, 1) + pd.Timedelta(days=int(d)) for a, d in zip(age, birth_offset_days, strict=False)
    ]

    marital = rng.choice(cat.MARITAL_STATUS, size=n, p=cat.MARITAL_WEIGHTS)

    # Employment tenure in years (bounded by working age).
    max_tenure = np.clip(age - 18, 1, 40)
    tenure_years = np.minimum(rng.gamma(2.0, 3.0, size=n), max_tenure)
    tenure_years = np.where(is_retired, 0, tenure_years)
    employment_start = [ref - pd.Timedelta(days=int(t * 365.25)) if t > 0 else None for t in tenure_years]

    # Income: uniform inside the occupation range, a bit higher with tenure.
    lo = np.array([o[2][0] for o in occ])
    hi = np.array([o[2][1] for o in occ])
    base = lo + (hi - lo) * rng.beta(2, 3, size=n)
    income = base * (1 + 0.015 * np.minimum(tenure_years, 20))
    income = np.round(income, -3)

    # ~6% of clients are paid in USD (e.g. remote workers): store as USD.
    income_currency = np.where(rng.random(n) < 0.06, "USD", "CRC")
    income_reported = np.where(income_currency == "USD", np.round(income / cfg.usd_crc_start, 0), income)

    customer_since = [ref - pd.Timedelta(days=int(d)) for d in rng.integers(200, 365 * 15, size=n)]

    phone = np.array(
        [f"{p}{rng.integers(0, 1000):03d}-{rng.integers(0, 10000):04d}" for p in rng.choice(["8", "7", "6"], size=n)]
    )
    email = [
        f"{_ascii(f).lower()}.{_ascii(ln).lower()}{rng.integers(1, 999)}@correo.example"
        for f, ln in zip(first, last1, strict=False)
    ]
    national_id = [f"{rng.integers(1, 8)}-{rng.integers(100, 2000):04d}-{rng.integers(1, 9999):04d}" for _ in range(n)]

    clients = pd.DataFrame(
        {
            "client_id": ids,
            "national_id": national_id,
            "first_name": first,
            "last_name_1": last1,
            "last_name_2": last2,
            "gender": gender,
            "birth_date": [d.isoformat() for d in birth_date],
            "marital_status": marital,
            "occupation": [o[0] for o in occ],
            "employment_sector": [o[1] for o in occ],
            "employment_start_date": [d.isoformat() if d else None for d in employment_start],
            "monthly_income": income_reported.astype(float),
            "income_currency": income_currency,
            "province": province,
            "canton": canton,
            "home_branch_id": home_branch,
            "email": email,
            "phone": phone,
            "customer_since": [d.isoformat() for d in customer_since],
        }
    )

    # --- Hidden behaviour (drives risk and spending) ---------------------
    volatility = np.array([o[3] for o in occ]) * rng.uniform(0.7, 1.3, size=n)
    gambling = rng.beta(0.6, 12, size=n)  # propensity to gamble
    other_debt = rng.beta(1.2, 8, size=n)  # leans on other lenders
    traits = pd.DataFrame(
        {
            "client_id": ids,
            "age": age,
            "income_crc": income,  # true income in colones
            "tenure_years": tenure_years,
            "income_volatility": volatility,
            "self_employed": [o[4] for o in occ],
            "gambling_propensity": gambling,
            "other_debt_propensity": other_debt,
            "employer": [rng.choice(cat.EMPLOYERS[o[1]]) for o in occ],
            "is_renter": rng.random(n) < 0.45,
            "rent_share": rng.uniform(0.15, 0.35, size=n),
            "tx_rate": rng.uniform(cfg.tx_per_month_min, cfg.tx_per_month_max, size=n),
        }
    )
    return clients, traits


def build_client_updates(clients: pd.DataFrame, cfg: GeneratorConfig, rng: np.random.Generator) -> pd.DataFrame:
    """Change log for slowly changing attributes (feeds dim_client SCD type 2).

    About 15% of clients change income, marital status or address during the
    payment history window.
    """
    n = len(clients)
    who = rng.random(n) < 0.15
    rows = []
    window_start = pd.Timestamp(cfg.end_month) - pd.DateOffset(months=cfg.payment_history_months - 1)
    span_days = (pd.Timestamp(cfg.end_month) - window_start).days
    for idx in np.flatnonzero(who):
        c = clients.iloc[idx]
        current = {f: c[f] for f in ("monthly_income", "marital_status", "canton")}
        n_changes = 1 + int(rng.random() < 0.3)
        dates = sorted(window_start + pd.Timedelta(days=int(d)) for d in rng.integers(0, span_days, n_changes))
        for changed_at in dates:
            field = str(rng.choice(list(current), p=[0.5, 0.25, 0.25]))
            old = current[field]
            if field == "monthly_income":
                digits = -3 if c["income_currency"] == "CRC" else 0
                new = float(round(old * rng.uniform(0.85, 1.25), digits))
            elif field == "marital_status":
                new = str(rng.choice([m for m in cat.MARITAL_STATUS if m != old]))
            else:
                options = [x[1] for x in cat.CANTONS if x[0] == c["province"] and x[1] != old]
                new = str(rng.choice(options))
            current[field] = new
            rows.append(
                {
                    "client_id": c["client_id"],
                    "changed_at": changed_at.strftime("%Y-%m-%d %H:%M:%S"),
                    "field_name": field,
                    "old_value": str(old),
                    "new_value": str(new),
                }
            )
    df = pd.DataFrame(rows).sort_values(["changed_at", "client_id"]).reset_index(drop=True)
    df.insert(0, "change_id", [f"CHG{i:07d}" for i in range(1, len(df) + 1)])
    return df


def _norm(w):
    w = np.asarray(w, dtype=float)
    return w / w.sum()


def _ascii(s: str) -> str:
    table = str.maketrans("áéíóúñÁÉÍÓÚÑ", "aeiounAEIOUN")
    return s.translate(table)
