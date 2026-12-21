# OwlLens en una página

**Plataforma de datos y modelo de riesgo de crédito para una entidad financiera ficticia de Costa Rica.** Todo local, a costo cero, con datos 100 % sintéticos. Repositorio: github.com/sebro08/owllens.

## Problema

¿A quién se le presta, con qué riesgo, y cómo evoluciona la morosidad de la cartera por producto, segmento, región y mes? Y para cada cliente con un préstamo activo: ¿qué probabilidad tiene de llegar a 90 días de atraso en los próximos 12 meses, y por qué?

## Arquitectura

```
Generador Python -> bronze (Parquet) -> dbt -> silver (DuckDB) -> dbt -> gold (estrella + cubos OLAP, Parquet)
                                                                            |
                                  features sin fuga -> scorecard vs LightGBM (MLflow, SHAP)
                                                                            |
                                         scoring mensual de la cartera (Parquet) -> dashboard Streamlit
Orquestación: Airflow en Docker.  Calidad: 100+ tests de datos en dbt y 34 tests de Python en CI (GitHub Actions).
```

- **Datos:** 10.000 clientes, 11.400 préstamos, 208.000 pagos mensuales y 7,25 millones de movimientos, con ruido a propósito (duplicados, formatos, monedas, valores atípicos) y una tasa de impago de 8 %.
- **Modelado:** esquema estrella con `dim_client` SCD tipo 2; cubos con `CUBE`, `ROLLUP` y `GROUPING SETS` (morosidad, cartera, cosechas).
- **ML:** una fila por cliente y mes de observación; objetivo 90+ días de atraso en 12 meses; features de pagos, comportamiento bancario y la versión del cliente vigente en esa fecha.
- **Producto:** scoring por lotes con versión del modelo y motivos por cliente; dashboard con tres vistas (morosidad, cartera con scores, explicación de un cliente).

## Resultados

- AUC en test de 0,78 a 0,80 para scorecard y LightGBM (intervalo de 95 % de ±0,05): empatan, así que el scorecard es defendible por ser explicable. KS 0,46 a 0,49.
- Umbral por matriz de costos 5:1: PD de 0,165, cerca del óptimo teórico de 1/6.
- Cartera de diciembre 2026: 4.736 clientes puntuados, PD media 7,1 %, 335 incumplimientos esperados, 228 en alerta temprana.
- Equidad: ningún grupo de región, edad o género por debajo de la regla de cuatro quintos en aprobación.

## Aprendizajes

1. **La validación decide si el número es verdad.** Un split solo por tiempo dejó que LightGBM memorizara clientes (AUC de entrenamiento 1,0 y de test 0,90 falso). Separando también por cliente bajó a 0,78, el valor honesto.
2. **Fuga de datos se prueba, no se supone.** Un test recalcula las features borrando todo lo posterior a la fecha de observación y exige valores idénticos.
3. **Ponderar clases no mejoró el AUC e infló las PDs** (33 % frente a 8 % real). El desbalance se resuelve mejor con el umbral de costos.
4. **El mismo código para entrenar y puntuar** evita el *training-serving skew*; la versión con hash en cada score da trazabilidad.
5. **Un clasificador de texto con F1 de 1,00 puede no servir:** con comercios nunca vistos bajó a 0,10. Aprendió nombres de comercios, no significado.

## Temas que puedo explicar

Modelado dimensional y SCD2, granularidad de hechos, OLAP (drill-down, roll-up, CUBE), Parquet y particionado, ELT y arquitectura medallion, orquestación y calidad de datos, AUC frente a KS, calibración, desbalance, umbral por costos, fuga de datos, validación temporal, SHAP, scorecards y por qué la banca exige modelos interpretables.

*Stack:* Python, DuckDB, Parquet, dbt, Airflow, scikit-learn, LightGBM, SHAP, MLflow, Streamlit, Plotly, GitHub Actions.
