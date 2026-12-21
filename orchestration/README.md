# Orquestación

Airflow 3 en Docker con un DAG (`owllens_pipeline`) que corre el pipeline completo:

```
generate_bronze -> prepare_folders -> dbt_seed -> dbt_build_silver -> dbt_build_gold -+-> dbt_docs_generate
                                                                                      +-> ml_transaction_classifier
                                                                                      +-> ml_features -> ml_train_risk_model -> ml_batch_scoring
```

## Uso

Requisito: Docker Desktop abierto.

```powershell
.\owl airflow-up      # construye la imagen (la primera vez tarda unos minutos) y arranca Airflow
```

1. Abre http://localhost:8080 (en local no pide usuario).
2. Activa el DAG `owllens_pipeline` y pulsa *Trigger*. Puedes cambiar `clients` y `seed` en el formulario.
3. Mira cada tarea en la vista *Grid*; los logs muestran la salida del generador y de dbt.

```powershell
.\owl airflow-down    # detiene el contenedor
```

## Decisiones

- **Una sola imagen con `airflow standalone`.** Scheduler, interfaz web y procesador de DAGs en un contenedor, con SQLite como base de metadatos. Suficiente para una laptop; en producción se separan los servicios y se usa PostgreSQL.
- **Entorno virtual aparte para el pipeline** (`/opt/owl-venv`). Airflow fija versiones de muchas librerías; si dbt se instalara en el mismo entorno podría haber conflictos. Así cada uno tiene sus dependencias.
- **El repositorio se monta como volumen** en `/opt/owllens`: si editas un DAG, un modelo dbt o el generador, Airflow usa la versión nueva sin reconstruir la imagen. Solo hay que reconstruir si cambia `requirements.txt` (la semana 3 lo cambió: la primera vez después de actualizar, `.\owl airflow-up` reconstruye la imagen con las librerías de ML).
- **Una capa por tarea.** Si los tests de silver fallan, gold no se construye y la tarea en rojo dice dónde se rompió.
- **ML después de gold, en paralelo.** Las tareas de ML solo leen los Parquet de gold, así que pueden correr a la vez que la documentación de dbt. Sus experimentos van a `mlruns/airflow/`, separados de los de Windows (`mlruns/mlflow.db`), porque MLflow guarda rutas absolutas y las de dentro del contenedor no existen en Windows. Las métricas se ven con `.venv\Scripts\python -m mlflow ui --backend-store-uri sqlite:///mlruns/airflow/mlflow.db`; los gráficos de esas corridas no abren desde Windows (rutas de Linux), pero los mismos reportes quedan en `data/ml/reports/`.
- **Scoring al final.** `ml_batch_scoring` usa el modelo que acaba de entrenar `ml_train_risk_model` y escribe `data/scores`, que es lo que lee el dashboard. La semana 4 agregó Streamlit y Plotly a `requirements.txt`, así que la primera vez `.\owl airflow-up` reconstruye la imagen.
- **`max_active_runs=1`.** DuckDB admite un solo proceso escribiendo a la vez.
- **Sin programación (`schedule=None`).** Los datos son sintéticos, no llegan datos nuevos; se ejecuta a mano. Con datos reales se pondría, por ejemplo, `@daily`.

Nota: si corres el DAG en Docker y después `.\owl dbt` en Windows, el segundo reconstruye todo; no los corras a la vez porque los dos escriben en el mismo archivo DuckDB.
