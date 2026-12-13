<!-- Logo: place it at docs/assets/owllens-logo.png and uncomment the next line -->
<!-- <p align="center"><img src="docs/assets/owllens-logo.png" width="180" alt="OwlLens"></p> -->

# OwlLens

**Ve el riesgo antes que nadie. · See risk before anyone else.**

[Español](#español) · [English](#english)

---

## Español

OwlLens es una plataforma de datos de riesgo crediticio para una entidad financiera **ficticia** de Costa Rica. Como el búho, que ve en la oscuridad, OwlLens busca detectar el riesgo de impago antes de que aparezca en los estados de cuenta.

El proyecto genera datos sintéticos de clientes, préstamos, pagos y movimientos bancarios; los procesa en un pipeline por capas (bronze, silver, gold); los modela en un esquema estrella con cubos OLAP de morosidad; y entrena un modelo que estima la probabilidad de incumplimiento de cada cliente, con explicaciones por cliente.

**Pregunta de negocio:** ¿a quién se le presta, con qué nivel de riesgo y cómo evoluciona la morosidad de la cartera por producto, segmento, región y mes?

> Los datos y el modelo son 100 % sintéticos y educativos. No es un sistema real de decisión de crédito ni asesoría financiera.

### Arquitectura

```
Generador Python ──> bronze (Parquet crudo) ──dbt──> silver (limpio) ──dbt──> gold (estrella + cubos)
                                                                                 │
                         Features de comportamiento <────────────────────────────┘
                                   │
                    Modelos (scorecard vs LightGBM, MLflow, SHAP)
                                   │
                     Scores por lotes ──> Dashboard Streamlit
```

Todo corre en local con DuckDB y Parquet, a costo cero. Orquestación con Airflow en Docker. AWS (S3, Athena) es opcional más adelante.

### Estado

| Semana | Objetivo | Estado |
|---|---|---|
| 1 | Generador de datos sintéticos, estructura del repo, capa bronze | Hecho |
| 2 | dbt (silver y gold), esquema estrella, cubos de morosidad, Airflow | Hecho |
| 3 | ML: clasificación de movimientos, modelo de riesgo, SHAP, MLflow | Pendiente |
| 4 | Scoring por lotes, dashboard, CI, documentación | Pendiente |

### Inicio rápido (Windows)

Requisitos: Python 3.11 y Git.

```powershell
git clone https://github.com/sebro08/owllens.git
cd owllens
.\owl setup        # crea .venv e instala dependencias
.\owl generate     # genera 10.000 clientes en data\bronze (~1-2 minutos)
.\owl dbt          # construye silver y gold con dbt y corre los tests de datos (~20 s)
.\owl test         # ejecuta los tests
```

`.\owl pipeline` hace `generate` + `dbt` de una vez. Para correrlo orquestado con Airflow en Docker: `.\owl airflow-up` y abre http://localhost:8080 ([orchestration/README.md](orchestration/README.md)).

`.\owl help` lista todas las tareas. En Linux o macOS: `make setup generate test`.

### Datos generados (capa bronze)

| Tabla | Granularidad | Filas aprox. (10k clientes) |
|---|---|---|
| `clients` | un cliente (con duplicados y ruido a propósito) | 10.040 |
| `client_updates` | un cambio de ingreso, estado civil o cantón | 1.850 |
| `loans` | un préstamo | 11.400 |
| `monthly_payments` | un préstamo por mes (36 meses) | 208.000 |
| `transactions` | un movimiento bancario (24 meses) | 7,25 millones |
| `products`, `branches`, `expense_categories`, `fx_rates` | catálogos | pequeñas |

Detalles del diseño del generador: [docs/generador.md](docs/generador.md).

### Capas silver y gold (dbt)

- **silver**: datos limpios en DuckDB (duplicados, formatos, monedas, valores atípicos marcados).
- **gold**: esquema estrella en Parquet (`data/gold`): `fact_loans`, `fact_monthly_payments`, `fact_transactions`, `dim_client` (SCD tipo 2), `dim_product`, `dim_branch`, `dim_expense_category`, `dim_date`.
- **cubos**: `cube_delinquency` (CUBE), `cube_vintage` (GROUPING SETS), `cube_portfolio` (ROLLUP).

Diseño y decisiones: [docs/modelo-datos.md](docs/modelo-datos.md).

### Estructura del repositorio

```
generator/      Generador de datos sintéticos (Python)
tests/          Tests automáticos
dbt/            Transformaciones silver y gold, tests y cubos
orchestration/  Airflow en Docker y el DAG del pipeline
ml/             Modelos de clasificación y riesgo (semana 3)
dashboard/      App de Streamlit (semana 4)
infra/          Infraestructura opcional en AWS (más adelante)
docs/           Documentación y decisiones de diseño
data/           Datos generados (no se suben a Git)
```

---

## English

OwlLens is a credit-risk data platform for a **fictitious** Costa Rican lender. Like an owl that sees in the dark, OwlLens aims to spot default risk before it shows up in the statements.

It generates synthetic clients, loans, payments and bank transactions; processes them through a medallion pipeline (bronze, silver, gold); models them as a star schema with delinquency OLAP cubes; and trains a model that estimates each client's probability of default, with per-client explanations.

**Business question:** who do we lend to, at what risk, and how does portfolio delinquency evolve by product, segment, region and month?

> Data and models are 100% synthetic and for education only. This is not a real credit decision system or financial advice.

### Quick start (Windows)

```powershell
git clone https://github.com/sebro08/owllens.git
cd owllens
.\owl setup
.\owl pipeline     # generator + dbt (silver, gold, data tests)
.\owl test
```

On Linux or macOS: `make setup generate test`.

### Tech stack

Python (numpy, pandas, pyarrow) · DuckDB · Parquet · dbt-core · Airflow (Docker) · scikit-learn · LightGBM · SHAP · MLflow · Streamlit. Everything runs locally at zero cost; AWS (S3, Athena) is an optional later step.

### Status

Week 1 (synthetic data generator, bronze layer) and week 2 (dbt silver and gold layers, star schema with an SCD type 2 client dimension, delinquency OLAP cubes, 100+ data tests, Airflow DAG in Docker) are done. Weeks 3-4 add ML and the dashboard. Design notes (Spanish): [docs/generador.md](docs/generador.md), [docs/modelo-datos.md](docs/modelo-datos.md).
