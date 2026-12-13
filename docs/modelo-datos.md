# Modelo de datos (semana 2)

Este documento explica cómo se transforman los datos de bronze a gold y por qué. Sirve para estudiar y para responder preguntas en una entrevista.

## Flujo

```
bronze (Parquet crudo)  --dbt-->  silver (limpio, en DuckDB)  --dbt-->  gold (estrella + cubos, Parquet)
```

Es **ELT**: los datos se cargan primero tal cual (bronze) y se transforman después con SQL dentro del motor (DuckDB), en lugar de limpiarlos con Python antes de cargarlos (ETL). dbt aporta el orden de ejecución (a partir de `ref()`), los tests, la documentación y el linaje.

## Silver: limpieza

Una tabla por entidad. Cada problema que el generador metió a propósito tiene una regla:

| Problema | Regla en silver |
|---|---|
| Filas duplicadas | `select distinct`; un test `unique` lo comprueba |
| Provincia escrita a mano (`SAN JOSE`, ` San José `) | se compara sin tildes, mayúsculas ni espacios contra la lista de provincias del seed `cr_cantons` |
| Fecha `DD/MM/YYYY` | `try_strptime` con los dos formatos |
| Teléfono en varios formatos | solo dígitos, se quita el `506`, formato `####-####` |
| Ingreso con ceros de más (x100) | si es más de 20 veces la mediana de su ocupación y moneda, se divide entre 100 y se marca `is_income_corrected` |
| Ingreso u ocupación faltante | ingreso NULL con `is_income_missing`; ocupación `unknown` |
| `amount_paid` nulo | queda NULL con `is_amount_paid_missing` (no se inventan pagos) |
| Débito con signo negativo | valor absoluto y `is_sign_corrected` |
| Monto atípico (x50) | `is_amount_outlier` si supera 20 veces la mediana del propio cliente en esa categoría; se marca, no se borra |
| Montos en USD | columnas `*_crc` con el tipo de cambio del mes (`fx_rates`) |

Principio: **marcar en lugar de borrar o inventar.** Así el analista decide y el modelo de ML puede usar las marcas.

## Gold: esquema estrella

```
                 dim_date
                    |
dim_product -- fact_loans ------------- dim_client (SCD2)
     |                                   /     |
     +------ fact_monthly_payments -----+      |
                    |                          |
               dim_branch            fact_transactions -- dim_expense_category
```

| Tabla | Granularidad (una fila por...) |
|---|---|
| `fact_loans` | préstamo, al desembolso |
| `fact_monthly_payments` | préstamo y mes (snapshot periódico) |
| `fact_transactions` | movimiento bancario (Parquet particionado por año y mes) |
| `dim_client` | versión de un cliente (SCD tipo 2) |
| `dim_product`, `dim_branch`, `dim_expense_category`, `dim_date` | producto, sucursal, categoría, día |

**Llaves.** `dim_client` usa una llave sustituta (`client_sk`, un hash de `client_id` y `valid_from`) porque un mismo cliente tiene varias filas. Las otras dimensiones usan su código natural (`PRD-VEH-USD`, `BR001`) porque es corto y no cambia; `dim_date` usa `date_key = YYYYMMDD`.

### SCD tipo 2 en `dim_client`

Cuando cambia el ingreso, el estado civil o el cantón de un cliente, no se sobrescribe la fila: se cierra la versión anterior (`valid_to`) y se abre una nueva (`valid_from`). Cada hecho se une a la versión vigente en su fecha:

```sql
on f.client_id = d.client_id
and f.fecha >= d.valid_from
and f.fecha <  d.valid_to
```

¿Por qué importa? Si un cliente subió su ingreso en 2026, un pago de 2024 debe verse con el ingreso de 2024. Con SCD tipo 1 (sobrescribir) los análisis históricos y el modelo de riesgo usarían información del futuro: es fuga de datos.

Detalles: la primera versión empieza en 1900-01-01 para que todo hecho encuentre versión; la vigente termina en 9999-12-31 y tiene `is_current = true`. Un test singular revisa que no haya huecos ni solapes y que cada cliente tenga una sola versión vigente.

## Cubos OLAP

| Cubo | Técnica | Pregunta |
|---|---|---|
| `cube_delinquency` | `GROUP BY mes, CUBE(producto, segmento de ingreso, región)` | ¿qué porcentaje de la cartera activa está en mora de 30, 60 y 90 días, en cualquier combinación de dimensiones? |
| `cube_vintage` | `GROUPING SETS` | de los préstamos desembolsados en un mes, ¿qué porcentaje ha caído en mora tras N meses? |
| `cube_portfolio` | `ROLLUP(tipo de producto, producto)` | ¿cómo evolucionan el saldo al día, en atraso, en mora, castigado y los desembolsos? |

- **CUBE** calcula todas las combinaciones (con 3 dimensiones, 2^3 = 8 agrupaciones) en una sola pasada.
- **ROLLUP** calcula subtotales siguiendo una jerarquía (producto, tipo de producto, total). Subir de nivel es *roll-up*; bajar es *drill-down*.
- **GROUPING SETS** calcula solo las agrupaciones que pides; es más barato que CUBE.
- La función `grouping()` distingue un NULL real de un subtotal. En los cubos el subtotal se muestra como `Total` y `grouping_level` cuenta cuántas dimensiones se agregaron.

La tasa de mora se calcula por saldo (`saldo en mora / saldo activo`), que es lo habitual en riesgo, y también por número de préstamos. Ejemplos de consultas: [dbt/analyses/olap_examples.sql](../dbt/analyses/olap_examples.sql).

## Calidad de datos

`.\owl dbt` corre más de 100 tests:

- **Genéricos de dbt:** `unique`, `not_null`, `accepted_values`, `relationships` (integridad referencial entre hechos y dimensiones).
- **Genéricos propios** (`macros/tests/`): `non_negative`, `between`, `unique_combination` (granularidad de una tabla).
- **Singulares** (`tests/`): reglas SCD2, cuadre del total del cubo contra el hecho, silver no pierde clientes, y la tasa de impago entre 5 % y 10 %.

Ese último recalcula la tasa desde gold, sin usar la verdad del generador: con 10.000 clientes da 6,45 %. El generador reporta 6,96 % porque su población elegible se define con el estado interno de la simulación; la diferencia viene de esa definición, y las dos quedan dentro del rango del plan.

## Particionado y tamaño

`fact_transactions` (unos 7,2 millones de filas) se escribe en `data/gold/fact_transactions/year=YYYY/month=M/`. Una consulta que filtra un mes solo lee esa carpeta. En Athena eso reduce los datos escaneados y por tanto el costo.

## Tiempos de referencia (10.000 clientes)

| Paso | Tiempo aprox. |
|---|---|
| Generador | 1 minuto |
| `dbt build` completo (122 modelos y tests) | 20 segundos |
