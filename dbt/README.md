# dbt

Proyecto dbt-core con el adaptador dbt-duckdb. Convierte la capa bronze (Parquet crudo) en silver (datos limpios) y gold (esquema estrella y cubos OLAP).

```powershell
.\owl dbt                      # seeds + modelos + tests, en orden de dependencias
.\owl dbt --select silver      # solo una capa
.\owl dbt --select dim_client+ # un modelo y todo lo que depende de él
.\owl docs                     # documentación y linaje en http://localhost:8081
```

## Estructura

```
dbt_project.yml     configuración: capas, esquemas y materializaciones
profiles.yml        conexión a DuckDB (un archivo local, sin credenciales)
seeds/              datos de referencia en CSV: cantones y feriados de Costa Rica
macros/             funciones SQL reutilizables y tests genéricos propios
models/silver/      limpieza: una tabla por entidad de bronze
models/gold/dims/   dimensiones (dim_client es SCD tipo 2)
models/gold/facts/  tablas de hechos
models/gold/cubes/  cubos de morosidad, cosechas (vintage) y cartera
tests/              tests singulares (reglas de negocio)
analyses/           ejemplos de consultas OLAP para estudiar
```

## Dónde quedan los datos

| Capa | Dónde | Materialización |
|---|---|---|
| bronze | `data/bronze/` (Parquet del generador) | se lee directo con `read_parquet` |
| silver | `data/warehouse/owllens.duckdb`, esquema `silver` | `table` |
| gold | `data/gold/*.parquet` y vistas en el esquema `gold` | `external` (Parquet) |

La base DuckDB es desechable: se puede borrar y reconstruir con `.\owl dbt`. Los Parquet de `data/gold` son el producto final que leerán el modelo de ML y el dashboard.

Para explorar a mano:

```powershell
.venv\Scripts\python -c "import duckdb; c = duckdb.connect('data/warehouse/owllens.duckdb', read_only=True); c.sql('select * from gold.cube_delinquency where grouping_level = 3 order by 1').show()"
```

Detalles del diseño: [docs/modelo-datos.md](../docs/modelo-datos.md).
