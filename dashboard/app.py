"""OwlLens dashboard: delinquency, scored portfolio and one client's explanation.

Run from the repository root:

    .\\owl dashboard                 (Windows)
    streamlit run dashboard/app.py   (any OS)

It reads two snapshots and nothing else: the gold cubes (dbt) and the batch
scores (python -m ml score). No model runs here.
"""

from __future__ import annotations

import streamlit as st
from core.data import MissingData, as_of_label, load_run
from core.theme import esc, inject_css, sidebar

st.set_page_config(page_title="OwlLens", page_icon=":material/visibility:", layout="wide")
inject_css()

try:
    run = load_run()
    note = (
        f"Scores al <strong>{esc(as_of_label(run['as_of_month']))}</strong> con el modelo "
        f"<strong>{esc(run['model_version'])}</strong>.<br><br>"
        "Datos 100 % sintéticos de una entidad ficticia de Costa Rica. Proyecto educativo, "
        "no es un sistema real de decisión de crédito."
    )
except MissingData:
    note = "Todavía no hay scores. Ejecuta <strong>.\\owl pipeline</strong> y luego <strong>.\\owl score</strong>."

pages = [
    st.Page("views/morosidad.py", title="Morosidad", icon=":material/trending_up:", default=True),
    st.Page("views/cartera.py", title="Cartera con scores", icon=":material/group:"),
    st.Page("views/cliente.py", title="Explicación de un cliente", icon=":material/person_search:"),
]
current = st.navigation(pages, position="hidden")
sidebar(pages, note)
current.run()
