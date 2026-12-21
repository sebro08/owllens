# Dashboard

App de Streamlit con tres vistas: morosidad (cubos OLAP), cartera con scores y explicación de un cliente. Solo lee archivos: `data/gold` (dbt) y `data/scores` (`.\owl score`).

```powershell
.\owl dashboard     # http://localhost:8501, desde la raíz del repo
```

| Archivo | Qué hace |
|---|---|
| `app.py` | Entrada: tema, barra lateral y navegación |
| `views/morosidad.py` | Tendencia 30+/60+/90+, drill-down por región, mapa de calor y cosechas |
| `views/cartera.py` | Incumplimientos esperados, bandas, distribución de PD y lista de clientes |
| `views/cliente.py` | Regla de bandas, cascada SHAP y perfil de un cliente |
| `core/data.py` | Lectura con caché y formato es-CR |
| `core/theme.py` | Colores, plantilla Plotly y CSS |
| `static/` | Fuentes (SIL OFL) y marca provisional del búho |

El tema está en `.streamlit/config.toml`. Diseño y decisiones: [docs/scoring-dashboard.md](../docs/scoring-dashboard.md).
