"""Read-only access to the files the dashboard shows.

The dashboard never computes models or touches the warehouse: it reads the
gold cubes (dbt, week 2) and the batch scores (ml score, week 4). That keeps
it fast, and it is the same contract a public deployment or a React front end
would use: a snapshot of files, no live database.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st

REPO_DIR = Path(__file__).resolve().parents[2]

MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]  # fmt: skip


def data_dir() -> Path:
    """Same convention as dbt and the ML code: OWL_DATA_DIR, else <repo>/data."""
    return Path(os.environ.get("OWL_DATA_DIR", REPO_DIR / "data"))


class MissingData(Exception):
    """A file the view needs does not exist yet; the message says how to create it."""


def _require(path: Path, how: str) -> Path:
    if not path.exists():
        raise MissingData(f"No se encontró {path.as_posix()}. {how}")
    return path


@st.cache_data(show_spinner=False)
def load_cube(name: str) -> pd.DataFrame:
    path = _require(data_dir() / "gold" / f"{name}.parquet", "Genera la capa gold con: .\\owl pipeline")
    df = pd.read_parquet(path)
    for col in ("snapshot_month", "cohort_month"):
        if col in df:
            df[col] = pd.to_datetime(df[col])
    return df


@st.cache_data(show_spinner=False)
def load_run() -> dict:
    path = _require(data_dir() / "scores" / "latest_run.json", "Calcula los scores con: .\\owl score")
    return json.loads(path.read_text(encoding="utf-8"))


@st.cache_data(show_spinner=False)
def load_scores(as_of: str) -> pd.DataFrame:
    part = data_dir() / "scores" / "portfolio_scores" / f"as_of_month={as_of}"
    df = pd.read_parquet(_require(part / "scores.parquet", "Calcula los scores con: .\\owl score"))
    df["as_of_month"] = pd.Timestamp(as_of)
    return df


@st.cache_data(show_spinner=False)
def load_explanations(as_of: str) -> pd.DataFrame:
    part = data_dir() / "scores" / "client_explanations" / f"as_of_month={as_of}"
    return pd.read_parquet(_require(part / "explanations.parquet", "Calcula los scores con: .\\owl score"))


# ------------------------------------------------------------------ formatting (es-CR)


def num(x: float, decimals: int = 0) -> str:
    """10.000 / 0,78: dot for thousands and comma for decimals, as in Costa Rica."""
    s = f"{x:,.{decimals}f}"
    return s.replace(",", "\u2009").replace(".", ",").replace("\u2009", ".")


def pct(x: float, decimals: int = 1) -> str:
    return f"{num(100 * x, decimals)} %"


def colones(x: float, short: bool = False) -> str:
    """Compact amounts: 36.529 millones -> 36,5 mil millones (short: 36,5 mil M)."""
    if abs(x) >= 1e9:
        return f"\u20a1{num(x / 1e9, 1)} {'mil M' if short else 'mil millones'}"
    if abs(x) >= 1e6:
        return f"\u20a1{num(x / 1e6, 1)} {'M' if short else 'millones'}"
    return f"\u20a1{num(x, 0)}"


def month_name(ts: pd.Timestamp, year: bool = True) -> str:
    ts = pd.Timestamp(ts)
    return f"{MONTHS_ES[ts.month - 1]} {ts.year}" if year else MONTHS_ES[ts.month - 1]


def as_of_label(ts) -> str:
    """2026-12-01 -> '1 de diciembre de 2026'."""
    ts = pd.Timestamp(ts)
    return f"{ts.day} de {MONTHS_ES[ts.month - 1]} de {ts.year}"


def short_month(ts: pd.Timestamp) -> str:
    ts = pd.Timestamp(ts)
    return f"{MONTHS_ES[ts.month - 1][:3]} {ts.year}"
