"""View 3: why the model gives one client its probability of default.

For LightGBM the explanation is SHAP: every feature gets a contribution in
log-odds, and

    base value (average client) + sum of contributions = log-odds of this client

so the bars of the waterfall add up exactly to the client's PD. For the
scorecard the explanation is the points lost per variable versus its best bin.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from core.data import MissingData, colones, load_explanations, load_run, load_scores, num, pct
from core.theme import (
    BAND_COLORS,
    INK,
    INK_SOFT,
    RISK_DOWN,
    RISK_UP,
    chart_title,
    esc,
    lede,
    show,
)

try:
    run = load_run()
    scores = load_scores(run["as_of_month"])
    expl = load_explanations(run["as_of_month"])
except MissingData as e:
    st.info(str(e))
    st.stop()

ordered = scores.sort_values("pd_rank")
ids = ordered["client_id"].tolist()
by_id = ordered.set_index("client_id")
default = st.session_state.get("client_id", ids[0])
if default not in by_id.index:
    default = ids[0]


def option_label(cid: str) -> str:
    r = by_id.loc[cid]
    return f"{cid}, banda {r['risk_band']}, probabilidad {pct(r['pd_12m'], 1)}"


cid = st.selectbox(
    "Cliente",
    ids,
    index=ids.index(default),
    format_func=option_label,
    help="Ordenados del más riesgoso al menos riesgoso. Escribe para buscar por código.",
)
st.session_state["client_id"] = cid
c = by_id.loc[cid]
bands = run["risk_bands"]

lede(
    f"{cid} tiene una probabilidad de {pct(c['pd_12m'], 1)} de llegar a 90 días de atraso en los próximos 12 meses.",
    f"Puesto {num(c['pd_rank'])} de {num(len(scores))} en riesgo. Score {c['score']}. Modelo {run['model_version']}.",
)

# ------------------------------------------------------------------ PD ruler
# Each band takes the same width; inside a band the position is linear in PD.
names = list(bands)


def ruler_pos(p: float) -> float:
    for i, b in enumerate(names):
        lo, hi = bands[b]["pd_from"], min(bands[b]["pd_to"], 1.0)
        if p < hi or i == len(names) - 1:
            frac = (min(p, hi) - lo) / (hi - lo)
            return 100 * (i + max(min(frac, 1), 0)) / len(names)
    return 100.0


segs = "".join(
    f'<div class="seg{"" if b == c["risk_band"] else " dim"}" style="background:{BAND_COLORS[b]}"></div>' for b in names
)
labels = "".join(
    f'<div class="{"on" if b == c["risk_band"] else ""}"><b>{b} {esc(bands[b]["label"])}</b><br>'
    f"<span>{pct(bands[b]['pd_from'], 0)}"
    + (f" a {pct(bands[b]['pd_to'], 0)}" if bands[b]["pd_to"] < 1 else " o más")
    + f", {num(bands[b]['clients'])} clientes</span></div>"
    for b in names
)
flag = (
    '<span class="owl-flag">Alerta temprana</span>'
    if c["early_warning"]
    else '<span class="owl-flag ok">Sin alerta</span>'
)
st.html(
    f"""
<div class="owl-ruler" role="img" aria-label="Probabilidad {esc(pct(c["pd_12m"], 1))}, banda {esc(c["risk_band"])}">
  <div class="track">{segs}
    <div class="avg" style="left:{ruler_pos(run["mean_pd"]):.2f}%"></div>
    <div class="marker" style="left:{ruler_pos(c["pd_12m"]):.2f}%"><i></i></div>
  </div>
  <div class="labels">{labels}</div>
  <div class="legend">{flag}&nbsp; El círculo es este cliente; la raya gris, el promedio de la cartera
  ({esc(pct(run["mean_pd"], 1))}). Umbral de alerta: {esc(pct(run["threshold"], 1))}.</div>
</div>
"""
)

ex = expl[expl["client_id"] == cid].copy()
ex = ex.sort_values("rank")
is_shap = run["explanation_unit"].startswith("log-odds")

left, right = st.columns([1.5, 1], gap="medium")

# ------------------------------------------------------------------ waterfall
with left, st.container(border=True):
    TOP = 8
    top = ex.head(TOP)
    rest = ex.iloc[TOP:]["contribution"].sum()
    if is_shap:
        chart_title(
            "Qué sube y qué baja su riesgo",
            "Parte del cliente promedio y suma el efecto de cada variable (SHAP, en log-odds). "
            "Ámbar sube el riesgo, azul lo baja.",
        )
        base = run["explanation_base_value"]
        p_base = 1 / (1 + np.exp(-base))
        labels_ = [*top["feature_label"].tolist(), "Otras variables", "Este cliente"]
        values = [*top["contribution"].tolist(), rest, 0]
        fig = go.Figure(
            go.Waterfall(
                orientation="h",
                y=labels_,
                x=values,
                base=base,  # bars start at the average client, not at zero
                measure=["relative"] * (len(labels_) - 1) + ["total"],
                increasing={"marker": {"color": RISK_UP}},
                decreasing={"marker": {"color": RISK_DOWN}},
                totals={"marker": {"color": INK}},
                connector={"line": {"color": "#c3c9d6", "width": 1}},
                text=[*[f"{v:+.2f}" for v in values[:-1]], f"PD {pct(c['pd_12m'], 1)}"],
                textposition="outside",
                cliponaxis=False,
                hovertemplate="%{y}: %{x:+.3f}<extra></extra>",
            )
        )
        fig.add_vline(x=base, line={"color": INK_SOFT, "width": 1, "dash": "dot"})
        fig.add_annotation(
            x=base,
            y=1,
            yref="paper",
            yanchor="bottom",
            xanchor="left",
            xshift=4,
            text=f"Cliente promedio, PD {pct(p_base, 1)}",
            showarrow=False,
            font={"color": INK_SOFT, "size": 11},
        )
        fig.update_yaxes(autorange="reversed")
        fig.update_xaxes(title_text="Log-odds de incumplimiento (más a la derecha, más riesgo)", title_standoff=26)
        fig.update_layout(margin={"r": 70, "l": 8, "b": 10, "t": 28})
    else:
        chart_title(
            "Dónde pierde puntos en el scorecard",
            "Puntos que el cliente pierde en cada variable frente al mejor tramo posible.",
        )
        d = top[top["contribution"] > 0][::-1]
        fig = go.Figure(
            go.Bar(
                x=d["contribution"],
                y=d["feature_label"],
                orientation="h",
                marker={"color": RISK_UP, "cornerradius": 3},
                text=[num(v, 1) for v in d["contribution"]],
                textposition="outside",
                cliponaxis=False,
            )
        )
        fig.update_xaxes(title_text="Puntos perdidos")
    show(fig, 420, key="waterfall")

# ------------------------------------------------------------------ facts
with right, st.container(border=True):
    chart_title("Perfil del cliente", "Datos a la fecha de scoring.")
    dti = c["debt_to_income"]
    income = c["monthly_income_crc"]
    facts = [
        ("Región", c["region"]),
        ("Edad", f"{num(c['age'])} años"),
        ("Ingreso mensual declarado", colones(income) if pd.notna(income) else "Sin dato"),
        ("Préstamos activos", num(c["n_active_loans"])),
        ("Saldo total", colones(c["total_balance_crc"])),
        ("Cuota mensual total", colones(c["total_installment_crc"])),
        ("Cuota sobre ingreso", pct(dti, 0) if pd.notna(dti) else "Sin dato"),
        ("Días de atraso hoy", num(c["current_dpd"])),
        ("Peor atraso en 12 meses", f"{num(c['max_dpd_12m'])} días"),
    ]
    st.html('<dl class="owl-facts">' + "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in facts) + "</dl>")
    st.html(
        '<p class="owl-chart-note" style="margin-top:1rem">Resumen guardado por el scoring: '
        f"{esc(c['explanation'] or 'ninguna variable sube su riesgo por encima del promedio.')}</p>"
    )

# ------------------------------------------------------------------ table
with st.expander("Todas las variables del modelo para este cliente"):
    t = ex[["feature_label", "value_text", "value_num", "contribution"]].copy()

    def fmt(row) -> str:
        v = row["value_num"]
        if pd.isna(v):
            return "Sin dato" if row["value_text"] in ("nan", "None", "<NA>") else row["value_text"]
        return num(v, 0) if abs(v) >= 100 else num(v, 2)

    t["Valor"] = t.apply(fmt, axis=1)
    t = t.rename(columns={"feature_label": "Variable", "contribution": "Efecto en el riesgo"})
    st.dataframe(
        t[["Variable", "Valor", "Efecto en el riesgo"]],
        hide_index=True,
        column_config={"Efecto en el riesgo": st.column_config.NumberColumn(format="%+.3f")},
    )
    st.caption(
        "Efecto positivo = sube la probabilidad de incumplimiento. Género y región no son variables del modelo; "
        "solo se usan para revisar la equidad (ver docs/ml.md)."
    )

st.caption(
    "La explicación describe lo que hace el modelo, no una causa. Un analista de crédito la usa para revisar "
    f"el caso, no para decidir solo con ella. Unidad: {run['explanation_unit']}."
)
