"""Smoke tests for the Streamlit dashboard, run headless with AppTest.

Each view is executed against the small scored dataset: no exception, the
headline sentence is rendered, and the client view follows the session state.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest

DASH = Path(__file__).resolve().parents[1] / "dashboard"


@pytest.fixture(autouse=True)
def dashboard_on_path(monkeypatch):
    # "streamlit run dashboard/app.py" puts dashboard/ on sys.path; a single view needs the same.
    monkeypatch.syspath_prepend(str(DASH))


@pytest.fixture
def app_env(scored, monkeypatch):
    cfg, meta = scored
    monkeypatch.setenv("OWL_DATA_DIR", cfg.data_dir.as_posix())
    import streamlit as st

    st.cache_data.clear()  # the cache is per process: never show another test's data
    return meta


def _run(view: str, state: dict | None = None) -> AppTest:
    at = AppTest.from_file(str(DASH / "views" / view), default_timeout=60)
    for k, v in (state or {}).items():
        at.session_state[k] = v
    return at.run()


def _text(at: AppTest) -> str:
    return " ".join(str(h.proto.body) for h in at.get("html"))


def test_morosidad_view(app_env):
    at = _run("morosidad.py")
    assert not at.exception
    assert "La morosidad de 90 días o más" in _text(at)
    at.selectbox[0].select("vehicle").run()  # drill to one product
    assert not at.exception


def test_cartera_view(app_env):
    at = _run("cartera.py")
    assert not at.exception
    assert f"entre {app_env['n_clients']:,}".replace(",", ".") in _text(at)
    at.toggle[0].set_value(True).run()  # only early-warning clients
    assert not at.exception


def test_cliente_view_follows_selection(app_env, scored):
    import pandas as pd

    cfg, meta = scored
    scores = pd.read_parquet(cfg.data_dir / meta["files"]["scores"])
    cid = scores.sort_values("pd_12m").iloc[0]["client_id"]  # the safest client
    at = _run("cliente.py", {"client_id": cid})
    assert not at.exception
    assert at.selectbox[0].value == cid
    assert f"{cid} tiene una probabilidad" in _text(at)


def test_missing_scores_show_instructions(tmp_path, monkeypatch):
    monkeypatch.setenv("OWL_DATA_DIR", tmp_path.as_posix())
    import streamlit as st

    st.cache_data.clear()
    at = _run("cartera.py")
    assert not at.exception
    assert "owl score" in at.info[0].value
