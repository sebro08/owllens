# Generador de datos sintéticos

Este documento explica cómo funciona el generador (`generator/`) y por qué se diseñó así. Sirve para estudiar y para responder preguntas en una entrevista.

## Cómo se ejecuta

```powershell
.\owl generate                                # configuración por defecto
.\owl generate --clients 2000 --tx-months 6   # versión pequeña y rápida
.\owl generate --seed 7                       # otro dataset, igual de reproducible
```

Flags disponibles: `--data-dir`, `--seed`, `--clients`, `--tx-months`, `--default-rate`. El resto de parámetros vive en `generator/config.py`.

Cada ejecución borra y vuelve a crear `data/bronze` y `data/ground_truth`.

## Reproducibilidad

Con la misma configuración y la misma semilla, los archivos Parquet salen idénticos byte a byte (hay un test que lo comprueba).

La semilla no se usa directamente. Se crea un `numpy.random.SeedSequence` y se divide en flujos independientes: uno para clientes, otro para préstamos, otro para la simulación de pagos, otro por cada mes de movimientos, etc. Así, cambiar el número de meses de movimientos no cambia los clientes ni los préstamos.

## La historia detrás de los datos

Los datos no son números al azar: siguen una historia coherente para que el modelo de riesgo tenga algo real que aprender.

1. **Clientes.** Cada cliente tiene provincia y cantón de Costa Rica (con pesos aproximados de población), edad, ocupación, ingreso según la ocupación, antigüedad laboral y estado civil. También tiene rasgos ocultos que no se publican en bronze: volatilidad del ingreso (alta en trabajadores independientes), propensión a juegos de azar y a endeudarse con otras entidades.
2. **Préstamos.** El 85 % de los clientes tiene al menos un préstamo (personal, vehicular, hipotecario o tarjeta). Montos, plazos y tasas dependen del producto. La cuota se calcula con la fórmula de anualidad y se limita a una parte del ingreso; un 6 % de los préstamos se otorgó con una carga muy alta (mala colocación, más riesgo). Los préstamos vehiculares e hipotecarios pueden estar en dólares.
3. **Riesgo latente.** Cada préstamo recibe una probabilidad de caer en mora grave en 12 meses (`latent_pd_12m`). Es una función logística de la relación deuda-ingreso, el ingreso, la antigüedad laboral, la volatilidad del ingreso, la edad, el producto y el comportamiento de gasto, más ruido que ningún modelo puede explicar.
4. **Simulación de pagos.** Mes a mes, cada préstamo puede pagar a tiempo, pagar con 1 a 29 días de atraso, olvidar una cuota y ponerse al día, o entrar en mora y avanzar 30 → 60 → 90 → … días. Desde 30 días se cura con 35 % de probabilidad y desde 60 con 15 %. A los 210 días se castiga (`charged_off`). También hay pagos parciales y cancelaciones anticipadas.
5. **Movimientos bancarios.** Cada cliente tiene 20 a 40 movimientos por mes: depósitos de salario (quincenales para asalariados, irregulares para independientes), SINPE Móvil, alquiler, supermercado, transporte, servicios, salud, ocio, juegos de azar y pagos a otras deudas. Las descripciones usan comercios inventados.
6. **Señal de comportamiento.** De 3 a 6 meses antes de caer en mora, el ingreso del cliente baja o desaparece y aumentan los juegos de azar y los pagos a otras deudas. Un 4 % de los clientes buenos también pasa por una mala racha, para que la señal sea útil pero no perfecta.

## Definición de impago y calibración

- **Fecha de observación:** 2025-12-01.
- **Impago:** el préstamo llega a 90 o más días de atraso dentro de los 12 meses siguientes a la fecha de observación.
- **Población:** préstamos abiertos en la fecha de observación que aún no estaban en 90+.

El intercepto de la función logística se calibra solo (unas pocas iteraciones de simulación) hasta que la tasa de impago queda en el objetivo, 7 % por defecto. Con la configuración por defecto sale 6,96 %.

Para la fase de ML, las variables de comportamiento solo deben usar información anterior a la fecha de observación. Usar datos posteriores sería fuga de datos (*data leakage*).

## Ruido controlado

Para que la capa silver tenga trabajo real de limpieza, el generador mete errores conocidos (tasas en `NoiseConfig`):

| Problema | Tabla | Tasa |
|---|---|---|
| Filas duplicadas exactas | clients, monthly_payments, transactions | 0,4 % |
| Ingreso faltante | clients | 2 % |
| Ocupación faltante | clients | 1,5 % |
| Ingreso con ceros de más (x100) | clients | 0,2 % |
| Provincia escrita a mano (`SAN JOSE`, ` San José `) | clients | 6 % |
| Fecha de nacimiento en formato `DD/MM/YYYY` | clients | 5 % |
| Teléfono en varios formatos | clients | 20 % |
| `amount_paid` nulo | monthly_payments | 0,4 % |
| Descripción en minúsculas, con espacios de más o truncada | transactions | 6 % |
| Débito con signo negativo | transactions | 0,2 % |
| Monto atípico (x50) | transactions | 0,05 % |

Además, `monthly_income` de los clientes que cobran en dólares viene en USD (`income_currency`), y hay una tabla `fx_rates` con el tipo de cambio mensual para convertir.

## Estructura de salida

```
data/
  bronze/
    clients/clients.parquet
    client_updates/client_updates.parquet     # base para la dimensión SCD tipo 2
    loans/loans.parquet
    products/ branches/ expense_categories/ fx_rates/
    monthly_payments/year=2026/month=11/part-0.parquet
    transactions/year=2026/month=11/part-0.parquet
    _manifest.json                            # configuración, calibración y conteos
  ground_truth/                               # SOLO para validar, nunca como variable del modelo
    loan_risk.parquet
    client_traits.parquet
```

Las tablas grandes se particionan por año y mes al estilo Hive (`year=…/month=…`). Así, una consulta que filtra un mes solo lee esa carpeta, lo que en Athena reduce el costo por datos escaneados.

## Consultar con DuckDB

```python
import duckdb
duckdb.sql("""
    select category, count(*) as n
    from read_parquet('data/bronze/transactions/*/*/*.parquet', hive_partitioning = true)
    where year = 2026 and month = 11
    group by 1 order by 2 desc
""").show()
```

## Simplificaciones conocidas

- La tarjeta de crédito se modela como un préstamo con cuota fija, no como una línea revolvente.
- El saldo de un préstamo en mora no acumula intereses moratorios.
- Los préstamos desembolsados antes de la ventana de historia se asumen al día al inicio de la ventana.
- Los nombres de personas y comercios son inventados; las cédulas y teléfonos son falsos.
