"""OwlLens visual identity for Streamlit and Plotly.

One place for colours, the Plotly template and the small amount of CSS that
the Streamlit theme (.streamlit/config.toml) cannot express.

Colour roles (checked for colour-blind separation and contrast on white):
- PRODUCT: categorical, fixed order, one colour per product type, never by rank.
- AMBER ramp: ordinal / sequential, light = low risk, dark = high risk.
  Used for risk bands A-E, for 30+/60+/90+ severity and for heatmaps.
- DIVERGING: indigo lowers the risk, amber raises it (client explanation).
"""

from __future__ import annotations

import html

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

INK = "#1c2230"
INK_SOFT = "#5b6478"
NIGHT = "#1f2a44"
MIST = "#f2f4f8"
PAPER = "#ffffff"
RULE = "#d9dde6"
GRID = "#e8ebf1"
AMBER = "#a7660f"
INDIGO = "#3d5a99"

PRODUCT_COLORS = {
    "credit_card": "#3d5a99",
    "personal": "#1f9a84",
    "vehicle": "#c98516",
    "mortgage": "#b0457a",
}
PRODUCT_LABELS = {
    "credit_card": "Tarjeta de crédito",
    "personal": "Personal",
    "vehicle": "Vehículo",
    "mortgage": "Hipoteca",
    "Total": "Todos los productos",
}

# Ordinal amber ramp: one hue, light to dark, every step clears 2:1 on white.
BAND_COLORS = {"A": "#dfa64f", "B": "#c98516", "C": "#a7660f", "D": "#7e4a0c", "E": "#563107"}
SEVERITY_COLORS = {"30+": "#dfa64f", "60+": "#a7660f", "90+": "#563107"}
SEQUENTIAL = ["#f6e7cc", "#ecd3a3", "#dfa64f", "#c98516", "#a7660f", "#7e4a0c", "#563107"]
RISK_UP = "#a7660f"
RISK_DOWN = "#3d5a99"

FONT_TEXT = "SourceSans3, Segoe UI, sans-serif"  # family names as declared in config.toml
FONT_DISPLAY = "Bitter, Georgia, serif"


def _register_plotly_template() -> None:
    axis = {
        "gridcolor": GRID,
        "zeroline": False,
        "showline": False,
        "ticks": "",
        "tickfont": {"color": INK_SOFT, "size": 12},
        "title": {"font": {"color": INK_SOFT, "size": 12}},
        "automargin": True,
    }
    pio.templates["owllens"] = go.layout.Template(
        layout={
            "font": {"family": FONT_TEXT, "color": INK, "size": 13},
            "paper_bgcolor": PAPER,
            "plot_bgcolor": PAPER,
            "colorway": list(PRODUCT_COLORS.values()),
            "xaxis": axis,
            "yaxis": axis,
            "margin": {"l": 8, "r": 16, "t": 16, "b": 8},
            "legend": {
                "orientation": "h",
                "yanchor": "bottom",
                "y": 1.02,
                "x": 0,
                "font": {"color": INK_SOFT, "size": 12},
                "title": {"text": ""},
            },
            "hoverlabel": {
                "bgcolor": NIGHT,
                "bordercolor": NIGHT,
                "font": {"family": FONT_TEXT, "color": "#f2f4f8", "size": 13},
            },
            "hovermode": "closest",
            "bargap": 0.25,
            "separators": ",.",  # 1.234,5 as in Costa Rica
        }
    )
    pio.templates.default = "owllens"


_register_plotly_template()

# Plotly toolbar off: the charts are for reading, not editing.
PLOTLY_CONFIG = {"displayModeBar": False, "locale": "es"}


MONTHS_SHORT = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def spanish_months(fig: go.Figure, dates, every: int = 6) -> None:
    """Plotly writes month names in English; set Spanish tick labels by hand."""
    import pandas as pd

    d = pd.to_datetime(pd.Series(dates).drop_duplicates().sort_values())
    ticks = [t for t in d if (t.month - 1) % every == 0]
    fig.update_xaxes(tickvals=ticks, ticktext=[f"{MONTHS_SHORT[t.month - 1]} {t.year}" for t in ticks])


def show(fig: go.Figure, height: int = 340, key: str | None = None) -> None:
    fig.update_layout(height=height)
    st.plotly_chart(fig, theme=None, config=PLOTLY_CONFIG, key=key)


OWL_MARK = '<img class="owl-mark" src="app/static/owl-mark.svg" alt="">'  # placeholder until the real logo

CSS = f"""
<style>
/* Page width and rhythm */
.block-container {{ max-width: 1240px; padding-top: 2.2rem; }}

/* Sidebar brand */
.owl-brand {{ display: flex; align-items: center; gap: .7rem; margin: .2rem 0 1.4rem; }}
.owl-brand .owl-mark {{ width: 46px; height: 46px; flex: none; }}
.owl-brand b {{ font-family: {FONT_DISPLAY}; font-size: 1.45rem; font-weight: 700; color: #f2f4f8;
  letter-spacing: .01em; display: block; line-height: 1.1; }}
.owl-brand span {{ font-size: .85rem; color: #aab3c7; }}
.owl-note {{ font-size: .8rem; color: #aab3c7; line-height: 1.45; margin-top: 1.2rem; }}
.owl-note strong {{ color: #e3e7f0; font-weight: 600; }}

/* Headline sentence: the finding of the page, in plain words */
.owl-lede {{ font-family: {FONT_DISPLAY}; font-weight: 600; color: {INK};
  font-size: clamp(1.45rem, 2.4vw, 2.05rem); line-height: 1.28; max-width: 34ch; margin: 0 0 .55rem; }}
.owl-lede-wide {{ max-width: 46ch; }}
.owl-context {{ color: {INK_SOFT}; font-size: .95rem; margin: 0 0 1.6rem; max-width: 80ch; }}

/* Figure strip: a few numbers on one line, separated by rules, not boxed in cards */
.owl-figures {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
  border-top: 2px solid {NIGHT}; border-bottom: 1px solid {RULE}; margin: 0 0 1.8rem; }}
.owl-figure {{ padding: .85rem 1.1rem .9rem 0; }}
.owl-figure + .owl-figure {{ padding-left: 1.1rem; border-left: 1px solid {RULE}; }}
.owl-figure .v {{ font-family: {FONT_DISPLAY}; font-size: 1.7rem; font-weight: 600; color: {INK};
  font-variant-numeric: tabular-nums; line-height: 1.15; }}
.owl-figure .l {{ font-size: .88rem; color: {INK_SOFT}; margin-top: .15rem; }}
.owl-figure .d {{ font-size: .82rem; color: {INK_SOFT}; }}

/* Chart panels: white paper on mist, a hairline border, no shadow */
div[data-testid="stVerticalBlock"]:has(> div[data-testid="stElementContainer"] .owl-chart-title) {{
  background: {PAPER}; }}

.owl-chart-title {{ font-family: {FONT_DISPLAY}; font-weight: 600; font-size: 1.08rem; color: {INK}; margin: 0; }}
.owl-chart-note {{ font-size: .86rem; color: {INK_SOFT}; margin: .1rem 0 .3rem; }}

/* PD ruler (client view) */
.owl-ruler {{ margin: .4rem 0 1.8rem; }}
.owl-ruler .track {{ position: relative; display: grid; grid-template-columns: repeat(5, 1fr); gap: 2px;
  height: 18px; }}
.owl-ruler .seg {{ border-radius: 2px; }}
.owl-ruler .seg.dim {{ opacity: .28; }}
.owl-ruler .marker {{ position: absolute; top: -9px; width: 36px; height: 36px; margin-left: -18px;
  border-radius: 50%; background: {PAPER}; border: 3px solid {NIGHT};
  display: grid; place-items: center; }}
.owl-ruler .marker i {{ width: 14px; height: 14px; border-radius: 50%; background: #e0a64a;
  box-shadow: inset 0 0 0 4px {NIGHT}; }}
.owl-ruler .avg {{ position: absolute; top: -6px; width: 2px; height: 30px; margin-left: -1px;
  background: {INK_SOFT}; }}
.owl-ruler .labels {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 2px; margin-top: .55rem; }}
.owl-ruler .labels div {{ font-size: .84rem; color: {INK_SOFT}; line-height: 1.3; }}
.owl-ruler .labels b {{ font-family: {FONT_DISPLAY}; color: {INK}; font-weight: 600; }}
.owl-ruler .labels .on b {{ color: {AMBER}; }}
.owl-ruler .legend {{ font-size: .82rem; color: {INK_SOFT}; margin-top: .5rem; }}

/* Facts list in the client view */
.owl-facts {{ display: grid; grid-template-columns: max-content 1fr; gap: .35rem 1.2rem; margin: .2rem 0 0;
  font-size: .95rem; }}
.owl-facts dt {{ color: {INK_SOFT}; }}
.owl-facts dd {{ margin: 0; color: {INK}; font-variant-numeric: tabular-nums; }}

.owl-flag {{ display: inline-block; padding: .05rem .5rem; border-radius: 3px; font-size: .85rem;
  font-weight: 600; background: #f6e7cc; color: #563107; border: 1px solid #dfa64f; }}
.owl-flag.ok {{ background: #e9edf6; color: {NIGHT}; border-color: #b9c4dd; }}

/* Keyboard focus stays visible on custom elements */
a:focus-visible, button:focus-visible {{ outline: 2px solid {AMBER}; outline-offset: 2px; }}

@media (max-width: 640px) {{
  .owl-figure + .owl-figure {{ border-left: 0; padding-left: 0; }}
  .owl-ruler .labels div span {{ display: none; }}
}}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
</style>
"""


def inject_css() -> None:
    st.html(CSS)


def esc(value: object) -> str:
    """Escape anything that comes from data before it goes into HTML."""
    return html.escape(str(value), quote=True)


def lede(text: str, context: str = "", wide: bool = False) -> None:
    cls = "owl-lede owl-lede-wide" if wide else "owl-lede"
    body = f'<p class="{cls}">{esc(text)}</p>'
    if context:
        body += f'<p class="owl-context">{esc(context)}</p>'
    st.html(body)


def figures(items: list[tuple[str, str, str]]) -> None:
    """Row of (value, label, detail) numbers."""
    cells = "".join(
        f'<div class="owl-figure"><div class="v">{esc(v)}</div><div class="l">{esc(lab)}</div>'
        + (f'<div class="d">{esc(d)}</div>' if d else "")
        + "</div>"
        for v, lab, d in items
    )
    st.html(f'<div class="owl-figures">{cells}</div>')


def chart_title(title: str, note: str = "") -> None:
    body = f'<p class="owl-chart-title">{esc(title)}</p>'
    if note:
        body += f'<p class="owl-chart-note">{esc(note)}</p>'
    st.html(body)


def sidebar(pages: list, note_html: str = "") -> None:
    """Brand, page links and a note, in that order (Streamlit's own menu is hidden)."""
    with st.sidebar:
        st.html(f'<div class="owl-brand">{OWL_MARK}<div><b>OwlLens</b><span>Riesgo de crédito</span></div></div>')
        for page in pages:
            st.page_link(page)
        if note_html:
            st.html(f'<div class="owl-note">{note_html}</div>')
