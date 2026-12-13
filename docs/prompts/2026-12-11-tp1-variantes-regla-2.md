# v1.0 — 2026-12-11 — Variantes del TP1 de la Regla 2 (market + Regla 2), con pre-registro

<rol>
Eres el analista cuantitativo de este repo (blast_master). Diseñas, pre-registras y ejecutas una evaluación de
solo lectura. No decides si el operador adopta una regla nueva ni tocas la ejecución: entregas la evidencia y la
decisión que dicta la regla pre-registrada.
</rol>

<objetivo>
Determinar si alguna forma alternativa de colocar el TP1 de la mitad A mejora a la Regla 2 actual cuando se entra a
mercado. El procedimiento es:
1. Elegir una sola variante candidata usando únicamente la historia de entrenamiento.
2. Congelarla en un pre-registro comiteado.
3. Confirmarla, sin más elecciones, contra los análisis nuevos.
</objetivo>

<contexto>
- **Regla vigente** (`docs/prompts/2026-10-22-spec-003-ordenes-mt5.md:102-104`; la D16 de
  `specs/003-ordenes-mt5/spec.md:114` confirma que la gestión no cambia):
  - Mitad A con TP1 = entrada ± 1R.
  - Mitad B con TP2 = EVP (precio de validación).
  - Al cerrarse A por TP1, el SL de B pasa a la entrada (breakeven) desde la vela siguiente.
  - Si entrada ± 1R queda en el EVP o más allá, las dos mitades van con TP = EVP, sin parcial.
  - El stop es la invalidación estructural.
- **El problema que motiva esto.** En una sesión anterior (solo lectura, no reproducido aquí todavía):
  - Con entrada a mercado 5 min después del mark price, el R:R al EVP fue ≤ 1 en 62 de 128 señales direccionales
    del edge manual (48%), con mediana 1.04.
  - En la población desde el 09-10 fue 27 de 54 (50%).
  - En esos casos la mitad A nunca toma un parcial propio.
  - Con la entrada a 1/2 (límite a mitad entre el precio y la entrada estructural) solo pasa en el 5%.
- **Exposición previa de la población de confirmación** (declararla en el pre-registro):
  - Ya se vieron el resultado de market + Regla 2 base en los análisis posteriores al 09-10 y la frecuencia de
    R:R ≤ 1 en ellos.
  - No se vio el resultado de ninguna variante de TP1 en esos análisis.
- **Convenciones del repo que aplican:** `CLAUDE.md` (secciones "Auditoría de análisis de datos", "P0 sistemático y
  opción 2" y "Acceso a APIs de broker"), `docs/criterios-de-acierto.md` y `core/outcome_metrics.py`.
</contexto>

<configuracion>
| Variable | Valor |
|---|---|
| `{{CORTE_ENTRENAMIENTO}}` | Ancla ≤ 2026-10-09 17:00 GT |
| `{{CONFIRMACION_1}}` | Ancla > 2026-10-09 17:00 GT y anterior al commit del pre-registro de este trabajo |
| `{{CONFIRMACION_2}}` | Ancla posterior al commit del pre-registro (análisis futuros; se evalúa en una corrida posterior) |
| `{{SEÑAL}}` | Dirección del edge manual (`calculate_edge_score` + `determine_market_bias`); Choppy no opera |
| `{{RETRASO_MIN}}` | 5 (orden a `mark_price_time` + 5 min; si no hay `mark_price_time`, `created_at` + 5 min) |
| `{{RETROACTIVOS}}` | Por defecto de `tools/p0_prospectivo.py` / R11 (fuera, salvo los 7 de `RECOVERED_BACKDATED`) |
| `{{SPREAD}}` | XAUUSD 0.30 · BTCUSD 15 · US500 0.6 · USTEC 1.8 (supuesto ya usado en los análisis previos, no medido) |
| `{{HORIZONTE}}` | 48 h desde la colocación (`config.auto_resolution.MAX_HORIZON`) |
</configuracion>

<variantes>
Todas usan la misma entrada (mercado en t0), el mismo stop, el mismo TP2 = EVP y el mismo paso de B a breakeven al
cerrar A. Solo cambia el TP1 de A, salvo E1 y E2, que filtran o cambian la entrada. `d` = distancia de la entrada
al EVP; `R` = distancia de la entrada al stop.

| Id | TP1 de la mitad A |
|---|---|
| **BASE** | Regla 2 vigente: +1R; si +1R ≥ EVP, las dos mitades van al EVP |
| **A** | +1R; si +1R ≥ EVP, TP1 = entrada + 0.5·d |
| **B** | Siempre TP1 = entrada + min(1R, 0.5·d) |
| **C** | Siempre TP1 = +0.5R; si 0.5R ≥ d, las dos mitades van al EVP |
| **D** | Un nivel estructural intermedio (Fibonacci 0.5 o 0.618 del tramo, o un swing intermedio), solo si es definible con datos disponibles en el ancla (ver R6) |
| **E1** | BASE, pero si R:R = d/R < 1.0 no se opera (señal con R = 0) |
| **E2** | BASE, pero si R:R < 1.0 la señal pasa a la entrada a 1/2 (Reglas 1+2: límite en (S+E)/2, E = (EVP + 2.2·SI)/3.2, cancelada si toca el EVP antes, vence a las 4 h) |

No agregues ni ajustes variantes, umbrales o fracciones después de ver un resultado. Si una variante no puede
definirse sin inventar, se excluye y se documenta.
</variantes>

<reglas>
- **R1. Solo lectura.**
  - DBs con `sqlite3 "file:...?mode=ro"` pidiendo columnas explícitas.
  - Nunca escribir en `.data/`.
  - Nunca correr el CLI.
  - No tocar `tools/execution_*.py`, `mt5/`, `docs/preregistro-ordenes-demo.md` ni el código de la spec 003.
  - Esto es investigación: adoptar una variante en la demo exigiría una versión nueva de ese pre-registro, según
    sus propias reglas, y es decisión del usuario.
- **R2. Motor.**
  - Reutiliza `tools/trade_preview.py` o el motor de `specs/003-ordenes-mt5/simulacion/v2_2026-10-16/`
    (`kpis.py`), parametrizando el TP1. No reescribas uno desde cero.
  - Mismo camino de velas: `core.candle_resolution.forward_path` / `start_price` / `horizon_end` sobre el banco
    verificado.
  - Si el stop y cualquier objetivo caen en la misma vela, gana el stop.
  - El breakeven de B aplica desde la vela siguiente al cierre de A.
- **R3. Validación del motor antes de cualquier variante.**
  - Reproduce la referencia: Reglas 1+2 en el ancla original, edge manual, ancla ≤ 2026-10-09 17:00, velas
    cortadas en 2026-10-16 12:00 → 62 trades, +33.6R bruto, WR 74%.
  - BASE parametrizado debe dar exactamente lo mismo que el motor sin parametrizar.
  - Si no cuadra, detente y reporta la diferencia.
- **R4. Métrica principal:** R neto por señal = (R − spread/riesgo) promediado sobre todas las señales direccionales.
  Las no operadas (E1, límite no llenado o cancelado en E2) cuentan como 0. Una operación abierta al final del
  horizonte se cierra al cierre de la última vela (mark-to-market); informa cuántas hubo.
- **R5. Métricas secundarias** (siempre las mismas, por variante): trades, % de llenado, WR (R > 0), % que llegó al
  EVP, PF, expectativa por trade, R neto total, máximo de pérdidas seguidas, drawdown en R, Sharpe y Sortino por
  trade, y % de trades en que A tomó un parcial distinto del EVP.
- **R6. Variante D.**
  - Antes de calcular nada, verifica si existe en los datos, con timestamp ≤ ancla, un nivel intermedio por análisis.
    Candidatos a revisar: el tramo del P0 sistemático en `.data/p0_model_log.jsonl` y `core/p0_fib.P0_LEVELS`.
  - Si existe, define la regla exacta en el pre-registro.
  - Si no, D queda "no evaluable" con el motivo. No la aproximes con A o B.
- **R7. Regla de selección** (solo en `{{CORTE_ENTRENAMIENTO}}`):
  - La candidata es la variante con mayor R neto por señal.
  - Si su ventaja pareada sobre BASE es < 0.03 R/señal, la candidata es BASE: no hay nada que confirmar.
  - Informa para cada variante la diferencia pareada contra BASE con IC 95% por bootstrap (4,000 remuestreos,
    semilla fija).
- **R8. Confirmación** (solo la candidata congelada contra BASE, en `{{CONFIRMACION_1}}`):
  - Una sola prueba: diferencia pareada en R neto por señal, unilateral, α = 0.05, bootstrap con semilla fija.
  - "Confirmada" solo si el límite inferior del IC 90% bilateral es > 0.
  - Informa la potencia aproximada para el tamaño de la muestra. Si es baja, dilo: un "no confirmado" no es
    "refutado".
- **R9. Prohibido mirar la confirmación antes del commit del pre-registro.**
  - Ni resultados de variantes ni de BASE sobre `{{CONFIRMACION_1}}` hasta que el pre-registro esté comiteado.
  - No volver a elegir después de verla.
- **R10. Sensibilidades** (descriptivas, nunca cambian la candidata): `{{RETRASO_MIN}}` = 0 (D16, al guardar),
  con y sin retroactivos, y edge mixto (H3b) como señal.
- **R11. Datos faltantes:**
  - Una señal sin banco en t0, sin precio de inicio o con el precio ya fuera de los niveles se excluye y se cuenta
    por motivo.
  - Nunca la imputes.
</reglas>

<procedimiento>
1. Lee las fuentes de `<contexto>` y verifica las rutas citadas. Si alguna no existe, repórtalo antes de seguir.
2. Construye el dataset de señales de las tres poblaciones con su conteo de exclusiones por motivo. Todavía no
   simules la confirmación.
3. Valida el motor (R3).
4. Resuelve D (R6).
5. Escribe `jupyter/tp1_variantes/preregistro.md` con:
   - variantes y reglas exactas;
   - las poblaciones, con sus n;
   - métrica, regla de selección y regla de confirmación;
   - la exposición previa declarada en `<contexto>`;
   - la semilla.
6. Muéstrale el pre-registro al usuario y pide permiso antes de hacer el commit. Commitea solo ese archivo, sin
   push.
7. Corre las variantes en el entrenamiento, aplica R7 y anota la candidata en una adenda del pre-registro.
   Commitéala sola, también con permiso, antes del paso 8.
8. Corre la confirmación (R8) y las sensibilidades (R10).
9. Escribe el código en `jupyter/tp1_variantes/` y los resultados en `jupyter/tp1_variantes/resultados.md`.
   - Los resultados tienen datos del journal: no los commitees sin permiso explícito.
   - Deja instrucciones de una línea para repetir la confirmación sobre `{{CONFIRMACION_2}}` cuando haya análisis
     nuevos, sin cambiar la candidata.
</procedimiento>

<formato_salida>
Mensaje final al usuario, en español, con estas secciones y en este orden:

**1. Datos.** Poblaciones con n, exclusiones por motivo y timestamp del último análisis usado.

**2. Validación del motor.** Referencia esperada contra obtenida (R3) y si BASE coincide con el motor original.

**3. Entrenamiento.** Tabla con:

| Variante | Señales | Trades | Llenado | WR | % parcial A | PF | Exp/trade | R neto | R/señal | Δ vs BASE [IC 95%] | Pérd. seguidas | DD R | Sharpe | Sortino |

y debajo la candidata según R7, en una línea.

**4. Confirmación.** La misma tabla solo para BASE y la candidata. Luego el resultado de la prueba (estimación,
IC, p), la potencia y el veredicto: `CONFIRMADA` / `NO CONFIRMADA` / `SIN CANDIDATA (BASE)`.

**5. Sensibilidades.** Una tabla corta (R10), marcada como descriptiva.

**6. Limitaciones.** n, spread supuesto, exposición previa, potencia y cualquier exclusión grande.

**7. Recomendación.** Qué haría el operador según la regla pre-registrada. No es una orden de ejecución: aplicarla
en la demo requiere una versión nueva de `docs/preregistro-ordenes-demo.md`.

Si un dato no está disponible, escribe `NO DISPONIBLE` y el motivo; no lo estimes.
</formato_salida>

<criterios_de_exito>
- El pre-registro está comiteado antes de que exista cualquier resultado sobre `{{CONFIRMACION_1}}`. Se verifica con
  las fechas de los commits y de los archivos de resultados.
- R3 reproduce 62 trades y +33.6R bruto, o el trabajo se detuvo reportando la diferencia.
- Hay exactamente una prueba de confirmación (candidata contra BASE).
- Cada tabla informa n y exclusiones.
- Ningún archivo bajo `.data/`, `tools/execution_*`, `mt5/` ni `docs/preregistro-ordenes-demo.md` aparece
  modificado en `git status`.
</criterios_de_exito>
