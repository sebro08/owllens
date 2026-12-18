# ML

Semana 3. Explicación completa: [docs/ml.md](../docs/ml.md).

| Archivo | Qué hace |
|---|---|
| `features.py` | Tabla de features por cliente y mes de observación (SQL en DuckDB sobre gold), sin fuga de datos |
| `scorecard.py` | Binning WoE monótono, Information Value, regresión logística y tabla de puntos |
| `risk_model.py` | Split por tiempo y por cliente, scorecard contra LightGBM, umbral por costos, SHAP, equidad, MLflow |
| `tx_classifier.py` | Clasificador de movimientos: TF-IDF + regresión logística |
| `metrics.py`, `plots.py` | AUC, KS, Brier, calibración, costos, equidad y gráficos |
| `tracking.py`, `config.py`, `data.py` | MLflow local, configuración y conexión a gold |

```powershell
.\owl ml              # todo
.\owl ml features     # o un paso: features | classify | train
.\owl mlflow-ui
```
