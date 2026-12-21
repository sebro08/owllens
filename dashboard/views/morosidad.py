"""View 1: portfolio delinquency, read from the OLAP cubes built by dbt.

Every chart is a slice of a cube: the filters choose which grouping set to
read (for example product = 'vehicle', segment = 'Total', region = 'Total'),
so nothing is re-aggregated here. That is the point of CUBE / ROLLUP /
GROUPING SETS: the totals at every level are precomputed and consistent.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from core.data import MissingData, colones, load_cube, month_name, num, pct, short_month
from core.theme import (
    INK_SOFT,
    MONTHS_SHORT,
    PRODUCT_LABELS,
    SEQUENTIAL,
    SEVERITY_COLORS,
    chart_title,
    figures,
    lede,
    show,
    spanish_months,
)

try:
    cube = load_cube("cube_delinquency")
    vintage = load_cube("cube_vintage")
except MissingData as e:
    st.info(str(e))
    st.stop()

TOTAL = "Total"
products = [TOTAL, *sorted(p for p in cube["product_type"].unique() if p != TOTAL)]
segments = [TOTAL, *sorted(s for s in cube["income_segment"].unique() if s != TOTAL)]
regions = [TOTAL, *sorted(r for r in cube["region"].unique() if r != TOTAL)]


def segment_label(s: str) -> str:
    """'3 middle (1M-2M)' -> 'Medio (1M-2M)'."""
    names = {"1": "Bajo", "2": "Medio bajo", "3": "Medio", "4": "Medio alto", "5": "Alto"}
    if s == TOTAL:
        return "Todos los segmentos"
    if s == "unknown":
        return "Sin dato"
    code, _, rest = s.partition(" ")
    bracket = rest[rest.find("(") :] if "(" in rest else ""
    return f"{names.get(code, s)} {bracket}".strip()


def region_label(r: str) -> str:
    return "Todas las regiones" if r == TOTAL else r


c1, c2, c3 = st.columns(3)
product = c1.selectbox("Producto", products, format_func=lambda p: PRODUCT_LABELS.get(p, p))
segment = c2.selectbox("Segmento de ingreso", segments, format_func=segment_label)
region = c3.selectbox("Región", regions, format_func=region_label)


def slice_(prod: str | None = product, seg: str | None = segment, reg: str | None = region) -> pd.DataFrame:
    """Rows of the cube for one grouping set. None = keep that dimension (drill-down)."""
    m = pd.Series(True, index=cube.index)
    for col, val in (("product_type", prod), ("income_segment", seg), ("region", reg)):
        m &= (cube[col] != TOTAL) if val is None else (cube[col] == val)
    return cube[m]


series = slice_().sort_values("snapshot_month")
if series.empty or series["active_loans"].sum() == 0:
    st.info("No hay préstamos activos para esa combinación. Prueba con otro producto, segmento o región.")
    st.stop()

last = series.iloc[-1]
year_ago = series[series["snapshot_month"] == last["snapshot_month"] - pd.DateOffset(months=12)]
scope = ", ".join(
    x
    for x in (
        PRODUCT_LABELS[product].lower() if product != TOTAL else "",
        segment_label(segment).lower() if segment != TOTAL else "",
        region if region != TOTAL else "",
    )
    if x
)
scope = f" ({scope})" if scope else ""
headline = (
    f"La morosidad de 90 días o más{scope} cerró {month_name(last['snapshot_month'])} "
    f"en {pct(last['delinquency_rate_90'], 2)}"
)
if not year_ago.empty:
    diff = last["delinquency_rate_90"] - year_ago.iloc[0]["delinquency_rate_90"]
    word = "más" if diff > 0 else "menos"
    headline += f", {num(abs(diff) * 100, 2)} puntos {word} que hace un año."
else:
    headline += "."
lede(
    headline,
    "Morosidad = saldo con 30, 60 o 90 días o más de atraso sobre el saldo activo. "
    "Fuente: cubos OLAP de la capa gold (dbt).",
)

figures(
    [
        (num(last["active_loans"]), "Préstamos activos", month_name(last["snapshot_month"])),
        (colones(last["active_balance_crc"], short=True), "Saldo activo", "en colones"),
        (pct(last["delinquency_rate_30"], 2), "Morosidad 30+", "por saldo"),
        (num(last["loans_charged_off"]), "Préstamos castigados", "en el mes"),
    ]
)

# ---------------------------------------------------------------- trend 30/60/90
with st.container(border=True):
    chart_title(
        "Evolución de la morosidad por severidad",
        "Los primeros meses suben solos: la historia de pagos empieza en diciembre de 2023 y un préstamo "
        "necesita 2 o 3 meses de atraso para llegar a 60+ o 90+.",
    )
    fig = go.Figure()
    hover_month = [f"{MONTHS_SHORT[m.month - 1]} {m.year}" for m in series["snapshot_month"]]
    for sev, col in (("30+", "delinquency_rate_30"), ("60+", "delinquency_rate_60"), ("90+", "delinquency_rate_90")):
        fig.add_scatter(
            x=series["snapshot_month"],
            y=series[col],
            name=f"{sev} días",
            mode="lines",
            line={"color": SEVERITY_COLORS[sev], "width": 2.5},
            customdata=hover_month,
            hovertemplate=f"%{{customdata}}, {sev} días: %{{y:.2%}}<extra></extra>",
        )
        fig.add_annotation(
            x=series["snapshot_month"].iloc[-1],
            y=series[col].iloc[-1],
            text=f"{sev} {pct(series[col].iloc[-1], 1)}",
            xanchor="left",
            showarrow=False,
            xshift=6,
            font={"color": INK_SOFT, "size": 12},
        )
    fig.update_layout(hovermode="x", showlegend=False, margin={"r": 90})
    fig.update_yaxes(tickformat=".1%", rangemode="tozero")
    spanish_months(fig, series["snapshot_month"])
    show(fig, 330, key="trend")

left, right = st.columns([1, 1], gap="medium")

# ------------------------------------------------------- drill-down by region
with left, st.container(border=True):
    month = last["snapshot_month"]
    chart_title(
        "Morosidad 90+ por región",
        f"{month_name(month)}. Drill-down del cubo: misma selección de producto y segmento, una barra por región.",
    )
    by_region = slice_(reg=None)
    by_region = by_region[by_region["snapshot_month"] == month].sort_values("delinquency_rate_90")
    total_rate = last["delinquency_rate_90"]
    fig = go.Figure(
        go.Bar(
            x=by_region["delinquency_rate_90"],
            y=by_region["region"],
            orientation="h",
            marker={"color": SEVERITY_COLORS["90+"], "cornerradius": 3},
            text=[pct(v, 2) for v in by_region["delinquency_rate_90"]],
            textposition="outside",
            cliponaxis=False,
            customdata=by_region["active_loans"],
            hovertemplate="%{y}: %{x:.2%}<br>%{customdata:,} préstamos activos<extra></extra>",
        )
    )
    fig.add_vline(x=total_rate, line={"color": INK_SOFT, "width": 1, "dash": "dot"})
    fig.add_annotation(
        x=total_rate,
        y=1,
        yref="paper",
        yanchor="bottom",
        xanchor="left",
        xshift=4,
        text=f"Total {pct(total_rate, 2)}",
        showarrow=False,
        font={"color": INK_SOFT, "size": 11},
    )
    fig.update_xaxes(tickformat=".1%", rangemode="tozero", showticklabels=False, showgrid=False)
    fig.update_layout(margin={"r": 40, "t": 28}, bargap=0.45)
    show(fig, 320, key="region")

# ------------------------------------------------- heatmap product x segment
with right, st.container(border=True):
    chart_title(
        "Morosidad 90+ por producto y segmento de ingreso",
        f"{month_name(month)}. Celdas vacías: menos de 30 préstamos activos (tasa poco confiable).",
    )
    grid = cube[
        (cube["snapshot_month"] == month)
        & (cube["region"] == region)
        & (cube["product_type"] != TOTAL)
        & (cube["income_segment"] != TOTAL)
    ]
    grid = grid.assign(rate=grid["delinquency_rate_90"].where(grid["active_loans"] >= 30))
    pivot = grid.pivot_table(index="income_segment", columns="product_type", values="rate", aggfunc="first")
    counts = grid.pivot_table(index="income_segment", columns="product_type", values="active_loans", aggfunc="first")
    pivot = pivot.reindex(index=[s for s in segments if s != TOTAL], columns=[p for p in products if p != TOTAL])
    counts = counts.reindex_like(pivot).fillna(0)
    fig = go.Figure(
        go.Heatmap(
            z=pivot.to_numpy(),
            x=[PRODUCT_LABELS.get(c, c).replace(" de ", " de<br>") for c in pivot.columns],
            y=[segment_label(s) for s in pivot.index],
            colorscale=[[i / (len(SEQUENTIAL) - 1), c] for i, c in enumerate(SEQUENTIAL)],
            zmin=0,
            xgap=2,
            ygap=2,
            customdata=counts.to_numpy(),
            text=[[pct(v, 1) if pd.notna(v) else "" for v in row] for row in pivot.to_numpy()],
            texttemplate="%{text}",
            hovertemplate="%{y}, %{x}: %{z:.2%}<br>%{customdata:,.0f} préstamos activos<extra></extra>",
            colorbar={"tickformat": ".0%", "thickness": 10, "outlinewidth": 0},
        )
    )
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=False, side="top", tickangle=0)
    show(fig, 320, key="heat")

# ----------------------------------------------------------------- vintages
with st.container(border=True):
    prod_v = product if product in vintage["product_type"].unique() else TOTAL
    chart_title(
        "Cosechas: porcentaje de préstamos que ya llegó a 90+ según meses en libros",
        "Préstamos agrupados por semestre de desembolso. Las cosechas más recientes van en tono más oscuro; "
        "si su curva queda por encima de las anteriores a la misma edad, se está prestando con más riesgo. "
        "Solo filtra por producto.",
    )
    v = vintage[vintage["product_type"] == prod_v].copy()
    # Semesters instead of months: a monthly cohort has ~150 loans, too few for a stable curve.
    v["cohort"] = v["cohort_month"].dt.year.astype(str) + "-S" + ((v["cohort_month"].dt.month - 1) // 6 + 1).astype(str)
    q = v.groupby(["cohort", "months_on_book"], as_index=False).agg(
        cohort_loans=("cohort_loans", "sum"),
        loans_ever_90_plus=("loans_ever_90_plus", "sum"),
        n_months=("cohort_month", "nunique"),
    )
    q["rate"] = q["loans_ever_90_plus"] / q["cohort_loans"]
    # A semester is only plotted at an age that ALL its months have reached.
    months_in = v.groupby("cohort")["cohort_month"].nunique()
    q = q[(q["n_months"] == q["cohort"].map(months_in)) & (q["cohort_loans"] >= 80)]
    cohorts = sorted(q["cohort"].unique())
    ramp = SEQUENTIAL[2:]
    fig = go.Figure()
    for i, c in enumerate(cohorts):
        d = q[q["cohort"] == c]
        color = ramp[min(int(i * len(ramp) / max(len(cohorts), 1)), len(ramp) - 1)]
        year, half = c.split("-S")
        label = f"{'1er' if half == '1' else '2do'} sem. {year}"
        fig.add_scatter(
            x=d["months_on_book"],
            y=d["rate"],
            mode="lines",
            name=label,
            line={"color": color, "width": 2.5},
            hovertemplate=f"Cosecha {label}<br>%{{x}} meses: %{{y:.1%}}<extra></extra>",
        )
        if d["months_on_book"].iloc[-1] < 6:
            continue  # too young to label without overlap; the hover still names it
        fig.add_annotation(
            x=d["months_on_book"].iloc[-1],
            y=d["rate"].iloc[-1],
            text=label,
            showarrow=False,
            xanchor="left",
            xshift=6,
            font={"color": INK_SOFT, "size": 11},
        )
    fig.update_layout(showlegend=False, margin={"r": 90})
    fig.update_yaxes(tickformat=".0%", rangemode="tozero")
    fig.update_xaxes(title_text="Meses desde el desembolso")
    show(fig, 360, key="vintage")

st.caption(
    f"Última foto mensual: {short_month(last['snapshot_month'])}. "
    "Cubos: cube_delinquency (CUBE) y cube_vintage (GROUPING SETS) en data/gold."
)
