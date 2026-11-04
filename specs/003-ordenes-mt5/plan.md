# Plan técnico — Spec 003: órdenes automáticas en la cuenta demo

- **Fecha:** 2026-10-28. **Base:** spec aprobada en `1bf527c` (63 RF, D1 a D39). **Aprobado por el usuario el
  2026-10-28**, junto con la enmienda del principio 1 de la constitución.
- **Idioma:** el plan está en español; código, identificadores, mensajes, estados y códigos de motivo van en inglés
  (constitución, principio 6).
- **Cómo leerlo:** §1 dice qué pieza hace qué; §2 dónde vive cada dato y con qué forma; §3 los cálculos con sus casos
  límite; §4 los comandos y archivos de intercambio; §5 cada decisión con la alternativa descartada; §6 qué se prueba
  y qué no; §7 el orden de trabajo; §8 la cobertura de cada RF; §9 la constitución.
- **Verificado contra el código** (2026-10-28), los puntos donde se engancha:
  - guardado del análisis: `cli/main.py:3626` (`saved_at`), seguido del export de fondo y del registro del P2
    (`:3661-3664`) y de la pregunta del Tactical Audit (`:3666`);
  - retroactivos y clones con hora tipeada: `is_backdated=backdated_timestamp is not None` (`cli/main.py:3603`);
  - arranque: comando `start` (`cli/main.py:1143`), que lanza el export de fondo antes de armar el menú (`:1153`);
  - esquema: modelos en `tools/database.py`, shim aditivo de `init_db` (`:298` en adelante) y tablas de solo inserción
    con triggers, patrón de `backfill_history` (`:271-294`);
  - purga en cascada: `cli/main.py:5898-5906`; elección de la fila a reparar: `cli/main.py:5703-5719`; recálculo de la
    reparación: `cli/main.py:6432`;
  - Notion: `map_tactical_payload` (`tools/notion_sync.py:58`); KPIs por segmento: `compute_trade_kpis_extended`
    (`core/analytics_engine.py:395-407`, `segment_cols`);
  - lanzamiento de programas de Windows desde WSL: `powershell_argv`, `wsl_to_windows_path`, `WINDOWS_CWD`
    (`tools/candle_sync.py:77-119`); procesos de fondo: `tools/auto_export.py:120-150`;
  - ancla del análisis: `core.outcome_metrics.analysis_anchor` (`core/outcome_metrics.py:36`);
  - tamaño y contrato: `tools/pnl_calculator.resolve_spec` y `lot_size_problem` (`:50`, `:125`),
    `config/contract_specs.py`;
  - cuentas que operan: `config/auto_resolution.REAL_ACCOUNTS` (`:71-76`) y `MT5_SYMBOL_MAP` (`:79-84`).

## 1. Estructura de módulos

### Python (WSL)

| Módulo | Responsabilidad | RF |
|---|---|---|
| `config/execution.py` (nuevo) | Claves de configuración de la spec, leídas del `.env`, con sus valores por defecto y sus topes (`EXECUTION_MODE`, `RISK_PCT` ≤ 1, `MT5_COMMON_FILES_DIR` sin valor por defecto, `SPREAD_MAX_PRICE`, `MARKET_HOURS`, `MAGIC_BASE`, etc.). Los datos de la cuenta del broker van juntos en un objeto `BrokerAccount` (número, servidor, tipo `demo`, modo): hoy hay uno solo, y agregar otra cuenta es agregar otro objeto (T29) | RF-11, RF-14, RF-22, RF-62, Configuración |
| `core/order_plan.py` (nuevo) | Cálculo puro del plan: dirección, niveles, entrada al precio de compra o venta, unidad de riesgo, objetivos, tamaño con `Decimal` y redondeo, motivos sin orden; orden límite en paralelo | RF-4, RF-5, RF-8 a RF-11, RF-13, RF-50 |
| `core/execution_rules.py` (nuevo) | Reglas puras al enviar: toque de nivel en velas de 1 minuto, edad de los datos y desfase de relojes, horario de mercado, spread, cuenta demo, contrato, exposición, topes diario y semanal con balance reconstruido, duplicados, vencimiento de la orden | RF-6, RF-7, RF-12, RF-16, RF-19 a RF-27, RF-28 (lado Python) |
| `core/execution_status.py` (nuevo) | Estado de cada plan derivado de sus eventos (máquina de estados), alertas de reglas incumplidas, criterios de las etapas | RF-40 a RF-42, RF-59, RF-60 |
| `core/execution_results.py` (nuevo) | Resultado combinado de una operación en unidades de riesgo y en % del balance, conciliación contra las transacciones de la cuenta | RF-44, RF-45, RF-52 |
| `tools/execution_channel.py` (nuevo) | Interfaz `Channel` del intercambio con el programa automático y su implementación por archivos (T27): escritura atómica de órdenes, lectura del estado, lectura de eventos ignorando la línea incompleta, pedidos y respuestas, archivo bandera; se niega a escribir bajo `/mnt/c` dentro de los tests. Se corre suelto con `python -m tools.execution_channel status`, sin abrir blast_master | RF-17, RF-38, RF-53, RF-62, NFR-4 |
| `tools/execution_store.py` (nuevo) | Tablas nuevas de cada DB de cuenta (solo inserción), suma entre las cuentas de `REAL_ACCOUNTS`, registro de control global en `.data/execution/` | RF-1, RF-23 a RF-25, RF-49, NFR-1 |
| `tools/execution_engine.py` (nuevo) | Orquestación: plan al guardar, modos, confirmación con ventana de 15 min, envío, reintentos, apagado de emergencia, levantamiento de la pausa semanal | RF-1 a RF-3, RF-14 a RF-27, RF-33, RF-53, RF-54 |
| `tools/execution_worker.py` (nuevo) | Proceso de fondo que reintenta un envío del modo `auto` hasta enviarlo o hasta que venza la ventana | RF-19, RF-21, RF-33 (en `auto`) |
| `tools/execution_reconcile.py` (nuevo) | Ingesta de eventos del programa automático a `order_event`, conciliación con las transacciones de la cuenta, fila `demo_auto` en el Tactical Audit, motivo de intervención manual | RF-43 a RF-46 |
| `tools/execution_shadow.py` (nuevo) | Registros en paralelo (orden límite, edge mixto, O2) y resultado medido de cada plan con las velas del banco; corre en el catch-up después de cada export fusionado | RF-50 a RF-52 |
| `tools/ea_deploy.py` (nuevo) | Copia del programa automático a `MQL5/Experts/BlastMaster/` y compilación con `MetaEditor64.exe` por `powershell.exe`, leyendo el log de compilación. Se corre suelto con `python -m tools.ea_deploy` | RF-61 (preparación), Dependencias |
| `tools/spread_report.py` (nuevo) | Lanza la medición del spread con ticks en Windows y arma el reporte por activo y hora (percentiles 95 y 99). Se corre suelto con `python -m tools.spread_report --days N` | RF-56 |
| `tools/golden_master.py` (nuevo) | Arma el calendario histórico de órdenes para el probador de estrategias y compara su resultado, análisis por análisis, con la simulación. Se corre suelto con `python -m tools.golden_master` | RF-61 |
| `tools/migrate_execution_schema.py` (nuevo) | Migración de las cuatro DBs reales con las tres puertas (ensayo sobre copias, backup, aprobación), desde un programa suelto, antes de integrar la rama al checkout principal (T30) | NFR-1 |
| `tools/p0_level_drift.py` (nuevo) | Reporte de solo lectura de la distancia mediana a los niveles antes y después del inicio de las Etapas 1 y 2 | RF-58 |
| `tools/database.py` (cambio) | Tablas `order_plan`, `order_event`, `shadow_signal` (solo inserción, sin clave foránea); columnas `tactical_audit.origin` (por defecto `manual`) y `tactical_audit.order_plan_number`; shim aditivo | RF-45, RF-46, RF-49, NFR-1 |
| `tools/notion_sync.py` (cambio) | Propiedad de origen en la página táctica, solo si `NOTION_ORIGIN_PROPERTY` está configurada | RF-46, D37 |
| `core/analytics_engine.py` (cambio) | `origin` entra en las columnas de segmento por defecto, así los totales en dinero salen también por origen | RF-46, D37 |
| `tools/report_data.py` (cambio) | Trae `origin` en los datos del reporte | RF-46, D37 |
| `tools/candle_sync.py` (cambio) | Llama a `execution_shadow.catch_up()` después de cada export fusionado, junto al catch-up del P0 | RF-50 a RF-52 |
| `tools/backup.py` (cambio) | Agrega `.data/execution/` (registro de control) a los artefactos del backup | NFR-1 |
| `cli/main.py` (cambio) | Gancho después de guardar (plan, confirmación o aviso), verificación de estado al abrir antes del menú, motivo de intervención manual, opción "[O] Orders" en el menú, grupo de comandos `orders`, bloqueo de purga, exclusión de filas `demo_auto` en la reparación | RF-2, RF-3, RF-15 a RF-18, RF-40 a RF-43, RF-47, RF-49, RF-53, RF-54, RF-59, RF-60 |
| `tests/test_broker_write_guard.py` (nuevo) | Falla si algún código fuera del módulo de esta spec escribe órdenes o llama a una función de envío | RF-62 |

### MetaTrader (Windows)

| Módulo | Responsabilidad | RF |
|---|---|---|
| `mt5/BlastMasterExecutor.mq5` (nuevo) | Programa automático: una sola copia por terminal, temporizador de 1 s; lee la lista de activos de `symbols.txt`; lee órdenes, verifica y coloca; gestiona; informa estado; responde pedidos; registra eventos. Ningún activo ni número de cuenta está escrito en el código (T26) | RF-26 a RF-39, RF-53 |
| `mt5/include/BlastMaster/Channel.mqh` | Lectura y escritura de los archivos del canal en `Common\Files\BlastMaster\`, `key=value`, suma de verificación SHA-256, escritura temporal y renombre | RF-37, RF-38, NFR-4 |
| `mt5/include/BlastMaster/Checks.mqh` | Verificaciones antes de colocar (lista de RF-28), sin recalcular nada | RF-22, RF-27, RF-28 |
| `mt5/include/BlastMaster/Manage.mqh` | Protección (stop y objetivo en 10 s), mover a la entrada o cerrar la mitad B, mitad sola, reconstrucción tras reinicio | RF-29 a RF-36 |
| `mt5/include/BlastMaster/Events.mqh` | Eventos de solo agregado; detección de intervención manual y de cierre forzado por el broker por el motivo de cada transacción | RF-34, RF-37, RF-43 |
| `windows_export/measure_spread.py` (nuevo) | Python de Windows con `MetaTrader5`: ticks de un rango, spread por tick, y en Windows mismo los resúmenes por activo y por hora (cantidad de ticks y percentiles); nunca escribe los ticks crudos | RF-56 |

## 2. Modelo de datos

Todas las horas de las DBs van en hora de Guatemala sin zona (como el resto del repo); todas las horas del canal van en
UTC con `Z`.

### 2.1 Tablas nuevas en cada DB de cuenta (`.data/flight_account_*.db`)

Se crean con `Base.metadata.create_all` desde `init_db`, como `backfill_history`. Las tres son de **solo inserción**:
dos triggers por tabla abortan `UPDATE` y `DELETE`. **No tienen clave foránea** hacia `unified_department`: conservan
el `trade_id` aunque el análisis se purgue (RF-49).

**`order_plan`** — un registro por cada cálculo: al guardar, al confirmar y en cada reintento.

| Columna | Tipo | Ejemplo |
|---|---|---|
| `id` | INTEGER PK autoincremental | `42` |
| `plan_number` | INTEGER único | `1000042` (= índice de la cuenta × 1 000 000 + `id`) |
| `trade_id` | TEXT | `4998a838-…` |
| `account_key` | TEXT | `001` |
| `kind` | TEXT | `on_save`, `on_confirm`, `retry` |
| `mode` | TEXT | `suggest`, `confirm`, `auto` |
| `created_at` / `anchor_at` / `saved_at` | DATETIME | `2026-11-02 06:45:21` |
| `symbol` / `direction` | TEXT | `US500` / `sell` |
| `entry_ref` / `stop` / `tp_a` / `tp_b` / `unit` | NUMERIC | `7686.0` / `7726.0` / `7646.0` / `7640.0` / `40.0` |
| `volume_total` / `volume_half` | NUMERIC | `0.2` / `0.1` |
| `balance_used` / `risk_pct` / `commission_per_lot` / `spread_at_calc` | NUMERIC | `10000` / `1.0` / `0` / `0.5` |
| `reason` | TEXT NULL | `NULL` si se puede enviar; si no, un código de la tabla de motivos |
| `caps_snapshot` | TEXT (JSON) | `{"day_pct": -1.2, "week_pct": -2.0, "exposed": 1, "at": "2026-11-02T12:45:20Z"}` |
| `shadow_limit_entry` | NUMERIC | `7692.56` (mitad de camino entre 7686.0 y la entrada estructural 7699.125, T11) |

**`order_event`** — cada evento del programa automático y de blast_master, en orden.

| Columna | Tipo | Ejemplo |
|---|---|---|
| `id` | INTEGER PK | `310` |
| `event_uid` | TEXT único | `ea-20261102T124601123Z-000123` o `bm-<uuid4>` |
| `plan_number` / `trade_id` | INTEGER / TEXT | `1000042` / `4998a838-…` |
| `source` | TEXT | `ea` o `blast_master` |
| `kind` | TEXT | `sent`, `placed`, `filled`, `rejected`, `first_target`, `sl_to_entry`, `breakeven_missed`, `protection_failed`, `stop`, `final_target`, `stop_out`, `manual_intervention`, `manual_reason`, `confirmation_expired`, … |
| `at_utc` | DATETIME | `2026-11-02 12:46:01` |
| `half` | TEXT NULL | `A`, `B` |
| `payload` | TEXT (JSON) | `{"ticket": 9876543, "price": 7685.8, "volume": 0.1, "profit": 0, "commission": 0, "swap": 0, "deal_reason": "expert"}` |

**`shadow_signal`** — registros en paralelo y resultados medidos.

| Columna | Tipo | Ejemplo |
|---|---|---|
| `id` | INTEGER PK | `7` |
| `trade_id` | TEXT | `4998a838-…` |
| `kind` | TEXT | `limit_midpoint_4h`, `limit_midpoint_noexp`, `mixed_edge`, `o2`, `plan_outcome` |
| `row_type` | TEXT | `signal` o `result` |
| `created_at` | DATETIME | `2026-11-04 08:00:00` |
| `payload` | TEXT (JSON) | `{"direction": "sell", "entry": 7701.6, "result_units": 1.02, "status": "filled"}` |

`mixed_edge` y `o2` nunca salen en ninguna pantalla ni reporte (INV-4, RF-51).

### 2.2 Columnas nuevas en `tactical_audit` (cada DB de cuenta)

| Columna | Tipo | Valor |
|---|---|---|
| `origin` | VARCHAR, por defecto `'manual'` | `manual` o `demo_auto`. Las filas de hoy se leen `manual` (INV-7, INV-8) |
| `order_plan_number` | INTEGER NULL | El plan de la operación automática; `NULL` en las manuales |

La fila `demo_auto` se llena así (RF-45): `order_filled` = verdadero; `entry_time` y `entry_price` de la primera mitad
que se llenó; `size` = suma de las mitades llenadas; `stop_loss` = precio de invalidación; `take_profit` = precio de
validación; `exit_time` = cierre de la última mitad; `closing_price` = precio promedio de salida ponderado por volumen;
`r_multiple` = resultado combinado en unidades (§3.8); `pnl_and_cost` = suma de resultado, comisión y swap;
`risk_usd` = riesgo real al llenarse; `size_source` = `demo_auto`. Los campos de juicio quedan vacíos (RF-47).

### 2.3 Registro de control global (`.data/execution/control_log.jsonl`)

Una línea JSON por acción del operador, solo agregando, con el mismo candado que `.data/p2_model_log.jsonl`:

```json
{"at": "2026-11-05T09:12:00", "kind": "weekly_pause_lifted", "reason": "Revisé las 4 pérdidas: noticias de la Fed", "valid_until": "2026-11-09T00:00:00"}
{"at": "2026-11-05T09:20:00", "kind": "kill_switch", "state": "on", "by": "cli"}
{"at": "2026-11-06T10:00:00", "kind": "stage2_test", "name": "mt5_restart_with_open_trade", "notes": "B movió el stop al volver"}
```

### 2.4 Canal con el programa automático (`Common\Files\BlastMaster\<número de cuenta>\`)

En Windows: `C:\Users\jcifu\AppData\Roaming\MetaQuotes\Terminal\Common\Files\BlastMaster\<número de cuenta>\`. Desde
WSL: `$MT5_COMMON_FILES_DIR/BlastMaster/<número de cuenta>/`, sin valor por defecto en el código (RF-62). Una carpeta
por cuenta del broker (T25): un segundo MetaTrader con otra cuenta usa su propia carpeta, sin ver las órdenes de esta.
Cada archivo empieza con `version=1`; el programa automático rechaza una versión que no conoce
(`unsupported_version`) y nunca la ejecuta (NFR-4, T28). Todo archivo se escribe con nombre
temporal y se renombra (NFR-4). Formato `key=value`, una línea por clave, ASCII, con la última línea
`checksum=<SHA-256 de las líneas anteriores>`.

| Ruta | Escribe | Lee | Contenido |
|---|---|---|---|
| `instructions/<plan_number>.txt` | blast_master | programa | Una orden |
| `processing/<plan_number>.txt` | programa (renombre) | programa | La orden marcada como procesada, antes de enviar (RF-27) |
| `status.txt` | programa, cada 10 s | blast_master | Cuenta, contrato, precios, spread, horarios |
| `requests/<id>.txt` / `responses/<id>.txt` | blast_master / programa | el otro | Velas de 1 minuto entre dos horas; transacciones desde una hora |
| `events/<yyyymmdd>.log` | programa (agrega) | blast_master | Una línea por evento; la última sin salto de línea se ignora |
| `kill_switch.flag` | blast_master | programa | Si existe, el programa no coloca nada (RF-53) |
| `symbols.txt` | blast_master | programa | Los activos que el programa informa y puede operar: los de `MT5_SYMBOL_MAP` con contrato y reloj verificados (D5, RF-7) |

Orden (ejemplo):

```
version=1
plan_number=1000042
trade_id=4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11
account_login=XXXXXX544
symbol=US500
side=sell
volume_half=0.1
stop=7726.00
tp_a=7646.00
tp_b=7640.00
level_validation=7640.00
level_invalidation=7726.00
anchor_utc=2026-11-02T12:34:25Z
saved_utc=2026-11-02T12:45:21Z
written_utc=2026-11-02T12:45:24Z
expires_utc=2026-11-02T12:46:24Z
risk_pct=1.0
balance_used=10000.00
caps_state=ok@2026-11-02T12:45:23Z
spread_max_price=0.5
spread_max_pct_of_risk=10
max_exposed_analyses=3
risk_cap_tolerance=0.05
commission_per_lot=0
contract_size=1
volume_min=0.1
volume_step=0.1
protection_timeout_s=10
checksum=5f0c…
```

`expires_utc` = el menor entre `saved_utc` + 15 min y `written_utc` + 60 s (RF-28). Desde T62 la orden trae también
los límites con que el programa la verifica antes de colocar (RF-28): el tope del spread del activo y en % de la unidad,
el máximo de análisis expuestos, la tolerancia del riesgo, la comisión por lote y los datos del contrato. Desde T63
trae también `protection_timeout_s`, los segundos que tiene cada mitad para quedar con stop y objetivo en el servidor
antes de cerrarse (RF-29). El programa no tiene configuración propia (T23, T26).

Estado (fragmento):

```
version=1
written_utc=2026-11-02T12:45:20Z
account_login=XXXXXX544
account_server=ICMarketsSC-Demo
account_trade_mode=demo
margin_mode=hedging
currency=USD
balance=10000.00
terminal_trade_allowed=1
ea_trade_allowed=1
US500.bid=7686.00
US500.ask=7686.50
US500.last_tick_server=2026-11-02T14:45:19
US500.contract_size=1
US500.tick_value=0.01
US500.tick_size=0.01
US500.volume_min=0.1
US500.volume_step=0.1
US500.volume_max=250
US500.stops_level=0
US500.trade_open=1
US500.sessions=MON 01:05-23:15;TUE 01:05-23:15;…
checksum=…
```

Evento (una línea): `at=2026-11-02T12:46:01.123Z|uid=ea-…-000123|plan=1000042|half=A|kind=filled|ticket=9876543|price=7685.80|volume=0.1|deal_reason=expert`.
Todo evento de cierre (`first_target`, `final_target`, `stop`, `breakeven_missed`, `protection_failed`, `stop_out` y
`manual_intervention` con `action=close`) nombra la mitad que cierra, con su propio resultado: un `stop_out` de las dos
mitades son dos eventos. La ingesta rechaza un cierre sin mitad (revisión del 2026-11-01, M4).

Datos de los eventos de la colocación (T63): `placed` una vez, si se llenó alguna mitad; `filled` por mitad, con
`ticket` (la posición), `deal`, `price`, `volume`, `commission` (de la transacción) y el `sl` y el `tp` que tiene la
posición en el servidor; `rejected` por mitad, con `reason` (el código del broker, `TRADE_RETCODE_…`) y `detail`; y
`protection_failed` por mitad, con `ticket`, `deal`, `price`, `volume`, `profit`, `commission`, `swap` y `detail`. Si
la transacción todavía no aparece en el historial, `deal` lo dice y faltan sus datos: la conciliación (RF-44) lo marca.
Gestión de la mitad B (T64, T65, §3.7): `sl_to_entry` (mitad B, con `ticket`, el nuevo `sl`, el `price` de salida en ese
momento y `trigger`: `first_target` o `one_unit`, con la hora del servidor en que pasó) y `breakeven_missed` (mitad B,
con los mismos datos de cierre que `protection_failed`).

Desde T66: `filled` lleva también `requested` (el precio enviado), `risk` (el riesgo real de esa mitad) y, con un
llenado parcial (RF-32), `requested_volume`. Si la mitad A se llenó a otro precio, `tp_recalculated` (mitad A, con el
nuevo `tp`; RF-31); si el riesgo real de las dos pasa `risk_pct` del balance, `risk_warning` (sin mitad, con `risk` y
`cap`), sin cerrar nada. Los cierres que no hace el programa llevan `uid=ea-deal-<transacción>` y la hora de la
transacción: `stop`, `first_target` (A), `final_target` (B), `stop_out` (falta de margen) y `manual_intervention` con
`action=close`, cada uno con `ticket`, `deal`, `price`, `volume`, `profit`, `commission`, `swap` y `deal_reason`. Un
stop u objetivo que no puso el programa deja `manual_intervention` con `action=modify`, `sl` y `tp`
(`uid=ea-mod-<posición>-<stop>-<objetivo>`). Los uid fijos ya escritos se releen al arrancar, así que un reinicio no
los repite (y la ingesta descarta un uid repetido). El programa no guarda nada en memoria: cada vuelta lee las
posiciones y el historial, así que después de un reinicio retoma sin repetir nada (T65). Para la mitad B sola, "llegó a
una unidad" se mira con el precio actual y con las velas de 1 minuto desde el llenado, lo que cubre también el rato en
que estuvo caído, sin necesitar `last_alive_utc`.
En la cuenta demo el programa no coloca ni cierra nada hasta T76 (`BM_DEMO_PLACEMENT_ENABLED`): una orden que pasa las
verificaciones deja `not_placed` con `placement_disabled`.

### 2.5 Identificación de las posiciones

Cada posición lleva un número mágico que codifica el plan y la mitad: `MAGIC_BASE + plan_number × 10 + mitad`
(`1` = A, `2` = B). Con `MAGIC_BASE = 300300000000`, el plan `1000042` da `300310000421` (A) y `300310000422` (B). El
programa automático considera propia toda posición cuyo número mágico esté entre `MAGIC_BASE` y
`MAGIC_BASE + 10^10`. Capacidad: hasta 1000 cuentas del diario con hasta un millón de planes cada una.

### 2.6 Otros archivos

- **Pre-registro:** `docs/preregistro-ordenes-demo.md` (RF-55).
- **Configuración:** las claves nuevas van al `.env` del checkout principal, y su plantilla a `.env.template`.
- **Programa automático compilado:** solo en Windows (`MQL5/Experts/BlastMaster/BlastMasterExecutor.ex5`); nunca se
  comitea.
- **Golden master (RF-61):** el calendario de órdenes históricas, el resultado del probador y la comparación análisis
  por análisis viven en `Common\Files\BlastMaster\tester\`, fuera del repo, porque tienen datos del diario: desde T67,
  el calendario es la carpeta `golden\` (una orden por análisis, con `send_at_server`, que el programa suelta a su hora
  con la entrada `InpTesterGolden`), el resultado son los eventos del probador (`events\`) y la comparación es
  `golden_comparison.csv`. Al repo va solo un resumen con conteos por activo y motivo, sin ids, fechas ni dirección:
  `specs/003-ordenes-mt5/exploracion/golden_master_<fecha>.md`. La simulación de la comparación recorre las velas de 1
  minuto del banco con los mismos cuatro precios por vela que el probador en "1 minute OHLC" (ver
  `tools/golden_master.py`).
- **Spread (RF-56):** los resúmenes por activo y por hora que calcula Windows van a
  `C:\Users\jcifu\MT5Exports\_spread\<corrida>\<SÍMBOLO>.csv` (junto a los exports de velas, desde WSL
  `$MT5_INCOMING_DIR/../_spread/`). El reporte final va a `specs/003-ordenes-mt5/exploracion/spread_<fecha>.md`: no
  tiene datos del diario y lo cita el pre-registro.

## 3. Algoritmos no triviales

### 3.1 Plan de orden (RF-8 a RF-11)

1. Dirección: Bullish → `buy`, Bearish → `sell`; Choppy → `choppy`.
2. Niveles: sin alguno → `no_levels`. En una compra, el precio de validación tiene que estar arriba de la entrada y el
   de invalidación abajo; en una venta, al revés. Si no → `levels_contradict_direction`.
3. Entrada: el precio de compra (`ask`) en una compra y el de venta (`bid`) en una venta, del estado del programa
   automático.
4. Unidad = |entrada − stop|. Primer objetivo = entrada ± unidad. Si queda más allá del precio de validación, las dos
   mitades van al precio de validación (RF-9).
5. Riesgo por lote = unidad × tamaño del contrato + comisión de ida y vuelta por lote.
6. Lotes = `RISK_PCT` × balance / riesgo por lote, redondeado **hacia abajo** a un múltiplo de 2 × el paso, en
   `Decimal`.
7. Si los lotes < 2 × el mínimo → `lot_below_minimum`.

**Ejemplo (oro, compra, balance de ejemplo 10 000 USD):** precio de compra 4040.12, stop 3990.00, objetivo 4120.00,
comisión de ejemplo 7 USD por lote ida y vuelta. Unidad 50.12; primer objetivo 4090.24, que no pasa del objetivo.
Riesgo por lote 50.12 × 100 + 7 = 5019. Lotes = 100 / 5019 = 0.0199 → **0.00**: `lot_below_minimum`, porque el mínimo
de blast_master es 0.02. Con un stop en 4020.00, la unidad es 20.12 y el riesgo por lote 2019: 100 / 2019 = 0.0495 →
0.04, mitades de 0.02. Casos límite: entrada igual al stop (unidad 0) → `levels_contradict_direction`; balance sin
dato → `stale_data`.

### 3.2 "El precio ya tocó un nivel" (RF-6 en blast_master, RF-28 en el programa automático)

1. blast_master pide al programa automático las velas de 1 minuto del símbolo desde el ancla hasta ahora.
2. Cobertura: la primera vela tiene que abrir a no más de 1 minuto del ancla y la última a no más de 2 minutos de
   ahora, sin huecos de más de 1 minuto mientras el mercado está abierto según `MARKET_HOURS`. Si no → `touch_unknown`.
3. En una compra, hay toque si algún máximo ≥ precio de validación o algún mínimo ≤ precio de invalidación; en una
   venta, al revés. La vela que contiene el ancla cuenta, por las dudas.
4. El programa automático repite el paso 3 justo antes de colocar, con sus propias velas y el precio actual.

### 3.3 Edad de los datos y relojes (RF-19)

- Edad = hora UTC actual de WSL − `written_utc` del estado.
- Desfase = hora UTC de WSL − hora UTC de Windows. La hora de Windows se lee aparte, con
  `powershell.exe -Command [DateTime]::UtcNow.ToString('o')`, al abrir blast_master y antes de cada envío.
- `stale_data` si la edad > 60 s, si la edad < −5 s o si el desfase supera 5 s en valor absoluto.

### 3.4 Topes diario y semanal (RF-23 a RF-26)

1. Balance de referencia en una hora `t` (00:00 del día o 00:00 del lunes, hora de Guatemala, convertida a UTC):
   balance actual − suma de resultado, comisión, swap y movimientos de balance de todas las transacciones de la cuenta
   posteriores a `t`. Las transacciones se piden al programa automático (RF-38).
2. Resultado del período: suma del resultado, la comisión y el swap de las operaciones del programa automático cuya
   **última mitad** cerró dentro del período, según `order_event`, dividida por el balance de referencia.
3. Día: si el resultado es ≤ −3%, `daily_loss_cap` hasta las 00:00 del día siguiente.
4. Semana: si es ≤ −6% y no hay un levantamiento vigente en el registro de control, `weekly_loss_cap`. Un
   levantamiento vale hasta el lunes siguiente a las 00:00 (D29).
5. Exposición: análisis distintos con una posición abierta o una orden enviada sin resolver (`sent` sin `placed` ni
   vencimiento) en las cuatro cuentas. Si ya son 3 → `max_exposure`.

### 3.5 Duplicados y reintentos (RF-27, RF-33)

El programa automático coloca un plan solo si, para ese `trade_id`, no hay posición abierta, ni transacción en el
historial desde el ancla, ni evento `sent`, `placed` o `filled` propio. **Excepción:** un `sent` anterior cuyas dos
mitades tienen un evento `rejected` del broker, sin transacción ni posición. Antes de enviar, renombra la orden de
`instructions/` a `processing/` (marca persistente). El reintento es un plan nuevo, con otro `plan_number` y el mismo
`trade_id`.

### 3.6 Estado de cada plan (RF-40 a RF-42)

Se deriva plegando sus eventos en orden:

```
(plan sin enviar) --confirm/auto--> order sent --placed--> order set --filled A+B--> order filled
order filled --first_target--> 1R reached but SL not moved --sl_to_entry--> 1R reached & new SL set
1R reached but SL not moved --breakeven_missed--> breakeven missed: half B closed at market
order filled --stop | final_target (ambas)--> closed: stop | closed: target | closed: breakeven
```

Más: `incomplete: one half only`, `missing SL/TP`, `manual intervention: reason needed`, `stop out`, `unreconciled`
(cerrada sin coincidencia en 24 h), `not sent: <reason>`, `awaiting confirmation (N min left)`. Una orden `order sent`
sin `placed` después de 60 s + 10 s, y sin posición ni transacción, pasa a `not sent: instruction_expired`. Un plan sin
confirmar por más de 15 min pasa a `confirmation_expired`. Si el estado del programa tiene más de 60 s, todo se muestra
con la línea `program offline`.

### 3.7 Gestión de la mitad B (RF-30, RF-34, RF-36), en el programa automático

- Al cerrarse la mitad A por su objetivo: si el precio de salida del lado de B (el de venta en una compra) está del
  lado bueno de la entrada, mueve el stop de B a la entrada; si no, cierra B a mercado (`breakeven_missed`).
- Si el broker rechaza el stop por distancia mínima (hoy 0 en los cuatro activos), reintenta en cada tick y cierra
  solo si el precio cruza la entrada.
- Mitad B sola: al llegar a una unidad de ganancia desde su llenado, aplica la regla de arriba.
- Al reiniciar: reconstruye con las posiciones abiertas propias, el historial de transacciones y los eventos; para una
  B sola, revisa las velas de 1 minuto para saber si llegó a una unidad mientras estaba caído. **Desde T65:** las
  velas se miran desde el llenado (no desde el último latido), siempre, así que el máximo favorable no se guarda en
  memoria y `last_alive_utc` no hace falta.

### 3.8 Resultado combinado y conciliación (RF-44, RF-45, RF-52)

- Resultado en unidades = Σ por mitad de (salida − entrada) × signo × volumen, dividido por (unidad planeada × volumen
  total planeado). Una mitad sola que cierra en su primer objetivo da +0.5.
- Resultado en % del balance = (Σ resultado + comisión + swap) / `balance_used`.
- Conciliación: por cada mitad, la transacción de cierre en el historial de la cuenta con su número mágico; se comparan
  entrada, salida, volumen, resultado, comisión y swap contra los eventos. Diferencia en cualquiera →
  `reconcile_mismatch` visible. Sin transacción a las 24 h del cierre → `unreconciled`.

### 3.9 Orden límite en paralelo y resultado medido (RF-50, RF-52)

Con las velas del banco, en el catch-up después de cada export, cuando el banco cubre el horizonte del análisis:
entrada a mitad de camino entre el precio al guardar y la entrada estructural; cancelada si el precio toca el precio de
validación antes; vencimiento de 4 h y sin vencimiento; la misma gestión de la simulación de referencia
(`specs/003-ordenes-mt5/simulacion/v2_2026-10-16/sim_lib.py:31-59`). El resultado medido de cada plan, enviado o no,
usa "siempre a mercado al guardar" con el mismo motor (`exploracion/al_guardar.py`).

### 3.10 Spread (RF-56)

`windows_export/measure_spread.py` pide los ticks de cada activo para el rango (al menos 10 días de mercado), calcula
precio de compra − precio de venta por tick y, en Windows mismo, los resume por activo y por hora de Guatemala
(cantidad de ticks, percentiles 50, 95 y 99, máximo). Escribe solo esos resúmenes (§2.6): los ticks crudos de BTCUSD
son casi un millón por día. `tools/spread_report.py` junta los resúmenes y escribe el reporte en
`specs/003-ordenes-mt5/exploracion/spread_<fecha>.md`. El percentil 99 de cada activo pasa al pre-registro (D39).

## 4. Contrato de interfaz

### 4.1 CLI

| Entrada | Salida | Códigos |
|---|---|---|
| Guardar un análisis (wizard actual) | `suggest`: el plan en un panel. `confirm`: el plan y la pregunta de confirmación con el tiempo que queda; después, nivel de ansiedad y, si es 4 o más, la justificación. `auto`: aviso de la orden enviada | Motivos de la tabla de la spec |
| `python cli/main.py start` (o `trading`) | Antes del menú: una línea de estado por plan u operación abierta, alertas y pedidos de motivo de intervención manual | Estados de RF-40 |
| Menú "[O] Orders" | Estado, apagado de emergencia, levantar la pausa semanal, registrar una prueba de la Etapa 2, etapa actual | — |
| `orders status` | Las mismas líneas de RF-40, a pedido | Salida 0 |
| `orders kill-switch on|off` | Escribe o borra `kill_switch.flag` y lo registra | Salida 0; 1 si `MT5_COMMON_FILES_DIR` no está configurado |
| `orders lift-weekly-pause --reason TEXT` | Registra el levantamiento hasta el lunes siguiente | 1 si no hay pausa activa o falta el motivo |
| `orders record-test NAME --notes TEXT` | Registra una prueba de la Etapa 2 | 1 si el nombre no está en la lista de RF-59 |
| `orders stage` | Etapa actual y criterios cumplidos o pendientes | Salida 0 |

`EXECUTION_MODE=auto` con los criterios de la Etapa 2 sin cumplir: al abrir, el sistema avisa y trabaja como `confirm`
(RF-60).

**Programas sueltos** (no abren blast_master, así que se pueden correr en el worktree; CLAUDE.md prohíbe correr el CLI
ahí):

| Entrada | Salida | Códigos |
|---|---|---|
| `python -m tools.execution_channel status` | El estado que informa el programa automático, con su edad | 1 si no hay estado o el canal no está configurado |
| `python -m tools.ea_deploy` | Copia y compila el programa automático; muestra errores y advertencias del compilador | 1 si la compilación falla |
| `python -m tools.spread_report --days N` | Mide el spread con ticks y escribe el reporte | 1 si MetaTrader no responde |
| `python -m tools.golden_master --schedule` / `--compare` / `--approve` | Arma el calendario de un activo para el probador / compara su resultado con la simulación / deja `golden_master_passed` en el registro de control | 1 si falta el resultado del probador; 2 si queda una diferencia sin explicar |
| `python -m tools.migrate_execution_schema [--apply]` | Sin `--apply`: ensayo sobre copias y reporte. Con `--apply`: backup, migración de las cuatro DBs y `PRAGMA integrity_check` | 1 si el ensayo o la verificación fallan |

### 4.2 Programa automático

- **Parámetros de entrada:** `KillSwitch` (booleano, RF-53), `MagicBase`, `TimerMs` = 1000.
- **Entradas:** archivos de §2.4. **Salidas:** órdenes al broker, `status.txt`, `events/*.log`, `responses/*.txt`.
- **No arranca** si ya hay otra copia corriendo (variable global de la terminal) o si la cuenta no es demo. Rechaza
  una orden cuyo número de cuenta no coincide o cuya versión no conoce.

## 5. Decisiones técnicas

| # | Decisión | Alternativa descartada | Motivo |
|---|---|---|---|
| T1 | Tablas nuevas en cada DB de cuenta y suma entre las cuentas de `REAL_ACCOUNTS` | Una DB global de ejecución | Cada plan vive con su análisis, el backup y la migración aditiva ya cubren las DBs de cuenta, y sumar cuatro DBs chicas es barato |
| T2 | Tablas de solo inserción sin clave foránea, que conservan el `trade_id` | Clave foránea con borrado en cascada o con restricción | La cascada choca con los triggers de solo inserción y la restricción haría fallar la purga (revisión 2, N8) |
| T3 | El estado de un plan se deriva de sus eventos | Una columna de estado que se actualiza | Las tablas son de solo inserción (INV-7 del documento), y el historial completo sirve para la conciliación |
| T4 | Canal por archivos en `Common\Files` | Sockets o tuberías entre WSL y MetaTrader | MQL5 solo permite sockets a direcciones habilitadas a mano, y los archivos sobreviven a los reinicios de los dos lados |
| T5 | Formato `key=value` con SHA-256 | JSON | MQL5 no trae lector de JSON, y uno escrito a mano es una fuente de errores en el lado que coloca órdenes |
| T6 | Plan y mitad codificados en el número mágico | El comentario de la posición | El broker puede reescribir el comentario (por ejemplo, al cerrar por stop) y su largo está limitado; el número mágico no cambia |
| T7 | Una sola copia del programa en un gráfico, que maneja los cuatro activos | Una copia por gráfico de cada activo | Un solo lugar para el mutex, el estado y los eventos; cuatro copias multiplican los casos de duplicado |
| T8 | Reintentos del modo `auto` en un proceso de fondo desacoplado (`tools/execution_worker.py`) | Un hilo dentro del CLI | El hilo muere si el operador cierra el CLI; el proceso de fondo es el patrón que ya usa el export automático |
| T9 | Hora de Windows leída aparte con `powershell.exe` | Confiar en la hora del estado o en NTP | Con una sola hora no se distingue un dato viejo de un reloj desfasado (revisión 2, N6), y NTP necesita red |
| T10 | Topes con las operaciones del programa automático y balance de referencia reconstruido con las transacciones | Guardar una foto del balance cada día a las 00:00 | Nadie garantiza que blast_master esté abierto a las 00:00; el historial de la cuenta siempre está |
| T11 | Spread medido con ticks desde un script de Python de Windows | Spread de las velas, o registrarlo en vivo con el programa automático | Las velas guardan el mínimo de cada minuto (verificado el 2026-10-28), y registrarlo en vivo obliga a esperar 10 días |
| T12 | Horarios de mercado informados por el programa automático (sesiones de cada símbolo) | Copiarlos a mano de la web del broker | Salen de la misma fuente que decide si el broker acepta la orden |
| T13 | Registros en paralelo y resultado medido en el catch-up después de cada export | Calcularlos al guardar | Al guardar todavía no existe el futuro que hace falta para medir; el catch-up ya existe para el P0 |
| T14 | `origin` con valor por defecto `manual` | `NULL` como "manual" | Un valor explícito evita que un `NULL` olvidado se lea como manual en los reportes |
| T15 | Columna `order_plan_number` para unir la fila del Tactical Audit con su plan | Buscar por `trade_id` y origen | Un análisis puede tener varios planes (confirmación, reintento); el número del plan es inequívoco |
| T16 | Reporte aparte para la deriva de niveles (`tools/p0_level_drift.py`) | Cambiar `tools/p0_prospectivo.py` | Ese script quedó fijado antes de tener datos (adenda "el script de la medición"); cambiarlo rompería el pre-registro del P0 |
| T17 | La propiedad de origen se manda a Notion solo si `NOTION_ORIGIN_PROPERTY` está configurada | Mandarla siempre | Si la propiedad no existe en la base de Notion, la API rechaza la página y el sync falla entero |
| T18 | Totales por origen con `segment_kpis`, agregando `origin` a las columnas de segmento | Un reporte nuevo | El reporte actual ya muestra segmentos; un reporte aparte duplicaría los cálculos |
| T19 | Compilación con `MetaEditor64.exe /compile` lanzada desde WSL, con copia manual como respaldo | Solo compilación manual desde MetaEditor | Repetible y con el log del compilador visible; el respaldo cubre el caso de que la línea de comando no funcione |
| T20 | Golden master con un calendario de órdenes históricas leído por el programa en el probador | Comparar solo contra las operaciones en vivo de la demo | El probador permite repetir los mismos análisis con las mismas velas; en vivo cada operación pasa una sola vez |
| T21 | La verificación al abrir tiene un tiempo máximo de 10 s y nunca impide el menú | Esperar a que termine | Si `/mnt/c` no está montado o MetaTrader no responde, el operador igual tiene que poder usar el diario |
| T22 | El modo se configura en el `.env` (`EXECUTION_MODE`) | Un comando que cambie el modo | Es el mismo mecanismo que `AUTO_EXPORT`; un comando que reescribe el `.env` toca un archivo con secretos |
| T23 | El programa automático verifica y nunca recalcula; los topes llegan en la orden con su hora | Que el programa recalcule el tamaño o los topes | Una sola copia de cada fórmula (D14, revisión 1, H7) |
| T24 | Llenado inmediato o se cancela (IOC) y stop y objetivo adjuntos en la orden a mercado; si el broker no los acepta adjuntos, se colocan apenas se llena y, si en 10 s no quedaron, se cierra | Colocar siempre sin stop y agregarlo después | Adjuntos, la posición nunca existe sin protección; el respaldo cubre la duda abierta de la Etapa 0 |
| T25 | Una carpeta del canal por número de cuenta del broker | Una sola carpeta para todas las cuentas | Con la cuenta real en un segundo MetaTrader (spec futura), cada programa automático ve solo sus órdenes; la carpeta compartida de MetaTrader es común a todas las instalaciones |
| T26 | La lista de activos llega al programa automático en `symbols.txt`, escrita por blast_master | Los activos escritos en el código MQL5 | Agregar un activo es configuración, sin recompilar ni volver a pasar el golden master |
| T27 | El intercambio pasa por una interfaz `Channel`, con una implementación por archivos (en Python y en MQL5) | Llamadas directas a archivos desde todo el código | Si un día el programa corre en un servidor remoto, cambia una sola pieza y el resto del sistema no se entera |
| T28 | Protocolo versionado (`version=1`), y el programa automático rechaza una versión que no conoce | Formato implícito | Permite evolucionar el formato sin que una versión vieja del programa ejecute una orden que no entiende |
| T29 | Los datos de la cuenta del broker en un objeto `BrokerAccount` | Claves sueltas en todo el código | La cuenta real será otro objeto con su propia carpeta, modo y verificación; el código que calcula y envía no cambia |
| T30 | Las DBs reales se migran con un programa suelto y las tres puertas, y la rama se integra al checkout principal recién después | Dejar que `init_db` migre las DBs la primera vez que se abre `trading` con el código nuevo | Eso saltearía la copia de prueba, el backup y la aprobación del principio 5 (consistencia, K3); es la misma solución que N41 en la spec 002 |
| T31 | Etapa 0 derivada de la configuración y de los dos documentos; Etapa 1 con `orders review-plan` en el registro de control (`plan_review`); órdenes conciliadas contadas desde las DBs (decisión del usuario, 2026-11-01) | Marcar cada etapa a mano con un comando | La Etapa 0 se comprueba sola y no hay que acordarse de marcarla; los planes revisados quedan como evidencia y el sistema cuenta los 10 seguidos |
| T32 | `confirm` y `auto` no envían sin un `golden_master_passed` en el registro de control, que deja `tools/golden_master.py` al aprobar la comparación (RF-61; decisión del usuario, 2026-11-01) | Confiar en que el golden master se corre antes de la primera orden | RF-61 lo pide antes de la primera orden en `confirm`, y el código es el que lo puede garantizar |

## 6. Estrategia de tests

- **Unidad** (`tests/`, sin `.data/`, sin `/mnt/c`, sin MetaTrader, sin red):
  - `core/order_plan`: los ejemplos de §3.1, cada motivo, redondeo con `Decimal`, `RISK_PCT` > 1.
  - `core/execution_rules`: toque con velas sintéticas (con huecos y sin cobertura), edades negativas y desfases,
    horarios, spread con la regla del mínimo de los dos topes, cuenta demo con datos faltantes, topes con balance
    reconstruido y operaciones que cierran en dos días, levantamiento semanal, duplicados con la excepción del rechazo
    doble, vencimiento de la orden.
  - `core/execution_status`: cada transición de §3.6 y cada estado de la tabla de RF-40.
  - `core/execution_results`: resultado combinado (dos mitades, una sola, con deslizamiento) y conciliación con
    diferencias.
  - `tools/execution_channel`: escritura atómica, suma de verificación, línea incompleta ignorada, pedido y respuesta
    en `tmp_path`, y negativa a escribir bajo `/mnt/c` dentro de los tests.
- **Integración** (con un programa automático falso en Python que lee órdenes y escribe estado y eventos en
  `tmp_path`):
  - el wizard en los tres modos con `inquirer` simulado, como `tests/test_flow_new_analysis.py`;
  - la verificación al abrir con planes en cada estado, el pedido de motivo y el tiempo máximo;
  - el proceso de reintento del modo `auto`;
  - la conciliación que agrega la fila `demo_auto`; la reparación que no la ofrece; la purga bloqueada;
  - el reporte con totales por origen; el payload de Notion con y sin `NOTION_ORIGIN_PROPERTY` (con
    `requests_mock`, como `tests/test_notion_sync_two_pass.py`);
  - la migración de esquema sobre `:memory:` y los triggers de solo inserción;
  - RF-51: ninguna salida del CLI contiene `mixed_edge` ni `o2`;
  - RF-62: `tests/test_broker_write_guard.py` y la ampliación de `tests/test_isolation_guard.py` para `/mnt/c`.
- **Verificación con datos reales, de solo lectura:**
  - RF-13: un script compara el cálculo del plan con "siempre a mercado al guardar" en los 68 análisis no excluidos:
    0 diferencias, y la lista de excluidos con su motivo;
  - la migración se ensaya sobre copias de las DBs reales antes de tocarlas (NFR-1).
- **Manual, con MetaTrader y el usuario presente:** compilación, golden master en el probador (RF-61), las pruebas a
  propósito de la Etapa 2 (RF-59) y la medición del spread (RF-56).
- **Sin cobertura automática, y por qué:**
  - el código MQL5 no tiene tests automáticos: no hay un marco de tests de MQL5 en el repo; se cubre con el golden
    master y las pruebas de la Etapa 2;
  - el comportamiento real del broker (llenado parcial, deslizamiento, cierre forzado, falta de margen, rechazo del
    stop) solo se prueba con el programa falso y, donde se pueda, en el probador (NFR-2);
  - el desfase real de los relojes después de suspender la PC y la API real de Notion.

## 7. Orden de trabajo (base para `tasks.md`)

1. **Sin MetaTrader:**
   1. `config/execution.py` y las claves en `.env.template`.
   2. Esquema: tablas nuevas, triggers y columnas de `tactical_audit`, con su test sobre `:memory:`.
   3. `core/order_plan.py` y el script de RF-13 sobre los datos reales.
   4. `tools/execution_channel.py` y el programa automático falso de los tests.
   5. `core/execution_rules.py`, `core/execution_status.py`, `core/execution_results.py`.
   6. `tools/execution_store.py` y `tools/execution_engine.py`; el gancho en el wizard y la verificación al abrir.
   7. Comandos `orders` y la opción del menú; bloqueo de purga y exclusión en la reparación.
   8. Conciliación y fila `demo_auto`; origen en reportes y Notion.
   9. Registros en paralelo y resultado medido en el catch-up.
   10. Test de guarda de RF-62.
2. **Con MetaTrader (Windows):**
   1. Programa automático: estado, latido, pedidos y respuestas.
   2. Verificaciones y colocación con protección.
   3. Gestión de la mitad B, mitad sola, reinicio, eventos de intervención manual y de cierre forzado.
   4. `tools/ea_deploy.py` y la compilación.
   5. Golden master en el probador.
3. **Etapa 0, con el usuario:**
   1. Medición del spread (10 días de ticks) y horarios de mercado.
   2. Comisión por lote y si el broker acepta stop y objetivo adjuntos.
   3. Pre-registro comiteado.
   4. Adenda del P0 y reporte de deriva de niveles.
   5. Migración de las DBs reales con `tools/migrate_execution_schema.py`: copias, backup y aprobación.
   6. Integración de la rama al checkout principal, **solo después del paso 5**: `init_db` migra cada DB al abrirla, y
      así las DBs reales ya están migradas y respaldadas cuando se abre `trading` con el código nuevo.
   7. Excepción de `CLAUDE.md` (al final, con aprobación).

## 8. Cobertura RF

| RF | Módulo |
|---|---|
| RF-1 | `tools/execution_engine.py`, `tools/execution_store.py`, gancho en `cli/main.py` |
| RF-2, RF-3 | `tools/execution_engine.py` (sesión fuera de `REAL_ACCOUNTS`; `is_backdated`) |
| RF-4, RF-5 | `core/order_plan.py` |
| RF-6 | `core/execution_rules.py` (§3.2), pedido de velas en `tools/execution_channel.py` |
| RF-7, RF-12 | `core/execution_rules.py`, datos del estado del programa |
| RF-8 a RF-11 | `core/order_plan.py` (§3.1) |
| RF-13 | script de verificación sobre datos reales |
| RF-14 a RF-18 | `tools/execution_engine.py`, `cli/main.py` |
| RF-19 a RF-22 | `core/execution_rules.py` (§3.3), `config/execution.py` |
| RF-23 a RF-26 | `core/execution_rules.py` (§3.4), `tools/execution_store.py` |
| RF-27, RF-28 | `core/execution_rules.py` (§3.5), `mt5/include/BlastMaster/Checks.mqh` |
| RF-29 a RF-39 | `mt5/BlastMasterExecutor.mq5` y sus `.mqh` (§3.7) |
| RF-40 a RF-42 | `core/execution_status.py` (§3.6), `cli/main.py` |
| RF-43 | `mt5/include/BlastMaster/Events.mqh`, `tools/execution_reconcile.py`, `cli/main.py` |
| RF-44 a RF-46 | `tools/execution_reconcile.py`, `core/execution_results.py` (§3.8), `tools/database.py`, `tools/notion_sync.py`, `core/analytics_engine.py` |
| RF-47 | `cli/main.py` (reparación) |
| RF-48 | Sin cambios (INV) |
| RF-49 | `cli/main.py` (purga), `tools/database.py` (sin clave foránea) |
| RF-50 a RF-52 | `tools/execution_shadow.py` (§3.9), `tools/candle_sync.py` |
| RF-53, RF-54 | `tools/execution_channel.py`, `tools/execution_engine.py`, `Checks.mqh`, `cli/main.py` |
| RF-55 | `docs/preregistro-ordenes-demo.md` |
| RF-56 | `windows_export/measure_spread.py`, `tools/spread_report.py` (§3.10) |
| RF-57 | sesiones en el estado del programa → `MARKET_HOURS` |
| RF-58 | adenda en `docs/p0-reglas-opcion2.md`, `tools/p0_level_drift.py` |
| RF-59, RF-60 | `core/execution_status.py`, comandos `orders stage` y `orders record-test` |
| RF-61 | `tools/golden_master.py`, el programa en el probador |
| RF-62 | `tests/test_broker_write_guard.py`, `tools/execution_channel.py` |
| RF-63 | Cambio manual de `CLAUDE.md` al final |

## 9. Constitución

| Principio | Cómo se cumple |
|---|---|
| 1. Stack | Ninguna dependencia nueva en `requirements.txt`. El programa automático en MQL5 (`mt5/`) y el script de Windows (`windows_export/measure_spread.py`) quedan cubiertos por la enmienda del principio 1, aprobada el 2026-10-28 (`docs/constitution.md`) |
| 2. La spec manda | Todo módulo cita sus RF (§8) |
| 3. Lógica separada de la interfaz | `core/` y `tools/` no importan `InquirerPy` ni `rich`; solo `cli/main.py` pregunta y muestra |
| 4. Tests | Sin `.data/`, `/mnt/c`, MetaTrader ni red; el programa automático se simula; guarda de RF-62 |
| 5. Datos reales | Esquema aditivo vía `init_db`; migración sobre copias, backup y aprobación |
| 6. Idioma | Código, mensajes, estados y códigos en inglés; spec y plan en español |
| 7. Git | Commits solo con aprobación y lista explícita de archivos |
| 8. Compromiso | `spec-anchored`: si el plan cambia algo de la spec, primero cambia la spec |

## 10. Qué hace falta para crecer

El diseño está pensado para que crecer sea agregar, no reescribir:

| Cambio futuro | Qué se agrega | Qué no cambia |
|---|---|---|
| Un activo nuevo | Su contrato verificado y su reloj en el banco; entra solo en `symbols.txt` | El código de Python y el programa automático, que no se recompila |
| Una cuenta del diario nueva | Su entrada en `REAL_ACCOUNTS` (D36) | Todo lo demás; sus tablas las crea `init_db` |
| La cuenta real (spec futura) | Un segundo MetaTrader con otro `BrokerAccount` y su propia carpeta del canal; la spec nueva levanta el candado de la cuenta demo | El cálculo, las reglas, el estado al abrir y el protocolo |
| Un servidor remoto (spec futura) | Una implementación nueva de `Channel` que lleve los archivos al servidor | El resto del sistema |
| Un cambio de formato del canal | `version=2`, leída por un programa automático nuevo | Las órdenes de `version=1` siguen valiendo hasta que se retire esa versión |
