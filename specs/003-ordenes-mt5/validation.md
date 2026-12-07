---
spec: 003-ordenes-mt5
verdict: pending  # T75, 2026-11-05: 74 de los 75 requisitos se cumplen; RF-59 espera las pruebas de la Etapa 2 (T76), que da el veredicto final
---

# Validación de la spec 003

El recorrido por requisito de T75 y lo que se comprobó con MetaTrader, con datos reales y con el usuario (T58 a T74b).
Las pruebas a propósito de la Etapa 2 (RF-59) son T76, la última tarea: ahí se da el veredicto final.

## T75. Validación final (2026-11-05)

**SUITE**, en el worktree sin `.data/` (verificado antes y después), sobre `eea5f3d`, igual al checkout principal:

```
2228 passed, 3 skipped, 511 warnings in 162.49s (0:02:42)
```

Los 3 `skipped` son las pruebas opcionales contra Windows real (`WINDOWS_INTEROP_TESTS=1`, spec 002). Referencia de
INV-5 al empezar la spec: 1392 passed y 3 skipped (`4d5a6fc`).

**Cómo se armó la tabla:**
- Para cada requisito de `spec.md` (63 RF, 8 INV y 4 NFR) se buscaron los tests **de esta spec** que lo citan por
  nombre: 35 archivos dicen ser de la spec 003. Se filtró así porque la spec 002 usa los mismos números (RF-13, RF-17,
  …) y una búsqueda sin filtro mezclaba requisitos de las dos.
- Los que no tienen cita se buscaron por sus tareas (la tabla de trazabilidad de `tasks.md`) y por contenido, y se
  citan con el test concreto o con su evidencia.
- La base de comparación de lo que no tenía que cambiar es `870b640`, el commit anterior a T1.
- "real:" indica que el requisito también se vio con MetaTrader, con datos reales o con el usuario.

## Lo verificado fuera de los tests

- **El programa de MetaTrader en el probador de estrategias** (T62 a T66, XAUUSD, 1 minute OHLC): las verificaciones
  de RF-28 una por una; la colocación de las dos mitades con stop y objetivo y el cierre con `protection_failed` a los
  10 s; el stop de la mitad B a la entrada y `breakeven_missed`; la mitad B sola y el reinicio con una operación
  abierta (el stop se movió una sola vez, con la vela en que llegó a una unidad mientras estaba caído); los cierres del
  broker y un rechazo por volumen. Las líneas reales del probador se guardaron en `tests/test_ea_tester_events.py` y la
  ingesta las lee todas.
- **Golden master** (T67, RF-61): 83 de 83 órdenes históricas colocadas coinciden con la simulación mitad por mitad, al
  centavo, en los cuatro activos; 1 no se colocó por RF-6 y 2 se guardaron después del fin de la prueba
  (`exploracion/golden_master_2026-11-04.md`). Por decisión del usuario, `golden_master_passed` se anota al empezar la
  Etapa 1.
- **En vivo con la cuenta demo** (T59 a T61): el arranque (cuenta demo, una sola copia, números mágicos), el estado
  cada 10 s con los datos iguales a `symbol_info` y `account_info`, y las respuestas de velas y transacciones iguales a
  las del Python de Windows. Sin ninguna orden en la demo: la colocación está apagada ahí hasta T76.
- **Etapa 0** (T68 a T72): el spread de 14 días de mercado (p99 XAUUSD 0.14, BTCUSD 22.5, US500 0.5, USTEC 1), los
  horarios, la comisión (0 en los cuatro), stop y objetivo adjuntos permitidos, el pre-registro y la adenda de RF-58,
  todos aprobados por el usuario. `stage0_missing` no encuentra nada con la configuración real.
- **Migración e integración** (T73, T73b): las cuatro DBs reales migradas con respaldo, integridad ok y las mismas
  cantidades; el checkout principal en `main` y, al abrir `trading`, el esquema de las cuatro DBs igual.
- **Demo con el usuario** (T74b): en una instalación desde cero, el panel del plan en `suggest` y el estado al abrir con
  una orden simulada. Sus dos hallazgos quedaron arreglados (`4159df2`).

## El Efficiency Audit no cambió (RF-48)

Contra `870b640`:
- `cli/schemas/audit_efficiency.py` sin cambios.
- En `cli/main.py`, `flow_pending_audits` (el wizard de Efficiency y el de Tactical manual, con sus gates) sin cambios:
  la spec tocó solo `cli()`, `start()`, `flow_flight_sessions()`, el gancho después de guardar en `flow_new_analysis`
  (RF-17, la excepción de INV-1), `log_p2_models_on_save` y `flow_repair_analysis_audits` (RF-47, RF-49), y agregó
  funciones y comandos nuevos.
- En `tools/database.py`, la clase `EfficiencyAudit` sin cambios: solo se agregaron las tablas nuevas, las dos columnas
  de `tactical_audit` y la guarda del esquema.
- Los tests del Efficiency Audit de antes de la spec siguen en verde (`test_audit_efficiency_schema.py`,
  `test_efficiency_schema.py`, `test_audit_efficiency_spec002.py`, `test_efficiency_proposals.py`).

## Por requisito

| Requisito | Evidencia | Veredicto |
|---|---|---|
| INV-1 | `test_order_plan_hook.py` (en `suggest` sigue la pregunta del Tactical Audit; en `confirm` y `auto` se reemplaza, RF-17), `test_wizard_safety_net.py`; `flow_pending_audits` sin cambios contra `870b640`; real: T74b | Cumple |
| INV-2 | `test_order_plan_hook.py` (un plan que falla no bloquea el guardado), `test_execution_schema_guard.py` | Cumple |
| INV-3 | git: `core/math_engine.py`, `cli/schemas/audit_tactical.py` y `core/edge_analysis.py` sin cambios contra `870b640`; `test_tactical_tier_gate.py`, `test_emotional_gate.py` y `test_stop_deviation_journal.py` siguen en verde | Cumple |
| INV-4 | `test_execution_shadow.py` (ninguna salida del CLI muestra el P0 sistemático ni los registros en paralelo); `tools/p0_level_drift.py` no muestra resultados sin `--resultados` | Cumple |
| INV-5 | SUITE en verde en cada tarea (hoy 2228 passed); los tests anteriores que cambiaron lo hicieron por su tarea, citándola | Cumple |
| INV-6 | `requirements.txt` sin cambios contra `870b640`; `test_broker_write_guard.py` | Cumple |
| INV-7 | `test_database_spec003_schema.py` (las filas existentes se leen `origin = manual`), `test_flow_add_tactical_execution.py`; real: T73 (todas las ejecuciones `manual`) y el código viejo guardó una ejecución en una DB migrada | Cumple |
| INV-8 | `test_database_spec003_schema.py`, `test_migrate_execution_schema.py` (cantidades sin cambio); real: T73 | Cumple |
| RF-1 | `test_database_spec003_schema.py`, `test_execution_engine_plan.py`, `test_order_plan_hook.py`; real: T74b | Cumple |
| RF-2 | `test_execution_engine_plan.py` (sesión de prueba: `test_session`); real: T74b | Cumple |
| RF-3 | `test_execution_engine_plan.py` (retroactivo: sin orden) | Cumple |
| RF-4 | `test_order_plan.py` | Cumple |
| RF-5 | `test_order_plan.py` | Cumple |
| RF-6 | `test_execution_rules.py`; real: T62 y T67 (`level_already_touched` en el probador) | Cumple |
| RF-7 | `test_execution_engine.py` (T25, `symbol_check`), `test_execution_channel.py` (`symbols.txt`) | Cumple |
| RF-8 | `test_order_plan.py` | Cumple |
| RF-9 | `test_order_plan.py` | Cumple |
| RF-10 | `test_order_plan.py`, `test_execution_engine_plan.py` (comisión por activo); real: T70 (comisión 0 medida en la demo) | Cumple |
| RF-11 | `test_order_plan.py`, `test_config_execution.py` | Cumple |
| RF-12 | `test_execution_rules.py`, `test_execution_engine.py` (T24); real: T60 (contrato igual a `symbol_info`) | Cumple |
| RF-13 | `exploracion/verify_calculator.py` sobre una copia de los datos reales: 113 análisis, 68 comparados, 0 diferencias (T12) | Cumple |
| RF-14 | `test_config_execution.py`, `test_execution_engine_plan.py` | Cumple |
| RF-15 | `test_order_plan_hook.py` | Cumple |
| RF-16 | `test_execution_engine_plan.py` (T36) | Cumple |
| RF-17 | `test_order_plan_hook.py` (T41) | Cumple |
| RF-18 | `test_order_plan_hook.py` | Cumple |
| RF-19 | `test_execution_rules.py`, `test_execution_engine.py`, `test_execution_engine_plan.py`; real: T60 (desfase con el reloj de Windows medido) | Cumple |
| RF-20 | `test_execution_rules.py` (T22; con los horarios reales de T69) | Cumple |
| RF-21 | `test_execution_engine_plan.py`, `test_execution_rules.py`; real: T68 (los topes medidos) | Cumple |
| RF-22 | `test_config_broker_account.py`; real: T59 (no arranca fuera de la demo) | Cumple |
| RF-23 | `test_execution_rules.py`, `test_execution_store.py` (T26, T34) | Cumple |
| RF-24 | `test_execution_rules.py` (T27, topes por día de Guatemala) | Cumple |
| RF-25 | `test_execution_engine_plan.py`, `test_orders_commands.py` | Cumple |
| RF-26 | `test_execution_rules.py` (T27: los topes cortan envíos, no cierran lo abierto) | Cumple |
| RF-27 | `test_execution_rules.py` (`duplicate_check`), `test_execution_engine_plan.py`, `fake_ea.py`, `test_ea_tester_events.py`; real: T62 (`already_processed` en el probador) y T76d (dos planes del mismo análisis: el segundo, `already_processed` con la posición del primero) | Cumple, con la segunda línea del programa por análisis desde T76d (hallazgo M3) |
| RF-28 | `test_execution_channel.py`, `test_execution_engine_plan.py`; real: T62 (las verificaciones en el probador) | Cumple |
| RF-29 | `test_execution_engine_plan.py`; real: T63 (stop y objetivo adjuntos; `protection_failed` a los 10 s), T70 (permisos de la demo) | Cumple |
| RF-30 | `test_ea_scenarios.py`; real: T64 (`sl_to_entry` y `breakeven_missed`), T67 | Cumple |
| RF-31 | `test_ea_tester_events.py`, `test_fake_ea.py` (deslizamiento) | Cumple |
| RF-32 | `test_fake_ea.py` (llenado parcial con `requested_volume`) | Cumple |
| RF-33 | `test_ea_tester_events.py`, `test_execution_engine_plan.py`; real: T66 (rechazo por volumen) | Cumple |
| RF-34 | `test_ea_scenarios.py`; real: T65 (mitad B sola) | Cumple |
| RF-35 | `test_execution_numbering.py`, `test_mql5_constants.py`; real: T59 | Cumple |
| RF-36 | `test_ea_scenarios.py`; real: T65 (reinicio: rearmado desde la cuenta, sin repetir nada) | Cumple |
| RF-37 | `test_database_spec003_schema.py`, `test_ea_tester_events.py`, `test_execution_reconcile.py`; real: T66 | Cumple |
| RF-38 | `test_execution_channel.py`, `test_mql5_constants.py`, `test_order_status_on_open.py`; real: T60, T61 | Cumple |
| RF-39 | ningún código cierra por fin de semana ni por el cierre diario (`mt5/include/BlastMaster/Trade.mqh`); real: T65 | Cumple |
| RF-40 | `test_execution_status.py`, `test_order_status_on_open.py`, `test_orders_commands.py`, `test_ea_tester_events.py`; real: T74b | Cumple |
| RF-41 | `test_execution_status.py` (`rule_alerts`), `test_order_status_on_open.py` | Cumple |
| RF-42 | `test_execution_status.py` | Cumple |
| RF-43 | `test_execution_reconcile.py`, `test_ea_tester_events.py`, `test_execution_status.py` (motivo obligatorio) | Cumple; la intervención manual en la demo es una prueba de T76 |
| RF-44 | `test_execution_results.py` | Cumple |
| RF-45 | `test_execution_results.py`, `test_order_status_on_open.py` | Cumple |
| RF-46 | `test_database_spec003_schema.py`, `test_notion_origin.py`, `test_report_origin.py` | Cumple |
| RF-47 | `test_execution_reconcile.py`, `test_repair_analysis_audits.py` | Cumple |
| RF-48 | git contra `870b640` (sección de arriba); tests del Efficiency Audit en verde | Cumple |
| RF-49 | `test_database_spec003_schema.py`, `test_execution_store.py`, `test_repair_analysis_audits.py` | Cumple |
| RF-50 | `test_database_spec003_schema.py`, `test_execution_shadow.py`, `test_order_plan.py` | Cumple |
| RF-51 | `test_execution_shadow.py` (T54) | Cumple |
| RF-52 | `test_execution_shadow.py` | Cumple |
| RF-53 | `test_execution_engine_plan.py`, `test_execution_store.py`, `test_orders_commands.py`, `test_ea_tester_events.py`; real: T62 (la bandera) y T76c (el parámetro `InpKillSwitch`, sin bandera: `kill_switch`) | Cumple en las tres formas desde T76c (hallazgo M2: antes faltaba el parámetro y esta fila decía "Cumple") |
| RF-54 | `test_execution_engine_plan.py`, `test_execution_store.py` | Cumple |
| RF-55 | `docs/preregistro-ordenes-demo.md` v1.0, aprobado por el usuario y comiteado antes de la Etapa 1 (`7d4cc77`) | Cumple |
| RF-56 | `test_measure_spread.py`; real: T68 (`exploracion/spread_2026-11-04.md`) | Cumple |
| RF-57 | `test_execution_rules.py`; real: T69 (`MARKET_HOURS` en el `.env`) | Cumple |
| RF-58 | `test_execution_engine.py`, `test_p0_level_drift.py`; adenda aprobada (`a4da8c6`) | Cumple |
| RF-59 | `test_orders_commands.py` (`orders stage`, `orders record-test`, `orders review-plan`) | **Pendiente de T76**: las 10 pruebas a propósito de la Etapa 2 en la demo, con el usuario |
| RF-60 | `test_execution_engine_plan.py` (`auto` funciona como `confirm` hasta la Etapa 2) | Cumple |
| RF-61 | `test_execution_engine_plan.py` (`golden_master_pending`), `test_golden_master.py`; real: T67 (83 de 83) | Cumple; `golden_master_passed` se anota al empezar la Etapa 1 |
| RF-62 | `test_broker_write_guard.py`, `test_config_broker_account.py`, `test_execution_channel.py` | Cumple |
| RF-63 | `CLAUDE.md`, sección "Acceso a APIs de broker", aprobada por el usuario (`c82cfe5`) | Cumple |
| NFR-1 | `test_database_spec003_schema.py`, `test_execution_schema_guard.py`, `test_migrate_execution_schema.py`, `test_backup_execution.py`; real: T73 (ensayo sobre copias, respaldo y aprobación) | Cumple |
| NFR-2 | `fake_ea.py`, `test_fake_ea.py`; SUITE sin MetaTrader, sin `/mnt/c`, sin `.data/` y sin red; la lógica del programa, también en el probador (T62 a T67) | Cumple |
| NFR-3 | real: T74b en una copia descartable con el programa simulado; ninguna orden en la demo (`BM_DEMO_PLACEMENT_ENABLED = false`, con `test_mql5_constants.py`) | Cumple hasta la Etapa 2 |
| NFR-4 | `test_execution_channel.py` (escritura atómica, línea incompleta ignorada), `test_fake_ea.py` | Cumple |

## Auditoría externa del 2026-11-06 (A1, M1, M2, M3), corregida el 2026-11-27

Los cuatro hallazgos se verificaron contra el código y eran ciertos; se corrigieron en las tareas T76a a T76d (programa de
MetaTrader versión 1.11) y se probaron en el probador con cinco corridas (XAUUSD, 1 minute OHLC, 2026.10.28 a 2026.10.29;
las líneas reales están en `tests/test_ea_tester_events.py`).

| Hallazgo | Corrección | Evidencia del probador |
|---|---|---|
| A1: un evento puede perderse | Cola de reintento cada segundo; entradas y cierres con uid `ea-deal-<transacción>` y la hora de su transacción; la revisión de cada segundo vuelve a anunciar los que falten, también los del propio programa (el comentario de la orden dice cuál fue) | Con 6 escrituras que fallan, llegan los 6 eventos una vez cada uno; con la cola descartada se pierde solo `placed` y el resto reaparece del historial |
| M1: sin velas seguía con el precio actual | `touch_unknown` si `CopyRates` falla, no devuelve velas o la última tiene más de 10 minutos | `not_placed touch_unknown`, sin posición |
| M2: faltaba el parámetro del apagado | Entrada `InpKillSwitch` | `not_placed kill_switch` sin archivo bandera |
| M3: duplicados por plan | El programa busca en `processing\` los planes del mismo `trade_id` | El plan 51 se coloca y el 52 queda `already_processed` |

Límite conocido: `placed`, `rejected` y `sl_to_entry` están protegidos por la cola, pero no por el historial; si el programa se
reinicia con uno de ellos en la cola, se pierde. No afecta a los topes, que salen de las entradas y los cierres.

## Para T76

- Las 10 pruebas a propósito de la Etapa 2, en la demo y con el usuario presente (RF-59): apagado de emergencia,
  reinicio de MetaTrader con una operación abierta, orden duplicada, rechazo del broker, mitad sola, `breakeven_missed`,
  posición ajena en la cuenta, cambio de cuenta en MetaTrader, una segunda copia del programa y una intervención manual.
- Antes de la primera: encender la colocación en la demo (`BM_DEMO_PLACEMENT_ENABLED = true` y su test), anotar
  `golden_master_passed` (`python -m tools.golden_master --approve`), configurar `MT5_COMMON_FILES_DIR` y
  `DEMO_ACCOUNT_LOGIN`, y pasar por la Etapa 1 (10 planes revisados a mano, D32) antes de `confirm`.
- Con las 10 anotadas, el veredicto final de esta spec.

### Pruebas de la Etapa 2 hechas (T76)

| Prueba | Fecha | Evidencia |
|---|---|---|
| `kill_switch` (RF-53, RF-54) | 2026-11-30 | Demo `53056544`, programa 1.12, modo `confirm`, con la operación del plan 1000012 (US500, dos mitades de 1.3) abierta. El plan 11 (XAUUSD venta, 0.02 lotes) esperaba confirmación; `orders kill-switch on` a las 06:43:04 lo canceló (`Cancelled plans: 11`, evento `kill_switch` en `order_event`) y escribió `kill_switch.flag` en el canal. Al confirmar después, el wizard recalculó el plan 12 con `no order: kill_switch`; no se escribió nada en `requests/`, `instructions/` ni `processing/`. `orders kill-switch off` a las 06:44:22 borró el archivo bandera (registro de control: `on` y `off`, por `cli`). Las dos posiciones de US500 conservaron su stop y su objetivo. Anotada con `orders record-test kill_switch`. Observación: el wizard sigue preguntando "Send this order?" y la ansiedad con el interruptor encendido; el rechazo llega al recalcular (seguro, mejorable). |
| `second_program_copy` (RF-22, T59) | 2026-11-30 | Segunda copia arrastrada a BTCUSD M1 dos veces, con las operaciones de US500 (plan 1000012) y BTCUSD (plan 2000012) abiertas, 4 posiciones propias. Registro de Expertos: `did not start: another copy is already running for account 53056544 (BlastMaster\53056544\executor.lock is taken, error 5004)` y `stopped (reason 8)`; terminal: `initializing ... failed with code 1`, experto quitado. La copia original (XAUUSD M5) siguió escribiendo el estado (13:05:08 UTC), las 4 posiciones intactas, sin eventos nuevos. Anotada con `orders record-test`. |
| `foreign_position` (RF-35) | 2026-11-30 | Posición manual de XAUUSD 0.01 (sin número mágico del programa) abierta junto a las 4 posiciones propias. Al reiniciar el programa (10:50:39): `4 own positions, 1 others left alone (RF-35)`. El estado lista solo las 4 propias, cada una con su stop y objetivo; ningún evento ni acción sobre la ajena (el registro de eventos sigue en 7 líneas). Anotada con `orders record-test`. |
| `account_change` (RF-22) | 2026-11-30 | Entrada a una segunda demo de IC Markets (53174868) con las operaciones de US500 y BTCUSD abiertas. MetaTrader: `automated trading is disabled because the account has been changed`; el programa de la 53056544 se detuvo (`reason 6`) y su estado dejó de actualizarse; `orders status`: `program offline`, nada enviable. En la cuenta nueva el programa arrancó con su propia carpeta de canal (0 posiciones, trading apagado); blast_master escribe solo en la carpeta de la 53056544. Al volver a la 53056544 (11:08): el programa se volvió a poner, estado de la 53056544 escrito otra vez (`terminal_trade_allowed=1`), 4 posiciones propias con stop y objetivo, sin eventos nuevos (7), `orders status` sin `offline`. Límite: el registro de Expertos no mostró en ese momento la línea de arranque de la vuelta, aunque el candado y el estado sí. Anotada con `orders record-test`. |
| `mt5_restart_with_open_trade` (RF-36) | 2026-11-30 | MetaTrader cerrado por completo (programa detenido con `reason 9` a las 11:10:00) y reabierto con las 4 posiciones propias abiertas (US500 plan 1000012, BTCUSD plan 2000012). Programa cargado a las 11:10:09 y `started for account 53056544 … 4 own positions, 0 others left alone` a las 11:10:11. Sin eventos nuevos (siguen 7 líneas, los mismos `ea-deal-*`), nada colocado (`requests/` e `instructions/` vacías, `processing/` igual), las 4 posiciones con su stop y objetivo, `orders status` sin `offline`. La línea de arranque del registro de Expertos llega con unos 2 minutos de atraso, el estado no. Límite: no hubo un primer objetivo ni un movimiento de stop pendiente durante el cierre, así que no se probó retomar RF-30 (eso se probó en el probador, T65). Anotada con `orders record-test`. |
| `manual_intervention` (RF-37, RF-43) | 2026-11-30 | Cierre a mano, en la terminal, de la mitad B de BTCUSD del plan 2000012 (posición 2132583688, 58947.72, +35.64 USD, 11:42 GT). **Hallazgo:** el programa 1.12 no anunció nada: la transacción de cierre hecha en la terminal tiene `DEAL_MAGIC = 0` (`reason client`, confirmado con el historial) y `BmReportCloses` descartaba lo que no tuviera número mágico propio; el probador no lo cubría. **Arreglo (1.13, `6bb281c`):** el número mágico se toma de la transacción de entrada de la misma posición. Con la 1.13 el cierre salió desde el historial (`ea-deal-1716121603`, `manual_intervention`, `action=close`, hora real 17:42:30 UTC). Al abrir blast_master pidió el motivo (RF-43), quedó como evento `manual_reason` (17:55:25 UTC) y nada se bloqueó. Las otras 3 posiciones conservaron stop y objetivo. Anotada con `orders record-test`. |
| `duplicate_order` (RF-27) | 2026-12-01 | `tools/demo_t76_orders.py duplicate_order` escribió el plan reservado 998000001 con el mismo `trade_id` que el plan real 1000012 (US500, con sus dos posiciones abiertas). El programa lo rechazó a las 16:17:09 UTC: `not_placed`, `reason=already_processed`, detalle `open position with magic 300310000121 (plan 1000012 of the same analysis)`. No se abrió ninguna posición nueva y el balance no cambió. Es el mismo mecanismo que T76d ya verificó en el probador. Anotada con `orders record-test`. |
| `broker_rejection` (RF-33) | 2026-12-01 | `tools/demo_t76_orders.py broker_rejection` escribió el plan reservado 998000002 (XAUUSD, compra, 0.01+0.01) con el stop por encima del precio de entrada — el lado que no corresponde a una compra. El programa no revisa de qué lado queda el stop, así que la envió; el broker rechazó las dos mitades a las 16:20:30 UTC: `rejected`, `reason=TRADE_RETCODE_INVALID_STOPS`, detalle `Invalid stops`. No se abrió ninguna posición y el balance no cambió. Esta orden no es una que blast_master pudiera calcular (ver la limitación honesta del método en el diseño). Anotada con `orders record-test`. |
| `single_half` (RF-34) | 2026-12-01 | `tools/demo_t76_orders.py single_half` escribió el plan reservado 998000003 (XAUUSD, compra, 0.01+0.01) con el stop y `tp_a` del lado correcto y `tp_b` por debajo del precio de entrada — el lado que no corresponde a una compra. Resultado a las 16:21:36-37 UTC: mitad A llenada (ticket 2136915614, 3598.64, sl 3593.19, tp 3600.19, riesgo 5.45 USD) y mitad B rechazada (`TRADE_RETCODE_INVALID_STOPS`). Queda una posición real abierta, con su stop y objetivo correctos (ver estado: `position.4`). Esta orden tampoco es una que blast_master pudiera calcular. Anotada con `orders record-test`; la posición queda abierta para usarla, de paso, en la prueba de reinicio o de cierre manual si hiciera falta. |
| `breakeven_missed` — primer intento (RF-30) | 2026-12-01 | `tools/demo_t76_orders.py breakeven_missed` escribió el plan 998000004 (XAUUSD, compra, 0.01+0.01) con `tp_a` a +0.30 y `tp_b` a +3. Las dos mitades entraron (16:26:33 UTC); el deslizamiento mínimo disparó la recalculación de RF-31, que fija el primer objetivo a una unidad de ganancia (`|entry-stop|`=6) sin pasar `tp_b` — quedó igual a `tp_b` (3605.78). El oro subió rápido (unos 4 puntos en 2 minutos) y las dos mitades cerraron casi juntas por su objetivo (16:28:25 UTC, A `first_target` +4.31, B `final_target` +4.32): el `breakeven_missed` nunca tuvo ventana para dispararse. **No es un bug, es un diseño de prueba equivocado:** `tp_a` no estaba en la misma unidad que el stop, así que el deslizamiento (casi inevitable en una cuenta real) siempre lo iba a sobrescribir al valor de la unidad real, capado por `tp_b`. Corregido en el código (`tp_a`/stop a la misma unidad, 3; `tp_b` lejos, 20) y en su test, suite `2256 passed, 3 skipped`. Sin anotar con `orders record-test`: se repite. |
| `breakeven_missed` — segundo intento (RF-30) | 2026-12-01 | Plan 998000005 (XAUUSD, compra, 0.01+0.01), esta vez con `tp_a`/stop a la misma unidad (3) y `tp_b` lejos (20): las dos mitades entraron sin deslizamiento a 3608.93 (19:06 UTC). La A cerró en su objetivo a las 19:21:44 UTC (+3.66). El programa, que seguía en el gráfico, movió el stop de la B a la entrada a las 19:30:51 UTC (`sl_to_entry`) — RF-30 por su camino normal, no `breakeven_missed`: no hubo ventana, porque nadie quitó el programa del gráfico. **Lección de procedimiento (no de código):** avisar "ya llegó al objetivo" por este chat y esperar instrucción para quitar el programa tarda más que lo que demora el programa en actuar (corre cada segundo). Para el próximo intento, el programa se quita **apenas entran las dos mitades**, mucho antes de que el precio se acerque al objetivo — la orden de cierre en el objetivo la ejecuta el bróker en el servidor, no el programa, así que la A cierra igual aunque el programa esté afuera. B sigue abierta, ahora con su stop ya en la entrada (sin pérdida posible desde acá); se deja correr. |
| `breakeven_missed` — tercer intento (RF-30) | 2026-12-01 | Plan 998000006, mismo diseño (unidad 3, `tp_b` lejos). Las dos mitades entraron sin deslizamiento a 3611.99 (19:41 UTC); el programa se quitó del gráfico de inmediato (confirmado: el estado dejó de escribirse). La A cerró en su objetivo a las 19:52:27 UTC (+3.36, el bróker la cerró sin el programa). El precio volvió a bajar de la entrada, pero el programa estuvo afuera **más de una hora** (hasta las ~21:09) antes de volver a ponerse — en ese rato el precio siguió bajando hasta el stop original de la B (3609.36), que cerró solo, a las 20:58:33 UTC, `reason=sl` (−2.57 USD), antes de que el programa volviera a mirar. No es `breakeven_missed`: para esa salida la B tiene que seguir **abierta** (entre la entrada y su stop) cuando el programa vuelve — si ya tocó su stop, cierra normal, sin que el programa intervenga. **Lección de procedimiento:** la ventana entre "el precio bajó de la entrada" y "el precio llega al stop" puede ser corta; conviene volver a poner el programa apenas se nota el cruce bajo la entrada, no esperar. Efecto neto de los 3 intentos de esta prueba hasta ahora: +3.66 (1°) +3.33 (cierre manual del 2°) +3.36 −2.57 (3°) ≈ +7.78 USD, sin relación con el resultado de la prueba en sí. |
| `breakeven_missed` — cuarto y quinto intento (RF-30) | 2026-12-01 y 2026-12-04 | Plan 998000007 (01-12, 21:12 UTC) y 998000008 (04-12, 19:24 UTC), mismo diseño que el tercero (unidad 3, `tp_b` lejos). Las dos veces el precio bajó directo del stop sin tocar nunca el objetivo de la A (997000007: −2.92/−2.92; 998000008: −3.77/−3.77): ni `breakeven_missed` ni un cierre normal — un doble stop simple, porque el oro venía bajando en ese rato. No es un bug: el objetivo y el stop quedan a la misma distancia (unidad), así que cuál lado toca primero depende del movimiento del momento, no de la prueba. |
| `breakeven_missed` — sexto intento (RF-30) | 2026-12-04 | Plan 998000009 (19:31 UTC), oro bajando por tercera vez seguida: mismo resultado, doble stop sin tocar el objetivo (−3.73/−3.75). **Cambio para el séptimo intento:** `tools/demo_t76_orders.py breakeven_missed` ganó `--side` (`buy` por defecto, `sell` opcional) — elegir el lado a favor del movimiento del momento no cambia la prueba (RF-30 no distingue compra de venta), solo mejora la chance de que la A llegue primero antes que el stop. Suite: `2262 passed, 3 skipped`. |
| `breakeven_missed` — séptimo intento (RF-30) | 2026-12-04 | Plan 998000010 (19:37 UTC), primera venta (`--side sell`): entrada 3778.22, objetivo de la A 3774.90. El usuario reportó "ya llegó al objetivo" y, un minuto después, "está en 3780"; el registro de eventos no tiene ningún `first_target` para este plan — las dos mitades cerraron por `stop` (3781.09, −2.86/−2.89) a las 19:39:41 UTC, antes de volver a poner el programa. El precio nunca tocó el objetivo (abajo): subió directo al stop (arriba). Segunda vez que el reporte de "a ojo" no coincide con el archivo (la primera fue el 01-12, intento 4). **Cambio de procedimiento para el octavo intento:** confirmar el toque del objetivo leyendo `events/<hoy>.log` directamente (el cierre por `first_target`/`final_target` lo escribe el bróker en el servidor, sin ambigüedad), no por lo que se ve en el gráfico. Acumulado de los 7 intentos: −10.20 USD neto. |
| `breakeven_missed` — octavo intento y cierre de la prueba (RF-30) | 2026-12-04 | Plan 998000011: la A cerró en su objetivo a las 19:45:33 UTC (+3.33). El precio tocó 3780.90 (bajo la entrada, 3781.06) un momento, pero para cuando el programa volvió a ponerse (19:49:04, ~4 minutos después) ya había vuelto a 3782.15 — sobre la entrada. El programa movió el stop de la B a la entrada normalmente (`sl_to_entry`), no `breakeven_missed`. **Decisión explícita del usuario (2026-12-04): dar la prueba por cerrada.** En los 8 intentos en vivo (3 el 01-12, 5 el 04-12) la ventana real entre "el precio bajó de la entrada" y "el precio llega al stop o se recupera" resultó de uno a dos minutos, más corta que el tiempo de coordinación por este chat (avisar, confirmar, actuar en MetaTrader) — un límite operativo de este método, no del código. La mecánica en sí (A cierra por objetivo con el programa caído, precio ya bajo la entrada, cierre a mercado al volver) está verificada de forma determinística en el probador de estrategias (T64, `InpTesterBreakevenDelayS`, sin depender del movimiento real del mercado). Anotada con `orders record-test`. **Las 10 pruebas de la Etapa 2 quedan hechas.** |

### Arreglo de conciliación confirmado (2026-12-07)

`core/execution_results.py:reconcile()` no encontraba la transacción de cierre de una mitad cerrada a mano en la
terminal (magic=0 en esa transacción, mismo hallazgo que `BmReportCloses`), así que el plan 2000012 (BTCUSD real)
quedaba `unreconciled` para siempre. Arreglado el 2026-12-04 (reconoce la transacción por compartir la posición de
la entrada, no solo por el magic). Confirmado con `orders status` real el 2026-12-07: `2000012` quedó `reconciled`
(fila `demo_auto`, +0.71R). El conteo de órdenes conciliadas subió de 2/30 a **6/30** (liberó otras operaciones
reales que estaban en la misma situación).
