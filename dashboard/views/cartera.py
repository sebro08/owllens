"""View 2: the whole portfolio scored by the champion model (batch scoring output)."""

from __future__ import annotations

import numpy as np
import plotly.graph_objects as go
import streamlit as st
from core.data import MissingData, as_of_label, colones, load_run, load_scores, num, pct
from core.theme import BAND_COLORS, INK_SOFT, SEQUENTIAL, chart_title, figures, lede, show

try:
    run = load_run()
    scores = load_scores(run["as_of_month"])
except MissingData as e:
    st.info(str(e))
    st.stop()

bands = run["risk_bands"]
band_names = list(bands)


def band_label(b: str) -> str:
    info = bands[b]
    hi = "o más" if info["pd_to"] >= 1 else f"a {pct(info['pd_to'], 0)}"
    return f"{b} {info['label'].lower()} ({pct(info['pd_from'], 0)} {hi})"


SEGMENT_NAMES = {"1": "Bajo", "2": "Medio bajo", "3": "Medio", "4": "Medio alto", "5": "Alto"}


def segment_label(s: str) -> str:
    return SEGMENT_NAMES.get(s.split(" ")[0], "Sin dato")


# --------------------------------------------------------------------- filters
c1, c2, c3, c4 = st.columns([1, 1, 1.4, 0.8], vertical_alignment="bottom")
region = c1.selectbox("Región", ["Todas", *sorted(scores["region"].unique())])
segs = sorted(scores["income_segment"].unique())
segment = c2.selectbox(
    "Segmento de ingreso", ["Todos", *segs], format_func=lambda s: segment_label(s) if s != "Todos" else s
)
chosen = c3.segmented_control(
    "Bandas de riesgo",
    band_names,
    selection_mode="multi",
    default=band_names,
    format_func=lambda b: f"{b}",
    help="A: menos de 2 %, B: 2 a 5 %, C: 5 a 10 %, D: 10 a 20 %, E: 20 % o más de probabilidad de incumplimiento.",
)
only_alert = c4.toggle("Solo alerta temprana", value=False)

view = scores
if region != "Todas":
    view = view[view["region"] == region]
if segment != "Todos":
    view = view[view["income_segment"] == segment]
view = view[view["risk_band"].isin(chosen or band_names)]
if only_alert:
    view = view[view["early_warning"]]

if view.empty:
    st.info("Ningún cliente cumple esos filtros. Quita un filtro o agrega bandas de riesgo.")
    st.stop()

# --------------------------------------------------------------------- headline
n = len(view)
expected = view["pd_12m"].sum()
alerts = int(view["early_warning"].sum())
lede(
    f"El modelo espera {num(expected)} incumplimientos entre {num(n)} clientes en los próximos 12 meses; "
    f"{num(alerts)} están en alerta temprana.",
    f"Scores calculados al {as_of_label(run['as_of_month'])} con el modelo {run['model_version']}. "
    f"Alerta temprana = probabilidad de incumplimiento de {pct(run['threshold'], 1)} o más, el umbral que "
    "minimiza el costo esperado (aprobar a un mal pagador cuesta 5 veces más que rechazar a uno bueno).",
    wide=True,
)
high = view[view["risk_band"].isin(["D", "E"])]
high_share = high["total_balance_crc"].sum() / max(view["total_balance_crc"].sum(), 1)
figures(
    [
        (pct(view["pd_12m"].mean(), 1), "Probabilidad media de incumplimiento", "a 12 meses"),
        (num(view["score"].median()), "Score mediano", "escala 600 = 50 a 1, cada 20 puntos duplica"),
        (colones(view["total_balance_crc"].sum(), short=True), "Saldo de estos clientes", ""),
        (pct(high_share, 1), "Saldo en bandas D y E", ""),
    ]
)

left, right = st.columns([1, 1.15], gap="medium")

# ---------------------------------------------------------- clients per band
with left, st.container(border=True):
    chart_title("Clientes por banda de riesgo", "Bandas fijas de probabilidad: significan lo mismo cada mes.")
    counts = view["risk_band"].value_counts().reindex(band_names, fill_value=0)
    fig = go.Figure(
        go.Bar(
            x=band_names,
            y=counts.to_numpy(),
            marker={"color": [BAND_COLORS[b] for b in band_names], "cornerradius": 3},
            text=[f"{num(v)}" for v in counts],
            textposition="outside",
            cliponaxis=False,
            customdata=[band_label(b) for b in band_names],
            hovertemplate="%{customdata}<br>%{y:,} clientes<extra></extra>",
        )
    )
    fig.update_xaxes(tickvals=band_names, ticktext=[f"{b}<br>{bands[b]['label']}" for b in band_names])
    fig.update_yaxes(showticklabels=False, showgrid=False)
    show(fig, 300, key="bands")

# ---------------------------------------------------------- PD distribution
with right, st.container(border=True):
    chart_title(
        "Distribución de la probabilidad de incumplimiento",
        "La línea punteada es el umbral de alerta temprana. Eje en escala logarítmica.",
    )
    edges = np.geomspace(max(view["pd_12m"].min(), 0.005), max(view["pd_12m"].max(), 0.02), 40)
    hist, _ = np.histogram(view["pd_12m"], bins=edges)
    mids = np.sqrt(edges[:-1] * edges[1:])
    colors = [BAND_COLORS[b] for b in np.array(band_names)[np.searchsorted([0.02, 0.05, 0.10, 0.20], mids, "right")]]
    fig = go.Figure(
        go.Bar(
            x=mids,
            y=hist,
            width=np.diff(edges) * 0.92,
            marker={"color": colors},
            hovertemplate="PD cerca de %{x:.1%}<br>%{y:,} clientes<extra></extra>",
        )
    )
    fig.add_vline(x=run["threshold"], line={"color": INK_SOFT, "width": 1.5, "dash": "dot"})
    fig.add_annotation(
        x=np.log10(run["threshold"]),
        y=1,
        yref="paper",
        text=f"Alerta {pct(run['threshold'], 1)}",
        showarrow=False,
        xanchor="left",
        xshift=4,
        font={"color": INK_SOFT, "size": 12},
    )
    ticks = [t for t in (0.02, 0.05, 0.1, 0.2, 0.3, 0.5) if edges[0] <= t <= edges[-1]]
    fig.update_xaxes(
        type="log",
        tickvals=ticks,
        ticktext=[pct(t, 0) for t in ticks],
        title_text="Probabilidad de incumplimiento a 12 meses",
    )
    fig.update_yaxes(title_text="Clientes")
    show(fig, 300, key="hist")

# ------------------------------------------------------ region x segment heatmap
with st.container(border=True):
    chart_title(
        "Probabilidad media por región y segmento de ingreso",
        "Respeta los filtros de banda y alerta. Pasa el cursor para ver cuántos clientes hay en cada celda.",
    )
    base = scores[scores["risk_band"].isin(chosen or band_names)]
    if only_alert:
        base = base[base["early_warning"]]
    g = base.groupby(["region", "income_segment"]).agg(pd_mean=("pd_12m", "mean"), n=("client_id", "size"))
    g = g.reset_index()
    g.loc[g["n"] < 15, "pd_mean"] = np.nan
    pz = g.pivot(index="region", columns="income_segment", values="pd_mean").reindex(columns=segs)
    pn = g.pivot(index="region", columns="income_segment", values="n").reindex_like(pz).fillna(0)
    fig = go.Figure(
        go.Heatmap(
            z=pz.to_numpy(),
            x=[segment_label(s) for s in pz.columns],
            y=pz.index,
            colorscale=[[i / (len(SEQUENTIAL) - 1), c] for i, c in enumerate(SEQUENTIAL)],
            xgap=2,
            ygap=2,
            customdata=pn.to_numpy(),
            text=[[pct(v, 1) if v == v else "" for v in row] for row in pz.to_numpy()],
            texttemplate="%{text}",
            hovertemplate="%{y}, ingreso %{x}: PD media %{z:.1%}<br>%{customdata:,.0f} clientes<extra></extra>",
            colorbar={"tickformat": ".0%", "thickness": 10, "outlinewidth": 0},
        )
    )
    fig.update_xaxes(showgrid=False, side="top")
    fig.update_yaxes(showgrid=False, autorange="reversed")
    show(fig, 300, key="pd_heat")

# ------------------------------------------------------------------ client list
st.subheader("Clientes ordenados por riesgo")
st.caption("Selecciona una fila y abre la explicación de ese cliente con el enlace de abajo.")
table = view.sort_values("pd_12m", ascending=False)[
    [
        "client_id",
        "risk_band",
        "pd_12m",
        "score",
        "early_warning",
        "driver_1_label",
        "region",
        "n_active_loans",
        "total_balance_crc",
        "current_dpd",
    ]
].reset_index(drop=True)
event = st.dataframe(
    table,
    hide_index=True,
    height=420,
    on_select="rerun",
    selection_mode="single-row",
    key="client_table",
    column_config={
        "client_id": st.column_config.TextColumn("Cliente"),
        "risk_band": st.column_config.TextColumn("Banda", width="small"),
        "pd_12m": st.column_config.ProgressColumn(
            "Prob. incumplimiento", format="percent", min_value=0.0, max_value=float(max(table["pd_12m"].max(), 0.01))
        ),
        "score": st.column_config.NumberColumn("Score", format="%d"),
        "early_warning": st.column_config.CheckboxColumn("Alerta"),
        "driver_1_label": st.column_config.TextColumn("Principal motivo de riesgo", width="large"),
        "region": st.column_config.TextColumn("Región"),
        "n_active_loans": st.column_config.NumberColumn("Préstamos", format="%d"),
        "total_balance_crc": st.column_config.NumberColumn("Saldo (\u20a1)", format="localized"),
        "current_dpd": st.column_config.NumberColumn("Días de atraso", format="%d"),
    },
)
rows = event.selection.rows if event else []
if rows:
    picked = str(table.iloc[rows[0]]["client_id"])
    st.session_state["client_id"] = picked
    st.page_link("views/cliente.py", label=f"Ver la explicación de {picked}", icon=":material/person_search:")

st.download_button(
    "Descargar estos clientes (CSV)",
    view.drop(columns=["gender"]).to_csv(index=False).encode("utf-8"),
    file_name=f"owllens_scores_{run['as_of_month'][:7]}.csv",
    mime="text/csv",
)
