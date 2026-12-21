# Scoring por lotes, dashboard y CI (semana 4)

Este documento explica cómo el modelo de la semana 3 se usa sobre toda la cartera, cómo está hecho el dashboard y qué revisa la integración continua. Igual que los otros documentos, sirve para estudiar y para preparar entrevistas.

## Cómo correrlo

```powershell
.\owl score        # scoring de toda la cartera con el modelo campeón (~5 segundos)
.\owl dashboard    # dashboard en http://localhost:8501 (Ctrl+C para detener)
```

`.\owl ml` y `.\owl pipeline` ya incluyen el scoring al final. En Airflow es la tarea `ml_batch_scoring`, después de `ml_train_risk_model`.

## 1. Scoring por lotes

### Qué problema resuelve

Entrenar responde *"¿qué tan bueno es el modelo?"* con meses pasados cuyo futuro ya conocemos. El scoring responde la pregunta del negocio: *"de los clientes de hoy, ¿quiénes probablemente caerán en mora grave en los próximos 12 meses?"*. Se hace por lotes (toda la cartera de una vez, una vez al mes) porque la morosidad se mide por meses y nadie necesita la respuesta en milisegundos.

### Pasos (`ml/scoring.py`)

1. **Fecha de scoring (`as_of`)**: el mes siguiente a la última foto de pagos en gold. Con los datos de 10.000 clientes, la última foto es noviembre de 2026 y el scoring es al 1 de diciembre de 2026. Cumple el papel de la fecha de observación del entrenamiento, pero ahora el futuro no existe y no hay variable objetivo.
2. **Mismas features, mismo código.** El scoring llama a la misma función SQL que el entrenamiento (`build_features` en `ml/features.py`), con `with_target=False`. Tener un solo camino de código evita el *training-serving skew*: que el modelo vea en producción variables calculadas de forma distinta a como las vio al entrenar. Para que eso funcione, el `join` con el objetivo pasó a ser `left join`; en entrenamiento se descartan las filas sin objetivo, así que el resultado es idéntico al de la semana 3 (el test de fuga de datos lo sigue comprobando).
3. **Modelo campeón** (`data/ml/models/risk_champion.joblib`): probabilidad de incumplimiento a 12 meses (PD), score en la escala del scorecard (600 puntos = 50 buenos por cada malo, cada 20 puntos se duplican las probabilidades a favor), banda de riesgo y alerta temprana.
4. **Explicación por cliente.** Si el campeón es LightGBM, valores SHAP en log-odds; si es el scorecard, puntos perdidos por variable frente a su mejor tramo. Se guardan las tres variables que más suben el riesgo y una frase corta, por ejemplo: `Inestabilidad del ingreso (6 meses) (+1.25); Días de atraso actuales (+1.02)`.
5. **Escritura** en Parquet particionado por mes de scoring, más un JSON con los metadatos de la corrida.

### Bandas de riesgo

| Banda | PD a 12 meses | Clientes (scoring de diciembre 2026) |
|---|---|---|
| A, muy bajo | menos de 2 % | 0 |
| B, bajo | 2 % a 5 % | 1.922 |
| C, medio | 5 % a 10 % | 2.231 |
| D, alto | 10 % a 20 % | 428 |
| E, muy alto | 20 % o más | 155 |

Los cortes son **fijos**, no cuantiles. Si fueran quintiles, cada banda tendría siempre el 20 % de los clientes y una cartera que empeora se vería igual. Con cortes fijos, un mes malo muestra más clientes en D y E. La banda A sale vacía porque la tasa de impago sintética es alta (alrededor de 8 %) y el modelo casi no da PDs por debajo de 2 %; se deja porque una cartera real más sana sí la usaría.

**Alerta temprana** = PD igual o mayor al umbral elegido en el entrenamiento con la matriz de costos (0,165): aprobar a alguien que no paga cuesta 5 veces más que rechazar a alguien que sí paga. En la cartera de diciembre son 228 clientes. Para una cartera ya prestada la alerta no significa rechazar, sino revisar: llamar al cliente, ofrecer un arreglo de pago, no aumentarle el límite.

Resultado con 10.000 clientes y semilla 42: 4.736 clientes con préstamos activos, PD media 7,1 %, 335 incumplimientos esperados (la suma de las PDs).

### Versión del modelo

Cada fila lleva `model_version`, por ejemplo `lightgbm-20261220-46da7f96`: familia del modelo, fecha de entrenamiento y los primeros 8 caracteres del hash SHA-256 del archivo `.joblib`. El hash amarra cada score al archivo exacto que lo produjo, aunque quien lea los scores no tenga acceso a MLflow. El JSON de la corrida también guarda el `run_id` de MLflow para ir al experimento.

### Salidas (el contrato de datos)

```
data/scores/
  portfolio_scores/as_of_month=2026-12-01/scores.parquet           una fila por cliente
  client_explanations/as_of_month=2026-12-01/explanations.parquet  una fila por cliente y variable
  runs/2026-12.json                                                metadatos de esa corrida
  latest_run.json                                                  copia de la última corrida
```

El mes va en el nombre de la carpeta (particionado estilo Hive), no dentro del archivo: DuckDB, pandas y Athena lo agregan como columna al leer la carpeta. Volver a puntuar el mismo mes sobrescribe su partición, así que el proceso es **idempotente**: correrlo dos veces deja el mismo resultado que correrlo una.

`scores.parquet`:

| Columna | Tipo | Significado |
|---|---|---|
| `client_id` | texto | cliente |
| `pd_12m` | decimal | probabilidad de llegar a 90+ días de atraso en 12 meses |
| `score` | entero | misma información en puntos (más alto = más seguro) |
| `risk_band` | texto | A a E |
| `early_warning` | booleano | PD >= umbral de costos |
| `pd_rank` | entero | 1 = el cliente más riesgoso |
| `driver_1..3`, `driver_1..3_label`, `driver_1..3_impact` | texto, texto, decimal | variables que más suben el riesgo (código, nombre en español, efecto) |
| `explanation` | texto | resumen en una línea |
| `region`, `age_band`, `gender`, `income_segment` | texto | para filtrar y revisar equidad (región y género no son variables del modelo) |
| `age`, `monthly_income_crc`, `n_active_loans`, `total_balance_crc`, `total_installment_crc`, `debt_to_income`, `current_dpd`, `max_dpd_12m` | numérico | contexto para el analista |
| `model_name`, `model_version`, `explanation_unit`, `scored_at` | texto | trazabilidad |

`explanations.parquet`: `client_id`, `feature`, `feature_label`, `value_num`, `value_text`, `contribution`, `rank` (1 = la variable con más efecto, a favor o en contra). Con SHAP se cumple exactamente:

```
explanation_base_value + suma(contribution del cliente) = log(PD / (1 - PD))
```

Un test lo verifica cliente por cliente.

Este contrato es lo que leería un frontend en React en una semana 5 opcional: puede servir los Parquet con una API pequeña (por ejemplo FastAPI + DuckDB) o exportarlos a JSON; el dashboard de Streamlit no tiene lógica que haya que repetir.

## 2. Dashboard (`dashboard/`)

```
dashboard/
  app.py            entrada: tema, barra lateral y navegación
  core/data.py      lectura de cubos y scores (con caché) y formato es-CR (1.234,5)
  core/theme.py     colores, plantilla de Plotly y CSS
  views/            una vista por archivo
  static/           fuentes y la marca del búho (servidas por Streamlit, sin internet)
.streamlit/config.toml   tema de Streamlit
```

El dashboard **solo lee archivos**: los cubos de gold (dbt) y los scores. No entrena ni consulta la bodega. Por eso abre rápido y se podría publicar con un snapshot de datos, como pide el plan (*"el dashboard público debe leer un snapshot de la capa gold"*).

### Vistas

1. **Morosidad.** Lee los cubos OLAP. Los filtros (producto, segmento de ingreso, región) no recalculan nada: eligen qué fila del cubo leer, por ejemplo `product_type = 'vehicle'` con los demás en `'Total'`. Muestra la tendencia 30+/60+/90+, un *drill-down* por región, un mapa de calor producto por segmento y las curvas de cosecha (vintage).
2. **Cartera con scores.** Cuántos incumplimientos espera el modelo, clientes por banda, distribución de PD con el umbral de alerta, PD media por región y segmento, y la lista de clientes ordenada por riesgo (seleccionar una fila lleva a su explicación). Botón para descargar los clientes filtrados en CSV.
3. **Explicación de un cliente.** Una regla con las cinco bandas y el cliente marcado (y el promedio de la cartera), una cascada SHAP que parte del cliente promedio y suma el efecto de cada variable hasta llegar a la PD del cliente, su perfil y la tabla con todas las variables.

Cada vista abre con **una frase que dice el hallazgo** (por ejemplo, *"La morosidad de 90 días o más cerró noviembre 2026 en 1,57 %, 0,05 puntos menos que hace un año"*), calculada con los filtros elegidos. Es más útil que una fila de tarjetas con números sueltos.

### Identidad visual

- **Colores.** Barra lateral índigo de noche (el búho ve en la oscuridad), páginas gris niebla y ámbar como único acento (el iris del búho). El riesgo usa una sola escala de ámbar, de claro (poco riesgo) a oscuro (mucho), en las bandas A-E, en 30+/60+/90+ y en los mapas de calor. En la cascada, ámbar sube el riesgo e índigo lo baja. Los productos tienen un color fijo cada uno (índigo, verde azulado, ámbar, ciruela) que no cambia con los filtros. La paleta se comprobó con un validador de daltonismo (separación entre colores vecinos para deuteranopía, protanopía y tritanopía) y de contraste.
- **Tipografía.** Bitter (serif de remate cuadrado, con aire de libro contable) para titulares y cifras; Source Sans 3 para el texto. Las dos tienen licencia SIL OFL y están en `dashboard/static/fonts`: no se descargan de internet.
- **Formato local.** Números con punto de miles y coma decimal, meses en español, montos en colones.
- **Gráficos Plotly** con plantilla propia (`owllens`): sin barra de herramientas, cuadrícula suave, etiquetas directas en lugar de leyendas cuando se puede.

La marca del búho en la barra lateral es provisional (`dashboard/static/owl-mark.svg`). Cuando tengas el logo, cambia ese archivo o la constante `OWL_MARK` en `core/theme.py`.

## 3. Integración continua (`.github/workflows/ci.yml`)

En cada `push` a `main` y en cada pull request, GitHub Actions corre dos trabajos en Ubuntu con Python 3.11:

- **lint**: `ruff check` y `ruff format --check` (estilo y errores comunes).
- **test**: instala `requirements-dev.txt` y corre `pytest`: generador, dbt (silver, gold y tests de datos), ML, scoring y las tres vistas del dashboard sobre un dataset pequeño. En la nube tarda alrededor de un minuto más la instalación.

No usa secretos ni cuentas de nube, y es gratis en repositorios públicos. El resultado aparece como una marca verde o roja junto a cada commit.

### Tests nuevos

- `tests/test_scoring.py`: bandas en los cortes exactos, resumen de motivos, una fila por cliente, PDs válidas, versión en cada fila, alerta coherente con el umbral, **SHAP que suma exactamente la PD** y re-scoring idempotente.
- `tests/test_dashboard.py`: ejecuta cada vista con `streamlit.testing` (sin navegador): sin errores, la frase principal aparece, los filtros funcionan, la vista de cliente respeta el cliente elegido y, si faltan los scores, muestra cómo generarlos.
- `tests/conftest.py`: el dataset pequeño (2.000 clientes), el modelo y los scores se construyen una sola vez por sesión y los comparten los tests de ML, scoring y dashboard.

Total: 34 tests, unos 50 segundos en una laptop.

## Preguntas de entrevista que cubre esta semana

- *¿Por qué por lotes y no en tiempo real?* La morosidad se mide por mes y la decisión (revisar, cobrar, no aumentar límite) no es inmediata. Por lotes es más simple, barato y fácil de auditar. El tiempo real se justifica en originación (aprobar una solicitud en línea).
- *¿Qué es training-serving skew y cómo lo evitaste?* Calcular las variables distinto al entrenar y al puntuar. Aquí las dos rutas usan la misma función SQL.
- *¿Cómo sabes qué modelo produjo un score?* `model_version` con el hash del archivo en cada fila, y el `run_id` de MLflow en los metadatos.
- *¿Bandas fijas o por cuantiles?* Fijas: una banda debe significar el mismo riesgo todos los meses.
- *¿Qué mirarías en producción?* Que la distribución de variables y de PDs no se desplace (PSI), que la tasa real de impago de cada banda siga cerca de su PD cuando pasen los 12 meses, y que el umbral siga siendo el de menor costo.
