"""Loan products, loans, the hidden risk model and monthly payment snapshots.

How defaults are produced (the "story" behind the data)
-------------------------------------------------------
1. Each loan gets a latent 12-month probability of falling into serious
   delinquency (``pd_12m``). It is a logistic function of things a real bank
   would see: debt-to-income, income level, job tenure, income volatility,
   age, product type, and spending behaviour (gambling, borrowing from other
   lenders), plus random noise the model can never explain.
2. A month-by-month simulation turns that probability into a payment history:
   on-time payments, small delays (1-29 days), missed payments that cure,
   and paths that roll 30 -> 60 -> 90+ days past due and end charged off.
3. The intercept of the logistic function is calibrated automatically so that
   the share of loans that reach 90+ DPD in the 12 months after the
   observation date matches ``target_default_rate``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import catalogs as cat
from .config import GeneratorConfig

# Probability that a loan in delinquency pays everything back next month.
CURE_PROB = {30: 0.35, 60: 0.15}
P_SOFT_MISS = 0.008  # forgets one payment, pays double next month
P_LATE = 0.06  # pays 1-29 days late (still counts as paid)
P_PREPAY = 0.004  # pays the whole loan early
CHARGE_OFF_DPD = 210


def build_products() -> pd.DataFrame:
    rows = []
    for pid, ptype, cur, amt, term, rate in cat.PRODUCTS:
        rows.append(
            {
                "product_id": pid,
                "product_type": ptype,
                "currency": cur,
                "min_amount": float(amt[0]),
                "max_amount": float(amt[1]),
                "min_term_months": term[0],
                "max_term_months": term[1],
                "min_annual_rate": rate[0],
                "max_annual_rate": rate[1],
            }
        )
    return pd.DataFrame(rows)


def annuity_payment(principal, annual_rate, term):
    r = np.asarray(annual_rate) / 12
    return principal * r / (1 - (1 + r) ** (-np.asarray(term)))


def remaining_balance(principal, annual_rate, term, paid):
    r = np.asarray(annual_rate) / 12
    g = 1 + r
    return principal * (g**term - g**paid) / (g**term - 1)


@dataclass
class Window:
    start: pd.Timestamp
    n_months: int
    obs_idx: int

    @property
    def months(self) -> pd.DatetimeIndex:
        return pd.date_range(self.start, periods=self.n_months, freq="MS")


def make_window(cfg: GeneratorConfig) -> Window:
    end = pd.Timestamp(cfg.end_month)
    start = end - pd.DateOffset(months=cfg.payment_history_months - 1)
    obs = pd.Timestamp(cfg.observation_month)
    obs_idx = (obs.year - start.year) * 12 + obs.month - start.month
    if not 0 < obs_idx <= cfg.payment_history_months - 12:
        raise ValueError("observation_month must leave at least 12 months of payment history after it")
    return Window(start=start, n_months=cfg.payment_history_months, obs_idx=obs_idx)


def build_loans(
    cfg: GeneratorConfig,
    rng: np.random.Generator,
    clients: pd.DataFrame,
    traits: pd.DataFrame,
    window: Window,
) -> pd.DataFrame:
    n = len(clients)
    holder = rng.random(n) < cfg.loan_holder_share
    n_loans = np.where(holder, 1 + (rng.random(n) < 0.30) + (rng.random(n) < 0.05), 0)
    owner_idx = np.repeat(np.arange(n), n_loans)
    m = len(owner_idx)

    income = traits["income_crc"].to_numpy()[owner_idx]
    types = list(cat.PRODUCT_TYPE_WEIGHTS)
    tw = np.array(list(cat.PRODUCT_TYPE_WEIGHTS.values()))
    ptype = rng.choice(types, size=m, p=tw / tw.sum())
    # Mortgages need a decent income; otherwise it becomes a personal loan.
    ptype = np.where((ptype == "mortgage") & (income < 900_000), "personal", ptype)

    usd_eligible = np.isin(ptype, ["vehicle", "mortgage"])
    usd = usd_eligible & (rng.random(m) < min(1.0, cfg.usd_loan_share / 0.30))
    currency = np.where(usd, "USD", "CRC")
    prod_lookup = {(p[1], p[2]): p for p in cat.PRODUCTS}
    prods = [prod_lookup[(t, c)] for t, c in zip(ptype, currency, strict=False)]

    amt_lo = np.array([p[3][0] for p in prods], dtype=float)
    amt_hi = np.array([p[3][1] for p in prods], dtype=float)
    term_lo = np.array([p[4][0] for p in prods])
    term_hi = np.array([p[4][1] for p in prods])
    rate_lo = np.array([p[5][0] for p in prods])
    rate_hi = np.array([p[5][1] for p in prods])

    amount = amt_lo + (amt_hi - amt_lo) * rng.beta(1.5, 3.5, size=m)
    term = (rng.integers(term_lo // 12, term_hi // 12 + 1) * 12).astype(int)
    rate = np.round(rate_lo + (rate_hi - rate_lo) * rng.random(m), 4)

    # Affordability: cap the installment at a share of income. A few loans
    # are granted with a very high burden (bad underwriting -> more risk).
    fx = np.where(usd, cfg.usd_crc_start, 1.0)
    cap_share = np.where(rng.random(m) < 0.06, rng.uniform(0.45, 0.65, m), rng.uniform(0.08, 0.35, m))
    inst_crc = annuity_payment(amount * fx, rate, term)
    scale = np.minimum(1.0, cap_share * income / inst_crc)
    amount = amount * scale
    amount = np.where(usd, np.round(amount, 0), np.round(amount, -3))
    amount = np.maximum(amount, np.where(usd, 1_000, 200_000))
    installment = np.round(annuity_payment(amount, rate, term), 2)

    # Disbursement month relative to the window start (can be before it).
    disb_idx = rng.integers(-36, window.n_months - 2, size=m)
    disb_idx = np.maximum(disb_idx, 2 - term)  # still open when the window starts
    disb_day = rng.integers(1, 29, size=m)
    disb_date = [
        (window.start + pd.DateOffset(months=int(k))).replace(day=int(d)).date().isoformat()
        for k, d in zip(disb_idx, disb_day, strict=False)
    ]

    order = np.lexsort((owner_idx, disb_idx))
    loans = (
        pd.DataFrame(
            {
                "client_id": clients["client_id"].to_numpy()[owner_idx],
                "product_id": [p[0] for p in prods],
                "branch_id": clients["home_branch_id"].to_numpy()[owner_idx],
                "disbursement_date": disb_date,
                "principal_amount": amount,
                "currency": currency,
                "term_months": term,
                "annual_interest_rate": rate,
                "monthly_installment": installment,
                # internal helpers (dropped before writing)
                "_owner_idx": owner_idx,
                "_disb_idx": disb_idx,
                "_product_type": ptype,
                "_fx": fx,
            }
        )
        .iloc[order]
        .reset_index(drop=True)
    )
    loans.insert(0, "loan_id", [f"L{i:07d}" for i in range(1, len(loans) + 1)])
    return loans


def risk_score(loans: pd.DataFrame, traits: pd.DataFrame, rng: np.random.Generator) -> np.ndarray:
    """Latent log-odds of default (without intercept) for every loan."""
    t = traits.iloc[loans["_owner_idx"].to_numpy()].reset_index(drop=True)
    inst_crc = loans["monthly_installment"].to_numpy() * loans["_fx"].to_numpy()
    total_inst = pd.Series(inst_crc).groupby(loans["_owner_idx"].to_numpy()).transform("sum").to_numpy()
    dti = total_inst / t["income_crc"].to_numpy()
    product_effect = (
        loans["_product_type"].map({"credit_card": 0.45, "personal": 0.25, "vehicle": 0.0, "mortgage": -0.6}).to_numpy()
    )
    z = (
        2.8 * (np.minimum(dti, 1.5) - 0.30)
        - 0.55 * np.log(t["income_crc"].to_numpy() / 1_000_000)
        - 0.06 * np.minimum(t["tenure_years"].to_numpy(), 15)
        + 3.0 * t["income_volatility"].to_numpy()
        + 9.0 * t["gambling_propensity"].to_numpy()
        + 3.0 * t["other_debt_propensity"].to_numpy()
        + 0.03 * np.maximum(0, 30 - t["age"].to_numpy())
        + product_effect
        + rng.normal(0, 0.6, size=len(loans))  # what no model can see
    )
    return z


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def simulate_payments(
    loans: pd.DataFrame,
    pd_12m: np.ndarray,
    window: Window,
    rng: np.random.Generator,
    record: bool = True,
):
    """Month-by-month payment simulation, vectorised across loans.

    Returns (snapshots DataFrame or None, per-loan info dict).
    """
    m = len(loans)
    disb = loans["_disb_idx"].to_numpy()
    term = loans["term_months"].to_numpy()
    principal = loans["principal_amount"].to_numpy()
    rate = loans["annual_interest_rate"].to_numpy()
    inst = loans["monthly_installment"].to_numpy()
    h_enter = 1 - (1 - pd_12m) ** (1 / 12)

    # Loans disbursed before the window are assumed to be up to date at its start.
    paid_n = np.clip(-disb - 1, 0, None).astype(int)
    dpd = np.zeros(m, dtype=int)
    missed = np.zeros(m, dtype=int)
    soft = np.zeros(m, dtype=bool)
    closed = np.zeros(m, dtype=bool)
    first_enter = np.full(m, -1)
    first_90 = np.full(m, -1)
    max_dpd_at_obs_minus1 = np.zeros(m, dtype=int)
    open_at_obs = np.zeros(m, dtype=bool)

    out = []
    for t in range(window.n_months):
        active = (t > disb) & ~closed
        if t == window.obs_idx:
            open_at_obs = active.copy()
            max_dpd_at_obs_minus1 = dpd.copy()
        u = rng.random(m)
        u2 = rng.random(m)
        u3 = rng.random(m)

        cur = active & (dpd == 0)
        enter = cur & (u < h_enter)
        soft_miss = cur & ~enter & (u < h_enter + P_SOFT_MISS)
        late = cur & ~enter & ~soft_miss & (u < h_enter + P_SOFT_MISS + P_LATE)
        ontime = cur & ~enter & ~soft_miss & ~late
        prepay = ontime & (u3 < P_PREPAY)

        delq = active & (dpd >= 30)
        cure_p = np.where(soft, 1.0, np.where(dpd == 30, CURE_PROB[30], np.where(dpd == 60, CURE_PROB[60], 0.0)))
        cure = delq & (u2 < cure_p)
        worsen = delq & ~cure

        amount_paid = np.zeros(m)
        report_dpd = np.zeros(m, dtype=int)
        balance_before = remaining_balance(principal, rate, term, np.minimum(paid_n, term))

        # on time / late
        pay_regular = ontime | late
        amount_paid[pay_regular] = inst[pay_regular]
        paid_n[pay_regular] += 1
        report_dpd[late] = rng.integers(1, 30, size=late.sum())
        # early payoff
        amount_paid[prepay] = balance_before[prepay]
        paid_n[prepay] = term[prepay]

        # new delinquency
        new_delq = enter | soft_miss
        dpd[new_delq] = 30
        missed[new_delq] = 1
        soft[soft_miss] = True
        soft[enter] = False
        partial = new_delq & (u3 < 0.25)
        amount_paid[partial] = np.round(inst[partial] * rng.uniform(0.2, 0.8, size=partial.sum()), 2)
        first_enter = np.where(enter & (first_enter < 0), t, first_enter)

        # cures: pay all arrears
        amount_paid[cure] = inst[cure] * (missed[cure] + 1)
        paid_n[cure] += missed[cure] + 1
        dpd[cure] = 0
        missed[cure] = 0
        soft[cure] = False

        # rolls forward
        dpd[worsen] += 30
        missed[worsen] += 1
        partial_w = worsen & (u3 < 0.15)
        amount_paid[partial_w] = np.round(inst[partial_w] * rng.uniform(0.1, 0.5, size=partial_w.sum()), 2)
        first_90 = np.where(active & (dpd >= 90) & (first_90 < 0), t, first_90)

        report_dpd = np.where(dpd > 0, dpd, report_dpd)
        paid_n = np.minimum(paid_n, term)
        paid_off = active & (paid_n >= term) & (dpd == 0)
        charged_off = active & (dpd >= CHARGE_OFF_DPD)

        if record:
            idx = np.flatnonzero(active)
            status = np.where(paid_off, "paid_off", np.where(charged_off, "charged_off", "active"))
            balance_after = np.where(paid_off, 0.0, remaining_balance(principal, rate, term, paid_n))
            out.append(
                pd.DataFrame(
                    {
                        "loan_id": loans["loan_id"].to_numpy()[idx],
                        "snapshot_month": window.months[t].date().isoformat(),
                        "installment_due": inst[idx],
                        "amount_paid": np.round(amount_paid[idx], 2),
                        "outstanding_balance": np.round(balance_after[idx], 2),
                        "days_past_due": report_dpd[idx],
                        "loan_status": status[idx],
                        "currency": loans["currency"].to_numpy()[idx],
                    }
                )
            )
        closed |= paid_off | charged_off

    info = {
        "first_enter_idx": first_enter,
        "first_90_idx": first_90,
        "open_at_obs": open_at_obs,
        "dpd_before_obs": max_dpd_at_obs_minus1,
    }
    snaps = pd.concat(out, ignore_index=True) if record else None
    return snaps, info


def default_rate_at_obs(info: dict, window: Window) -> float:
    """Share of loans open at observation (not already 90+) reaching 90+ in the next 12 months."""
    eligible = info["open_at_obs"] & (info["dpd_before_obs"] < 90)
    f90 = info["first_90_idx"]
    hit = (f90 >= window.obs_idx) & (f90 < window.obs_idx + 12)
    return float(hit[eligible].mean())


def calibrate_and_simulate(
    cfg: GeneratorConfig,
    loans: pd.DataFrame,
    traits: pd.DataFrame,
    window: Window,
    seed_seq: np.random.SeedSequence,
):
    """Find the intercept that hits the target default rate, then simulate."""
    score_ss, sim_seed = seed_seq.spawn(2)
    z = risk_score(loans, traits, np.random.default_rng(score_ss))

    b0 = -3.0
    target = cfg.target_default_rate
    for _ in range(8):
        pd_12m = _sigmoid(b0 + z)
        _, info = simulate_payments(loans, pd_12m, window, np.random.default_rng(sim_seed), record=False)
        rate = default_rate_at_obs(info, window)
        if abs(rate - target) < 0.002:
            break
        rate = min(max(rate, 1e-4), 0.99)
        b0 += np.log(target / (1 - target)) - np.log(rate / (1 - rate))

    pd_12m = _sigmoid(b0 + z)
    snaps, info = simulate_payments(loans, pd_12m, window, np.random.default_rng(sim_seed), record=True)
    info["pd_12m"] = pd_12m
    info["intercept"] = b0
    info["default_rate"] = default_rate_at_obs(info, window)
    return snaps, info
