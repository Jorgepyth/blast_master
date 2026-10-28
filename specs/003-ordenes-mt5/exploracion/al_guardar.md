# Spec 003 — la orden al guardar el análisis

Generado por `al_guardar.py` (al lado de este archivo). **Decisión del usuario (2026-10-26): siempre a mercado al guardar; la orden límite a mitad de camino se registra en paralelo, sin operarla.**

Población: los 74 análisis con dirección según el edge manual (de 113 medibles), con ancla del 2026-05-26 al 2026-10-08; velas cortadas en 2026-10-16 12:00. Todo es in-sample.

Palabras: *precio de validación* = el objetivo; *precio de invalidación* = el stop; *entrada estructural* = el precio donde el objetivo queda a 2.2 veces la distancia del stop; *unidad de riesgo* = lo que se pierde si toca el stop (1% del balance, así que +1 unidad ≈ +1% del balance, sumado sin interés compuesto).

## 1. Por qué al guardar

La simulación original colocaba la orden en el ancla, antes de que existieran el objetivo y el stop. La regla actual (límite a mitad de camino, vence a las 4 h) daba ahí +32.1 unidades en 58 operaciones (+33.6 en 62 sin vencimiento, la cifra de la §1.1 del documento de entrada); calculada y enviada al guardar da +20.4 en 56. Al guardar, el precio estaba más allá de la entrada estructural en 1 de 74 análisis: por eso las propuestas 2, 3 y 4 hacen lo mismo en casi todos. Las secciones 2 a 4 incluyen los análisis retroactivos; la cifra realista, sin ellos, está en la §5.

## 2. Las cuatro propuestas, todas al guardar

| | 1. Límite a mitad de camino (regla actual del documento) | 2. Tabla literal, con orden stop | 3. Tabla literal, sin orden en ese caso | 4. Siempre a mercado |
|---|---|---|---|---|
| Operaciones | 56 | 74 | 73 | 74 |
| Canceladas porque el precio tocó el objetivo antes | 12 | 0 | 0 | 0 |
| Vencidas a las 4 h | 6 | 0 | 0 | 0 |
| Resultado total (unidades) | +20.4 | +22.0 | +21.5 | +22.0 |
| Después de costos estimados | +19.8 | +21.3 | +20.8 | +21.3 |
| Por operación | +0.37 | +0.30 | +0.29 | +0.30 |
| Operaciones ganadoras | 70% | 73% | 73% | 73% |
| Unidades ganadas por cada unidad perdida | 2.20 | 2.10 | 2.07 | 2.10 |
| Peor caída acumulada | −5.5 | −4.7 | −4.7 | −4.7 |
| Sin las 5 mejores operaciones | +13.3 | +15.4 | +14.9 | +15.4 |

- Tabla literal, con orden stop contra la regla actual: +1.5 unidades (rango probable -7.3 a +10.2).
- Tabla literal, sin orden en ese caso contra la regla actual: +1.0 unidades (rango probable -7.9 a +9.9).
- Siempre a mercado contra la regla actual: +1.5 unidades (rango probable -7.3 a +10.2).

## 3. Comparado con las operaciones reales

De los 74 análisis, el operador operó 28 (29 operaciones), con +6.2 unidades (foto del 19-10).

| | En los 28 operados | En los 46 no operados | Total |
|---|---|---|---|
| Operador | +6.2 | — | +6.2 |
| Límite a mitad de camino (regla actual del documento) | +9.6 | +10.8 | +20.4 |
| Siempre a mercado | +5.5 | +16.5 | +22.0 |

## 4. Siempre a mercado, si la orden sale más tarde

Precio de entrada = el del momento de enviar; si antes se tocó el objetivo o el stop, no hay orden.

**Decisión del usuario (2026-10-27): en los modos con confirmación, máximo 15 minutos para confirmar; después la orden vence sin enviarse y queda registrada con el motivo.** Hasta 30 minutos el resultado no cambia; a la hora cae a la mitad.

| Demora después de guardar | Operaciones | Sin orden (ya tocó un nivel) | Sin dato | Resultado total | Por operación | Diferencia contra enviar al guardar |
|---|---|---|---|---|---|---|
| 0 min | 74 | 0 | 0 | +22.0 | +0.30 | — |
| 5 min | 73 | 0 | 1 | +21.9 | +0.30 | -0.1 (rango probable -4.6 a +4.6) |
| 15 min | 71 | 3 | 0 | +24.2 | +0.34 | +2.2 (rango probable -4.2 a +9.3) |
| 30 min | 71 | 3 | 0 | +22.0 | +0.31 | -0.0 (rango probable -8.6 a +8.8) |
| 60 min | 68 | 6 | 0 | +10.9 | +0.16 | -11.1 (rango probable -23.0 a +0.4) |

## 5. Sin los análisis retroactivos (la cifra realista)

El sistema nunca opera un análisis retroactivo: se carga después de que pasó todo. Las secciones 2 a 4 incluyen 6 retroactivos recuperados con dirección; sin ellos quedan 68 análisis.

| | 1. Límite a mitad de camino (regla actual del documento) | 2. Tabla literal, con orden stop | 3. Tabla literal, sin orden en ese caso | 4. Siempre a mercado |
|---|---|---|---|---|
| Operaciones | 51 | 68 | 67 | 68 |
| Resultado total (unidades) | +13.9 | +15.6 | +15.1 | +15.6 |
| Después de costos estimados | +13.2 | +14.9 | +14.4 | +14.9 |
| Por operación | +0.27 | +0.23 | +0.23 | +0.23 |
| Operaciones ganadoras | 67% | 71% | 70% | 71% |
| Unidades ganadas por cada unidad perdida | 1.82 | 1.78 | 1.76 | 1.78 |
| Peor caída acumulada | −5.5 | −5.6 | −5.6 | −5.6 |

- Siempre a mercado contra la regla actual: +1.7 unidades (rango probable -6.6 a +10.2).
- En los 26 análisis que el operador operó: operador +2.2, límite a mitad de camino +6.9, siempre a mercado +3.1. En los 42 que no operó: límite +7.0, siempre a mercado +12.5.
- Siempre a mercado con demora después de guardar (resultado y operaciones): 0 min +15.6 (68); 5 min +15.2 (67); 15 min +16.8 (65); 30 min +17.3 (65); 60 min +6.3 (62).
- Análisis cuyo precio de validación no está del lado de la dirección del edge manual (o el de invalidación no está del lado contrario) al guardar: 0.
- Siempre a mercado, operaciones abiertas durante un fin de semana: 8 de 68; ganaron 5, perdieron 3, total +0.1.

## 6. Límites

- In-sample: son los mismos análisis con los que se diseñaron las Reglas 1+2; los números son optimistas.
- Sin los topes de riesgo (máximo 3 análisis a la vez, pérdida diaria y semanal) ni interés compuesto.
- Costos estimados con el spread supuesto de `kpis.py`, no medido; sin deslizamiento en las órdenes a mercado.
- Las velas de MetaTrader son precio de venta (bid): la simulación de órdenes límite es algo optimista.
- Rango probable = bootstrap pareado por análisis (`sim_lib.paired_delta`, 4000 remuestreos, seed 1).
- Sin dato: el precio tocó un nivel dentro de la vela que contiene el momento de enviar (ver `opcion_b.py`).

## 7. Cómo volver a correrlo

Desde la raíz de un checkout sin `.data/`, con el entorno conda `blast_master`; nunca el CLI. Los `.pkl` van fuera del repo (`OUT_DIR`): tienen datos del diario.

```
OUT_DIR=/tmp/x PYTHONPATH=. python specs/003-ordenes-mt5/exploracion/build_dataset_opcion_b.py
DATASET=/tmp/x/dataset_opcion_b.pkl PYTHONPATH=. python specs/003-ordenes-mt5/simulacion/v2_2026-10-16/run_all.py > /tmp/x/run_all_out.txt
DATASET=/tmp/x/dataset_opcion_b.pkl RUN_ALL_OUT=/tmp/x/run_all_out.txt PYTHONPATH=. python specs/003-ordenes-mt5/exploracion/opcion_b.py   # escribe opcion_b.md (no se commitea)
DATASET=/tmp/x/dataset_opcion_b.pkl RUN_ALL_OUT=/tmp/x/run_all_out.txt PYTHONPATH=. python specs/003-ordenes-mt5/exploracion/al_guardar.py
```
