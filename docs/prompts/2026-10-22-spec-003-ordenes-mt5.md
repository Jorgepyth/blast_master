# Spec 003 — Ejecución automática de órdenes en MT5 (Reglas 1+2)

**Versión:** 1.0 (borrador de entrada para SDD) · **Fecha:** 2026-10-22 · **Estado:** propuesta aprobada en su lógica
por el operador; pendiente de especificar con `sdd-engine` en una sesión nueva.

Este documento junta el contexto, la evidencia y las decisiones ya tomadas en la conversación del 13 al 22 de octubre
de 2026, para que la SDD no tenga que volver a derivarlas. Lo que está en "Decisiones del operador" **no se vuelve a
discutir** salvo que la SDD encuentre una contradicción concreta en el código, y en ese caso se pregunta.

---

## 1. Por qué existe esta spec

### 1.1 Evidencia (in-sample, análisis del 13 al 21-10-2026)

Simulación con las velas del banco sobre 113 análisis medibles de los 4 activos (ancla ≤ 2026-10-09 17:00), motor
validado contra el reporte del 3-oct (`.data/reports/2026-10-03_entrada_estructural_expectancy.html`, reproducido al
centavo: sistema A 65 trades / +18.25R, Reglas 1+2 77 / +27.56R, reales 39 / +4.36R).

| Medida | Valor |
|---|---|
| Reglas 1+2 con el edge manual | 62 trades, +33.6R, PF 3.10, DD −4.3R; sin los 5 mejores +21.4R |
| Win rate efectivo / cruzado (gana **y** la estructura confirma en 48 h) | 74% / **47%** |
| Ejecución real (dinero) | 40 trades, +6.5R (+0.16R/trade) |
| **Mismos 39 análisis: real vs Reglas 1+2** | **+4.5R vs +11.9R** (brecha de ejecución ≈ −7.4R) |
| Stop real más ajustado que la invalidación | 26 de 39 trades (mediana 74% de la distancia) |
| Trades reales que tocaron +1R y cerraron ≤ 0 | 5 |
| Trades reales con la estructura confirmada que perdieron | 5 de 17 |
| Demora análisis → entrada real | mediana 75 min, p95 ~30 h |

**Lectura:** la mayor pérdida medible está en la ejecución discrecional, no en la señal. Automatizar la ejecución de
reglas fijas ataca exactamente esa brecha y, además, convierte la fase de validación (≈100 operaciones sin
discrecionalidad) en algo que se puede cumplir.

### 1.2 Lo que esta spec NO prueba

- El edge **no está validado fuera de muestra**: las Reglas 1+2 se eligieron mirando estos mismos análisis. La
  automatización hace cumplir las reglas; no las vuelve rentables. La rentabilidad se decide en la fase de validación
  (§6, Etapa 3).
- Variante probada y **descartada** (2026-10-19): escalones fijos en +2R y +2.5R en vez de la validación. Empeora en
  todas las versiones (−8.9R [−18.2, −1.7] con el edge manual): la validación es un nivel de reacción real. No
  reintroducir sin evidencia nueva.

---

## 2. Objetivo y alcance

**Objetivo:** que blast_master calcule, registre y (según el modo) envíe a MT5 las órdenes de las Reglas 1+2 para cada
análisis elegible, y que un Expert Advisor dentro de MT5 las gestione hasta su cierre; que la conciliación llene la
parte de ejecución del Tactical Audit.

**Dentro del alcance:**
- Calculadora de órdenes (Python, función pura).
- Registro de planes y eventos (tablas nuevas, solo inserciones).
- Canal de instrucciones Python → EA y de eventos EA → Python.
- EA `BlastMasterExecutor` (MQL5): coloca, cancela, cierra parcial por TP, mueve a breakeven, aplica topes.
- Modos `sugerencia` / `demo_confirmación` / `real_confirmación` / `automático`, y kill switch.
- Conciliación con el historial de MT5 (también cubre el pendiente del 2026-10-20, ver §8).
- Rediseño del Tactical Audit para operaciones del EA.
- Registro en paralelo ("habría operado") del edge mixto y de O2.

**Fuera del alcance:**
- Filtros de señal nuevos (Choppy, activo, momentum, Tier, O2): solo se calculan en paralelo, nunca deciden órdenes.
- Cambios a las Reglas 1+2 durante la fase de validación.
- Operar análisis Choppy.
- Cualquier lógica de análisis dentro del EA: el EA ejecuta y gestiona; Python decide.

---

## 3. Decisiones del operador (no se reabren)

| # | Decisión | Fecha |
|---|---|---|
| D1 | La cuenta de IC Markets es **hedging** (verificado abriendo dos long en US500). Cada análisis = **2 posiciones de 50%**. | 2026-10-21 |
| D2 | El EA corre **en la PC del operador**; se evalúa un VPS Windows por costos (la spec debe funcionar igual en ambos). | 2026-10-21 |
| D3 | **Nada arranca en producción hasta que la spec esté totalmente construida.** La Etapa 1 pasa a ser el modo `sugerencia` del mismo sistema. | 2026-10-21 |
| D4 | **Riesgo máximo por operación: 1% del balance** (tope duro; el valor por defecto es configurable dentro del tope). | 2026-10-21 |
| D5 | Activos: **todos los que tengan reloj verificado** (hoy XAUUSD, BTCUSD, US500, USTEC). Revisión dinámica antes de cada orden. | 2026-10-21 |
| D6 | **Lote mínimo de blast_master = 2 × el mínimo de MT5** (cada mitad cumple el mínimo del broker). | 2026-10-21 |
| D7 | Máximo **3 análisis** con exposición a la vez (= 6 tickets), **contando pendientes + abiertas**. | 2026-10-21 |
| D8 | **Vencimiento de la orden límite: 4 horas.** | 2026-10-22 |
| D9 | El capital para el 1% es el **balance** (no el equity). | 2026-10-22 |
| D10 | Pérdida máxima **diaria −3R** y **semanal −6R** (opera en la práctica BTC, XAU y US500). | 2026-10-22 |
| D11 | Spread máximo al llenar: el asistente propone valores (§5.4); se confirman en la spec. | 2026-10-22 |
| D12 | Se opera con el **edge manual** (P0–P4 del operador). Se registran en paralelo el **edge mixto** (P0 y P2 sistemáticos + P1/P3/P4 manuales) y **O2-v1.0**. | 2026-10-22 |
| D13 | Análisis **Choppy: sin orden**. | 2026-10-22 |
| D14 | Arquitectura: toda la lógica en Python; el EA solo ejecuta y gestiona; debe reconstruir su estado tras un reinicio. | 2026-10-21 |
| D15 | La regla de "acceso al broker solo lectura" se cambia **solo con una excepción nombrada** para este módulo (§9). | 2026-10-21 |

---

## 4. Reglas de ejecución (v1, congeladas para la fase de validación)

Notación: `S` = precio al momento de calcular, `EVP` = `edge_validation_price`, `SI` = `structural_invalidation`,
`RR` = `STRUCTURAL_TARGET_RR` = 2.2 (`.env`), dirección = la del edge manual (Bullish → long, Bearish → short).

### 4.1 Precios

- Entrada estructural: `E = (EVP + RR·SI) / (1 + RR)` (`core/math_engine.py:calculate_structural_entry`, reusar).
- **Regla 1 — entrada:** `entrada = (S + E) / 2`.
- Stop: `SL = SI` (nunca más ajustado).
- **Regla 2 — gestión:** mitad A con `TP1 = entrada ± 1R`; mitad B con `TP2 = EVP`. Al cerrarse A por TP1, el SL de B
  pasa a la entrada (breakeven).
- Si `entrada ± 1R` queda más allá de la EVP: **las dos mitades van con TP = EVP** (sin parcial), igual que la
  simulación.

### 4.2 Tipo de orden según el precio **al momento de enviar**

| Precio actual al enviar | Acción |
|---|---|
| Entre la entrada y la invalidación (lado peor) | **Límite** en la entrada |
| Del lado mejor que la entrada, sin haber tocado la EVP | **Mercado** al precio actual; R, lotes y TP1 se recalculan desde el precio real |
| Ya tocó la EVP, o pasó la invalidación | **No se envía**; motivo registrado |

### 4.3 Vida de la orden límite

- Se **cancela** si el precio toca la EVP antes de llenarse (regla de la simulación).
- **Vence a las 4 h desde su colocación** (D8), con vencimiento del lado del servidor (`ORDER_TIME_SPECIFIED`) como
  respaldo si el EA está caído.
- Nota de rigor: las Reglas 1+2 se simularon **sin** vencimiento. El vencimiento de 4 h es nuevo en esta combinación;
  la spec debe registrar en paralelo el resultado "sin vencimiento" para medirlo.

### 4.4 Lotes

- `lotes = (1% × balance) / (|entrada − SL| × contract_size)` (`config/contract_specs.py`, símbolo VERIFICADO).
- Redondeo **hacia abajo** a un múltiplo de `2 × volume_step` (mitades iguales y válidas).
- Si `lotes < 2 × min_volume` → **sin orden** ("riesgo insuficiente para el lote mínimo"); nunca se sube el lote.
- Mínimos vigentes: XAUUSD/BTCUSD `min 0.01, paso 0.01` → mínimo blast 0.02; US500/USTEC `min 0.1, paso 0.1` →
  mínimo blast 0.2.
- Reusar `tools/pnl_calculator` (`lot_size_problem`) y `CONTRACT_SPECS`; una sola copia de la fórmula.

---

## 5. Reglas de riesgo (las aplica Python al calcular **y** el EA al ejecutar)

| # | Regla | Valor |
|---|---|---|
| R1 | Riesgo por operación | ≤ 1% del balance (D4, D9) |
| R2 | Análisis con exposición a la vez | ≤ 3, pendientes + abiertas (D7) |
| R3 | Pérdida diaria realizada | −3R → no se colocan órdenes nuevas hasta el día siguiente (D10) |
| R4 | Pérdida semanal realizada | −6R → pausa hasta que el operador la levante a mano (D10) |
| R5 | Una orden por análisis | idempotencia por `trade_id`: repetir una instrucción nunca duplica |
| R6 | Símbolos | contrato VERIFICADO **y** reloj verificado (`candle_bank/<S>/status.json`) en el momento de enviar (D5) |
| R7 | Spread al llenar | ≤ máximo por símbolo (§5.4) |
| R8 | Datos frescos | balance y precio leídos hace < N min (la spec fija N); si no, sin orden |
| R9 | Kill switch | comando del CLI + archivo bandera + parámetro del EA: cancela pendientes y bloquea nuevas; las abiertas siguen protegidas por su SL/TP |

La spec define el "día" y la "semana" (propuesta: calendario de Guatemala, que es el que usa el operador) y si R3/R4
cuentan solo pérdidas cerradas (propuesta: sí).

### 5.4 Spread máximo (propuesta para confirmar, D11)

Los exports actuales **no guardan el spread** (los CSV son `time,open,high,low,close`; `copy_rates_range` sí trae la
columna `spread` y `windows_export/export_p2_ohlc.py` la descarta). Propuesta en dos pasos:
1. **Etapa 0:** agregar `spread` al export (columna nueva, compatible hacia atrás) y medir su distribución por símbolo y
   hora.
2. **Regla:** bloquear el envío si `spread > 10% de 1R` de esa orden (relativa al riesgo, así se adapta a cada stop).
   Topes absolutos provisionales hasta tener la medición, a reemplazar por el p95 medido: XAUUSD 0.60, BTCUSD 30,
   US500 1.0, USTEC 3.0 (puntos de precio). Con la mediana de los stops simulados, el spread típico cuesta ~0.01R, así
   que el 10% de 1R es holgado y solo filtra spreads anómalos (aperturas, noticias, rollover).

---

## 6. Modos y etapas

Un solo sistema con un interruptor de modo (`EXECUTION_MODE`), más `apagado`.

| Etapa | Modo | Qué hace | Cuenta | Para pasar a la siguiente |
|---|---|---|---|---|
| 0 | — | Prerrequisitos (§8) | — | Todos los entregables de §8 terminados |
| 1 | `sugerencia` | Calcula, muestra y registra en `order_plan`; no envía nada | — | Unos días sin errores de cálculo con datos vivos (lotes, precios, redondeos, tipo de orden) |
| 2 | `demo_confirmación` | El operador confirma en el CLI; el EA coloca y gestiona | **Demo** | ≥ 30 órdenes conciliadas sin diferencias; kill switch, reinicio de MT5 a mitad de trade e instrucción duplicada probados a propósito |
| 3 | `real_confirmación` | Igual, en real; fase de validación pre-registrada (~100 operaciones) | Real, ≤ 1% | Criterios pre-registrados (propuesta: expectancy después de costos ≥ +0.15R, win rate cruzado ≥ 45%, DD < 10R; parar si expectancy ≤ 0 o cruzado < 40% a las 60) |
| 4 | `automático` | Sin confirmación | Real | Solo si la Etapa 3 pasa sus criterios |

**Golden master (obligatorio antes de la Etapa 2):** en el Strategy Tester de MT5, el EA tiene que reproducir el
resultado de la simulación Python de los análisis históricos (mismas velas → mismo resultado por análisis). Toda
diferencia se explica o se corrige.

---

## 7. Arquitectura

### 7.1 Reparto de responsabilidades (D14)

```
blast_master (Python, WSL)                         MT5 (Windows) — EA BlastMasterExecutor
─────────────────────────────                      ──────────────────────────────────────
1. Análisis guardado (wizard actual)
2. Elegibilidad (§5, D12, D13)
3. Calculadora (§4) ── order_plan (siempre) ──┐
4. Confirmación en CLI (según modo)           │
5. Escribe instrucción JSON ──────────────────┼──▶ OnTimer: lee instrucciones nuevas
                                              │    revalida R1–R9 → coloca 2 órdenes 50%
                                              │    (SL y TP siempre en el servidor)
                                              │    OnTick: cancela si toca EVP; vencimiento
                                              │    OnTradeTransaction: TP1 → SL de B a entrada
7. Conciliación ◀── eventos JSON + historial ─┴─── escribe cada evento (solo inserciones)
   → llena la parte de Ejecución del Tactical Audit, alerta diferencias
```

- **Python no necesita quedar activo** después de mandar la instrucción. El EA sí necesita MT5 abierto y conectado.
- **Un solo escritor en el broker: el EA.** Python nunca llama `order_send`.
- **SL y TP siempre del lado del servidor:** si la PC se apaga, cada mitad queda protegida; lo único que se pierde es el
  movimiento a breakeven (y la cancelación por EVP, cubierta por el vencimiento del servidor).

### 7.2 Canal

- Archivos en la carpeta `Common/Files` de MT5 (accesible desde WSL vía `/mnt/c/...`, como `MT5_INCOMING_DIR`).
- `instructions/<trade_id>.json` (lo escribe Python; escritura atómica: temporal + rename), `events/*.jsonl` y
  `account.json` (balance, equity, spread y precio actuales, hora; lo escribe el EA cada N s).
- Formato con versión de esquema; cada instrucción lleva `trade_id`, símbolo, dirección, tipo, precios, lotes por mitad,
  vencimiento, modo, hash de la instrucción.
- Reusar el patrón ya probado de `tools/candle_sync.py` / `tools/auto_export.py` (lanzar desde WSL con `powershell.exe`,
  timeouts, PID de Windows) solo para desplegar/compilar el EA, no para el trading.

### 7.3 El EA

- MQL5, fuente versionada en el repo (propuesta: `mt5/BlastMasterExecutor.mq5`); compilación por comando
  (`metaeditor64.exe /compile:...`) y despliegue a `MQL5/Experts` con un script.
- **Magic number** propio; `trade_id` (8+ chars) en el comentario de cada orden. Nunca toca órdenes ajenas.
- **Sin estado propio indispensable:** al arrancar (`OnInit`) reconstruye todo desde órdenes y posiciones con su magic.
- **Acciones idempotentes:** cada una revisa el estado antes de actuar (p. ej., mover a breakeven solo si el SL no está
  ya en la entrada).
- Registro de eventos propio, solo inserciones.

### 7.4 Datos (tablas nuevas, por el shim de `init_db()`, mismo patrón que `backfill_history`)

- `order_plan`: un registro por cálculo (también en `sugerencia` y cuando no hay orden, con el motivo). Solo inserciones.
- `order_event`: eventos del EA conciliados (colocada, llenada, cancelada, vencida, TP1, BE, SL, TP2, intervención
  manual). Solo inserciones.
- `shadow_signal`: lo que habrían hecho el edge mixto y O2 para el mismo análisis (D12), y la variante sin vencimiento
  (§4.3). **Nunca se muestra al operador** mientras H1–H3 no estén decididas (§10).
- La migración se prueba primero sobre **copias** de las DBs reales (CLAUDE.md, "Pruebas manuales").

---

## 8. Etapa 0 — prerrequisitos (no coloca ninguna orden)

1. **Pre-registro de la fase de validación:** Reglas 1+2 v1 (§4), riesgo (§5), criterios de escalar/seguir/parar
   (§6, Etapa 3), con fecha y commit propio antes de la primera orden real (mismo estándar que
   `docs/p0-reglas-opcion2.md` §9).
2. **Conciliación con MT5 (solo lectura)** — es el pendiente del 2026-10-20: emparejar cada posición del historial de
   IC Markets con su Tactical Audit y comparar lotes, precios, P&L, comisión y swap contra `pnl_and_cost`. Reusar
   `tools/derive_contract_multiplier.segment_sections` y `tools/match_historical_trades.py`. Falta que el operador
   exporte el reporte de historial (History → clic derecho → Report).
3. **Calculadora de órdenes** (función pura con tests) que reproduzca la simulación en los análisis pasados.
4. **Spread en el export** (§5.4).
5. Confirmar horarios de mercado por símbolo y la hora del servidor (relevante para el vencimiento de 4 h; ver el
   pendiente `BROKER_DST_RULE` del 26 al 30-10-2026 en CLAUDE.md).

---

## 9. Cambio a la regla de arquitectura (D15)

Reemplazar la sección "Acceso a APIs de broker (lectura vs escritura)" de CLAUDE.md, **cuando la spec esté aprobada**,
por (texto propuesto):

> **Acceso a APIs de broker (lectura vs escritura).** Este repo accede al broker en **solo lectura** (velas y
> reportes), salvo **una única excepción**: el módulo de ejecución de la spec 003. Solo él puede colocar, modificar o
> cancelar órdenes en MT5, y solo a través del canal de instrucciones hacia el EA `BlastMasterExecutor`. Ningún otro
> módulo puede llamar `order_send` ni escribir instrucciones de órdenes; un test de guarda lo verifica por grep. La
> excepción exige símbolo con contrato y reloj verificados, topes de riesgo activos y kill switch disponible.
> `MetaTrader5` sigue fuera de `requirements.txt`, y los tests nunca se conectan a un terminal real.

---

## 10. Protección de las mediciones en curso

- La medición prospectiva del P0 sistemático (O2-v1.0, H1, H2, H3a, H3b; `docs/p0-reglas-opcion2.md` §9 y adendas)
  sigue a ciegas: **ni la ejecución ni ninguna pantalla nueva usa ni muestra el P0 sistemático**. El edge mixto también
  lo usa, así que su registro en paralelo (`shadow_signal`) queda oculto igual.
- El P2 sistemático ya es visible (vista P2, Ctrl+J): no cambia.
- La automatización cambia **cómo** se ejecuta, no cómo se analiza: el operador sigue cargando P0–P4, EVP y SI igual
  que hoy (incluidos EVP y SI en análisis Choppy).
- La spec debe anotar en el plan de medición (adenda con fecha) que desde la Etapa 2 la ejecución es mecánica; no
  afecta la verdad (S4 estricto sobre niveles), pero sí los datos de `r_multiple`.

---

## 11. Tactical Audit para operaciones del EA

Los gates (G1–G7), confirmaciones (C1–C8) y el Tier evalúan el momento de una **entrada manual**; con la entrada
estructural automática no deciden nada. **El gate de Tier D/F no bloquea órdenes del EA** (es un filtro de señal).

| Parte | Quién la llena | Contenido |
|---|---|---|
| Ejecución | El sistema (conciliación) | `order_filled`, horas, precios, lotes, `r_multiple` combinado de las dos mitades, salida de cada mitad (TP1/TP2/BE/SL), slippage, costos |
| Intervención manual | El operador, **obligatorio** si toca algo | Motivo de cualquier cancelación, cierre o modificación manual de una orden del EA (patrón de Stop Deviation Journaling: auditable, nunca bloquea) |
| Juicio y aprendizaje | El operador, opcional | Lección, emociones; gates y confirmaciones **solo como medición en paralelo** |

- Propuesta de modelo: **una fila de `tactical_audit` por análisis** (el R combinado), con el detalle por ticket en
  `order_event`. La relación 1:N actual (`tactical_audit.trade_id`) se mantiene para ejecuciones manuales.
- El gate emocional aplica solo al **confirmar** o al **intervenir**; en `automático` no aplica.
- El Efficiency Audit no cambia.
- El flujo "¿alimentar un Tactical Audit ahora?" de `flow_new_analysis()` se reemplaza, en los modos con órdenes, por la
  confirmación de la orden.

---

## 12. Invariantes (borrador para la spec)

- INV-1 Ninguna orden supera R1 (1% del balance) ni viola R2–R7.
- INV-2 Ningún `trade_id` genera más de una posición lógica (2 tickets).
- INV-3 Toda posición abierta por el EA tiene SL y TP en el servidor desde su creación.
- INV-4 Solo el EA escribe en el broker; solo el módulo de la spec 003 escribe instrucciones.
- INV-5 El P0 sistemático no se usa para operar ni se muestra (§10).
- INV-6 Toda intervención manual sobre una orden del EA queda registrada con motivo.
- INV-7 `order_plan`, `order_event` y los eventos del EA solo aceptan inserciones.
- INV-8 Un reinicio del EA o de MT5 no duplica acciones ni deja posiciones sin supervisión conocida.
- INV-9 Los tests nunca se conectan a MT5 real (EA y canal simulados; Strategy Tester solo en validación manual).

---

## 13. Instrucciones para la sesión de SDD

- Usar la skill `sdd-engine`. **Ojo:** su fase F0 sobrescribiría `CLAUDE.md` (memoria `synced_skills_symlink`): no
  dejar que lo toque; el cambio de §9 se hace a mano al final, con aprobación.
- Trabajar en un worktree nuevo desde la rama del checkout principal (`feature/tactical-tier-gate-df`, `50842e3` o
  posterior). **Nunca correr el CLI dentro del worktree** (crea `.data/`) y correr `pytest` solo en un worktree sin
  `.data/`.
- Las DBs reales solo en lectura (`mode=ro`); migraciones probadas sobre copias.
- Referencias: este documento; `.data/reports/2026-10-03_entrada_estructural_expectancy.html` (metodología y código de
  la simulación); `docs/criterios-de-acierto.md`; `docs/p0-reglas-opcion2.md` §9; `specs/002-auto-resolucion-velas/`
  (estructura SDD de referencia, banco de velas, relojes); `config/contract_specs.py`; `tools/candle_sync.py`.
- Preguntas abiertas que la spec debe cerrar con el operador: N min de frescura (R8); definición de día/semana para
  R3/R4; ruta exacta de `Common/Files` y de MetaEditor en la PC; VPS sí/no y su impacto en el canal; comportamiento con
  mercado cerrado y fines de semana; fills parciales o requotes del broker; qué hacer si la confirmación llega cuando
  el precio ya cambió de fila en §4.2.
