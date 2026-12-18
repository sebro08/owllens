# Machine learning (semana 3)

Este documento explica qué hace la etapa de ML, por qué se tomó cada decisión y qué resultados da. Sirve para estudiar y para responder preguntas en una entrevista. Al final hay un resumen en inglés.

Hay dos modelos:

1. **Clasificador de movimientos** (fase ML 1): lee la descripción de un movimiento bancario y predice su categoría de gasto.
2. **Modelo de riesgo de impago** (fase ML 2): estima la probabilidad de que un cliente caiga en mora grave en los próximos 12 meses (PD, *probability of default*).

## Cómo correrlo

```powershell
.\owl ml              # features + clasificador + modelo de riesgo (~1 minuto)
.\owl ml train        # solo un paso: features | classify | train
.\owl mlflow-ui       # experimentos en http://localhost:5000
```

`.\owl pipeline` ahora hace generador + dbt + ML. En Airflow el DAG tiene tres tareas nuevas después de gold.

| Salida | Contenido |
|---|---|
| `data/ml/features.parquet` | tabla de features: una fila por cliente y mes de observación |
| `data/ml/models/risk_champion.joblib` | modelo ganador, umbral y lista de features (lo usará el scoring de la semana 4) |
| `data/ml/models/tx_classifier.joblib` | clasificador de movimientos |
| `data/ml/reports/` | métricas, gráficos (ROC, calibración, costos, SHAP), tabla de puntos, equidad, scores explicados |
| `mlruns/` | historial de experimentos de MLflow (no se sube a Git) |

## 1. Población, fecha de observación y objetivo

El modelo responde una pregunta concreta: *"hoy, con lo que sé de este cliente, ¿qué probabilidad hay de que en los próximos 12 meses llegue a 90 días de atraso?"*

```
 historial de pagos (12 meses) | movimientos (6 meses) | obs | ventana del objetivo (12 meses)
 ------------------------------------------------------^--------------------------------------->
              features: solo ANTES de obs                   objetivo: de obs a obs + 11
```

- **Fecha de observación (obs):** el día en que "puntuamos" al cliente. Se usan varias: cada mes que tenga 6 meses de movimientos antes y 12 meses de pagos después. Con los datos por defecto (24 meses de movimientos) son 7 meses, de 2025-06 a 2025-12.
- **Población:** clientes con al menos un préstamo activo al cierre del mes anterior a obs, y que no estén ya en mora de 90+ días (a esos ya no hay que predecirlos).
- **Objetivo (`default_12m`):** 1 si alguno de esos préstamos llega a 90+ días de atraso en los 12 meses desde obs. Es la definición del plan y la habitual en la industria (Basilea usa 90 días).
- **Nivel cliente, no préstamo:** el oficial de crédito decide sobre una persona. La tasa queda en 7,7-8,2 % por mes, algo más alta que la del generador (7 % por préstamo) porque un cliente con dos préstamos tiene dos oportunidades de caer.

Resultado: unas 33.000 filas (unos 4.700 clientes por mes, 7 meses).

## 2. Features

Todas se calculan en SQL con DuckDB sobre la capa gold ([ml/features.py](../ml/features.py)).

| Grupo | Ejemplos | Fuente |
|---|---|---|
| Cliente | edad, ingreso declarado, antigüedad laboral y como cliente, ocupación, sector | `dim_client` (versión vigente en obs) |
| Préstamos | cantidad, cuota total, saldo, cuota sobre ingreso (DTI), tasa, producto | `fact_monthly_payments`, `fact_loans`, `dim_product` |
| Historial de pagos | días de atraso actuales, peor atraso en 12 meses, meses con atraso, pagado sobre exigible | `fact_monthly_payments` |
| Comportamiento | ingreso promedio depositado, inestabilidad del ingreso (coeficiente de variación), tendencia del ingreso, meses sin ingreso, gasto y gastos fijos sobre ingreso, % en juegos de azar, % en pagos a otras deudas | `fact_transactions` |

Reglas para no hacer trampa (**fuga de datos**, *data leakage*):

- Hechos con fecha estrictamente anterior a obs. El objetivo mira solo desde obs.
- El cliente se une con la versión SCD2 vigente en obs, no con la actual. Aquí se ve por qué importaba el SCD tipo 2 de la semana 2: con la versión de hoy, un cliente al que le bajó el ingreso en 2026 se vería "pobre" ya en 2025, y el modelo aprendería del futuro.
- Los meses sin movimientos cuentan como ingreso 0 (se arma una "espina" de 6 meses por cliente). Si no, un cliente que perdió su trabajo y no recibió depósitos parecería normal.
- Un test automático lo comprueba: recalcula las features con todos los hechos posteriores a obs borrados y exige que den exactamente igual. Se verificó que el test falla si se cambia un `<` por `<=`.

Dos hallazgos de calidad de datos al construirlas:

- **Fechas "de hoy" en el pasado.** `employment_start_date` y `customer_since` describen al cliente hoy; para una obs antigua pueden quedar en el futuro y dar antigüedades negativas. Se recortan a 0. En un banco real esto pide guardar esas fechas también con historial.
- **Features redundantes.** "flujo neto sobre ingreso" era exactamente 1 menos "gasto sobre ingreso" (igual Information Value). Se quitó: dos columnas con la misma información solo confunden la explicación.

Género y región **no** son features. Se guardan en la tabla solo para auditar equidad (sección 8).

## 3. Validación: por tiempo y por cliente

Un modelo de crédito se usa sobre clientes y meses que no vio. La validación tiene que imitar eso.

**Por tiempo (out of time).** El mes de obs más reciente es el test; los anteriores entrenan. Nunca un split aleatorio: mezclaría el futuro en el entrenamiento.

**Por cliente.** Cada cliente cae en un solo grupo (60 % entrenamiento, 20 % validación, 20 % test) según un hash de su id, estable entre corridas.

Este segundo punto salió de un error real durante el desarrollo, y es la lección más útil de la semana:

| Versión | AUC entrenamiento | AUC validación | AUC test |
|---|---|---|---|
| Solo split por tiempo | 1,000 | 0,95 | 0,90 |
| Por tiempo y por cliente | (ya no memoriza) | 0,86 | 0,78 |

El mismo cliente aparece cada mes con casi las mismas features y el mismo impago futuro. LightGBM aprendió a *reconocer clientes* (AUC 1,0 en entrenamiento) y el AUC caía cuanto más lejos estaba el mes evaluado (0,97, 0,94, 0,90). El 0,90 parecía un gran resultado y era fuga. Con clientes disjuntos el número honesto es ~0,78-0,80.

**Split estricto o solapado.** Si una fila de entrenamiento se observa en el mes m, su objetivo mira m..m+11. Para un test totalmente limpio hace falta m + 12 <= mes de test, o sea, que los objetivos de entrenamiento terminen antes de que empiece el test. Con 24 meses de movimientos no hay historia suficiente, así que el código usa un split "solapado" y lo avisa (los clientes igual son disjuntos). Con `.\owl generate --tx-months 36` hay 19 meses de obs y el código usa automáticamente el split estricto (entrena con 2024-06..2024-10, valida con 2024-11..2024-12, prueba con 2025-12). Se probaron los dos:

| Datos | Scorecard (test) | LightGBM (test) |
|---|---|---|
| 24 meses, split solapado | 0,797 [0,73-0,85] | 0,782 [0,71-0,84] |
| 36 meses, split estricto | 0,763 [0,70-0,82] | 0,797 [0,73-0,85] |

**Los intervalos importan.** El test tiene ~1.000 clientes y ~85 impagos; el AUC se mueve ±0,05 solo por azar (intervalo del 95 % por bootstrap, entre corchetes). Con estos datos los dos modelos están empatados. Para separarlos haría falta más clientes (`--clients 50000`).

## 4. Los dos modelos

### Scorecard: WoE + regresión logística

Es como los bancos construyen scorecards desde hace décadas, y lo que los reguladores prefieren porque cada punto se puede justificar ([ml/scorecard.py](../ml/scorecard.py)).

1. **Binning.** Cada variable numérica se corta en tramos. Los cortes los encuentra un árbol de decisión pequeño sobre esa sola variable (un "binning óptimo" simple), con al menos 3 % de los clientes por tramo. Los nulos van en su propio tramo y las categorías raras se juntan en `other`.
2. **Monotonía.** Se fusionan tramos vecinos hasta que la tasa de impago vaya en una sola dirección. Un scorecard donde "más juego de azar" a veces da *más* puntos no se puede defender ante un comité de crédito, y casi siempre es ruido.
3. **WoE (Weight of Evidence)** de cada tramo: `ln(% de buenos en el tramo / % de malos en el tramo)`. Positivo = más seguro que el promedio.
4. **IV (Information Value):** cuánto separa una variable a buenos de malos. Menos de 0,02 no sirve (se descarta), 0,02-0,1 débil, 0,1-0,3 medio, más de 0,3 fuerte. Las más fuertes aquí: inestabilidad del ingreso (1,1), ingreso promedio depositado (0,89), días de atraso actuales (0,56) y meses sin ingreso (0,54). Ver `information_value.csv`.
5. **Regresión logística** sobre los WoE.
6. **Puntos.** `score = offset + factor * ln(odds buenos:malos)`, con 600 puntos = odds 50:1 y cada 20 puntos (PDO, *points to double the odds*) las odds se duplican. El score se reparte exactamente en puntos por variable y tramo: esa es la tabla `scorecard_points.csv` que lee un oficial de crédito. Un test comprueba que la suma de puntos coincide con la PD.

### LightGBM

Gradient boosting de árboles: capta no linealidades e interacciones sin binning manual. Detalles:

- Las categorías se pasan como columnas `category` de pandas, con la misma lista de categorías en entrenamiento y scoring.
- *Early stopping* (dejar de agregar árboles cuando ya no mejora) usa un 15 % de los clientes de **entrenamiento**, no el set de validación. Si usara la validación, el AUC de validación quedaría inflado (el número de árboles se eligió para maximizarlo) y la comparación con el scorecard sería injusta.

### Elección del campeón

Gana el mejor AUC de validación entre los modelos con probabilidades calibradas. Hoy gana LightGBM (0,86 contra 0,81 en validación), aunque en el test quedan empatados. En un banco real, con un empate así, se suele preferir el scorecard por interpretable; el código lo deja fácil de cambiar.

## 5. Desbalance de clases

Solo ~8 % de los clientes caen en impago. Se compararon cuatro variantes: cada modelo sin ponderar y con ponderación de clases (`class_weight="balanced"` en la regresión, `scale_pos_weight` = buenos/malos en LightGBM).

| Modelo | AUC test | PD media | Impago real |
|---|---|---|---|
| scorecard | 0,797 | 7,6 % | 8,4 % |
| scorecard_balanced | 0,803 | **33,3 %** | 8,4 % |
| lightgbm | 0,782 | 7,8 % | 8,4 % |
| lightgbm_balanced | 0,759 | 12,5 % | 8,4 % |

La ponderación **no mejora el ordenamiento** (AUC igual o peor) y **rompe la calibración**: el scorecard ponderado dice que un tercio de la cartera va a caer. En riesgo la PD se usa como número (pérdida esperada = PD x LGD x EAD, precio del préstamo, provisiones), no solo para ordenar, así que se eligen los modelos sin ponderar. Para el umbral de decisión no hace falta ponderar: lo resuelve la matriz de costos.

## 6. Métricas

| Métrica | Qué mide | Campeón (test) |
|---|---|---|
| AUC | probabilidad de que un malo al azar tenga más PD que un bueno al azar | 0,78 |
| Gini | 2 x AUC - 1, la forma usual en bancos | 0,56 |
| KS | máxima distancia entre las distribuciones acumuladas de PD de buenos y malos | 0,49 |
| Brier | error cuadrático medio de la probabilidad (calibración + separación) | 0,066 |
| Curva de calibración | PD predicha contra impago observado por decil | `calibration.png` |

**Referencia: el "oráculo".** Como los datos son sintéticos, sabemos la PD oculta con la que el generador creó cada préstamo. Su AUC en el test es 0,73. Los modelos la superan porque ven el comportamiento reciente: esa PD se fija al otorgar el préstamo, mientras que un cliente que ya tiene 60 días de atraso o dejó de recibir su salario está mostrando cómo se está materializando ese riesgo. Por eso los modelos de comportamiento (*behavioural scoring*) superan a los de originación.

## 7. Umbral con matriz de costos

Aprobar a alguien que no paga cuesta mucho más (se pierde el capital) que rechazar a alguien que sí pagaría (se pierde el margen). Con costo 5 para un falso negativo y 1 para un falso positivo (configurable con `--cost-fn` y `--cost-fp`), se recorre el umbral en validación y se elige el de menor costo esperado. La teoría dice que con PDs calibradas el óptimo está cerca de 1 / (1 + 5) = 0,167; el elegido fue 0,165.

En el test, con ese umbral: se aprueba el 91 % de los clientes, se detecta el 42 % de los futuros impagos y la tasa de impago entre los aprobados baja de 8,4 % a 5,4 %.

## 8. Explicabilidad y equidad

- **SHAP (LightGBM).** Para cada cliente reparte la predicción (en log-odds) entre las features. Global: `shap_importance.png` (promedio del valor absoluto) y `shap_beeswarm.png` (dirección del efecto). Lo que más pesa: inestabilidad del ingreso, ingreso depositado, DTI y días de atraso actuales.
- **Razones por cliente.** `test_scores_explained.csv` trae para cada cliente su PD, su score (escala de puntos), la decisión y las 3 razones que más suben su riesgo, en lenguaje claro ("Inestabilidad del ingreso (6 meses)", "Dias de atraso actuales"). Con el scorecard, las razones son los puntos que el cliente pierde frente al mejor tramo de cada variable. Esto es lo que mostrará la vista "explicación de un cliente" del dashboard.
- **Equidad** (`fairness_*.csv`). Por región, rango de edad y género: tasa de impago, PD media, AUC, tasa de aprobación, falsos rechazos y la razón de aprobación contra el grupo mejor tratado (regla de los cuatro quintos: preocupa por debajo de 0,8). Resultados: por género 0,99; por edad la mínima es 0,92 (18-24 años, que también tienen más impago real); por región 0,89. Ningún grupo baja de 0,8. El AUC por grupo varía mucho, pero varios grupos tienen menos de 100 clientes, así que esa variación es sobre todo ruido. Género y región no entran al modelo, aunque pueden filtrarse a través de variables correlacionadas (ingreso, ocupación): por eso se audita el resultado y no solo las entradas.

## 9. Clasificador de movimientos

TF-IDF de n-gramas de caracteres (2 a 4, resisten errores de tipeo y truncamiento) y de palabras, más regresión logística multinomial ([ml/tx_classifier.py](../ml/tx_classifier.py)). Se entrena con 300.000 movimientos de los meses viejos y se prueba con 100.000 de los dos últimos. Métrica: macro-F1 (promedio del F1 de cada clase, para que "juegos de azar" pese igual que "alimentación").

| Test | Macro-F1 |
|---|---|
| Temporal (meses nuevos, mismos comercios) | 1,000 |
| Comercios nunca vistos (modelo diagnóstico sin el 20 % de los comercios) | 0,10 |

La lección está en la segunda fila. El generador usa unas pocas plantillas por categoría ("SUPER EL TREBOL {cantón}"), así que el modelo aprende un **catálogo de comercios**, no el significado de las palabras: si nunca vio "LOTERIA Y CHANCES", no tiene cómo saber que es juego de azar. Un 1,000 casi siempre indica que el problema es demasiado fácil o que hay fuga, nunca que el modelo es perfecto. En un banco real se mejora con un catálogo de comercios (códigos MCC), descripciones más variadas o embeddings de texto. `tx_classifier_errors.csv` muestra los errores típicos.

## 10. MLflow

Cada corrida queda registrada en `mlruns/mlflow.db` (SQLite, sin servidor). En el experimento `owllens-credit-risk` cada entrenamiento es una corrida padre con cuatro hijas (una por modelo): parámetros, métricas de validación y test, y los reportes y el modelo como artefactos. Así se puede comparar una corrida de hoy con la de la semana pasada y saber exactamente qué modelo produjo cada score (el `run_id` viaja dentro de `risk_champion.joblib`).

Airflow escribe en otro almacén (`mlruns/airflow/`) porque MLflow guarda rutas absolutas de artefactos, y `/opt/owllens/...` no existe en Windows (ni `C:/...` en Linux). La telemetría de MLflow está apagada: todo queda en tu computadora.

## 11. Tests

`tests/test_ml.py` (unos 40 segundos):

- KS, umbral de costos (coincide con la teoría), WoE monótono, IV de una variable de ruido cercano a 0, puntos del scorecard que suman el score, normalización de texto.
- Con un dataset pequeño construido con dbt: forma de la tabla de features, **ausencia de fuga de datos**, split sin clientes compartidos y entrenamiento de punta a punta.

## 12. Limitaciones y siguiente paso

- Con 10.000 clientes el test es chico (~85 impagos) y las diferencias entre modelos no son significativas.
- El generador no tiene ciclo económico: el split "solapado" no se ve afectado por una crisis. Con datos reales el split estricto sería obligatorio.
- Las PDs no se recalibraron (por ejemplo, con regresión isotónica). Están cerca de la tasa real, pero en producción se monitorearía.
- Semana 4: scoring por lotes de toda la cartera con `risk_champion.joblib`, y el dashboard con las vistas de morosidad, cartera con scores y explicación de un cliente.

## Preguntas de entrevista que cubre esta semana

- *¿Por qué no un split aleatorio?* Mezcla el futuro en el entrenamiento y, con clientes repetidos, deja que el modelo los memorice. Aquí inflaba el AUC de 0,78 a 0,90.
- *¿AUC o KS?* Miden lo mismo (separación); KS es el estándar histórico en bancos. Ninguno mide calibración: para eso Brier y la curva de calibración.
- *¿Ponderar clases?* Solo si mejora el ordenamiento; distorsiona las probabilidades. El umbral se resuelve con costos.
- *¿Por qué un scorecard si LightGBM existe?* Explicable punto por punto, estable, fácil de validar y de defender ante el regulador. Si el modelo complejo no gana con claridad, se queda el simple.
- *¿Cómo explicas una decisión a un cliente?* Razones principales (reason codes) a partir de SHAP o de los puntos perdidos.

---

## English summary

Week 3 adds two models, both trained locally and tracked in MLflow (SQLite store in `mlruns/`):

- **Credit risk model.** One row per client and observation month; target = any loan reaching 90+ days past due within the next 12 months. Features use only data before the observation date (payment history, bank-movement behaviour, the SCD2 client version valid at that date); an automated test recomputes them with all future facts deleted and requires identical values. Validation is out of time **and** client-disjoint: a time-only split let LightGBM memorise clients (train AUC 1.0, test 0.90); the honest test AUC is about 0.78-0.80, with a bootstrap 95% interval of about ±0.05. A WoE scorecard (tree-based monotonic binning, IV selection, PDO points table) and LightGBM perform the same within that interval. Class weighting did not improve AUC and inflated PDs (33% mean PD against 8% observed), so the unweighted models are kept. The decision threshold comes from a 5:1 cost matrix (0.165, close to the theoretical 1/6). SHAP gives global importance and per-client reason codes; a fairness report by region, age band and gender shows no group under the four-fifths rule.
- **Transaction classifier.** TF-IDF (character and word n-grams) + logistic regression: macro-F1 1.00 on new months but 0.10 on merchants never seen in training, because the synthetic descriptions come from a small merchant catalogue. The model learns merchants, not meaning; a real system would use merchant codes or richer text.

Run it with `.\owl ml`; see experiments with `.\owl mlflow-ui`.
