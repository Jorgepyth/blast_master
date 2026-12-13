# CLAUDE.md — blast_master

Espejo operativo de [ARCHITECTURE.md](ARCHITECTURE.md) (Fase 3 de un research de arquitectura verificado por comando — ver ese documento para el detalle completo con evidencia). `gemini.md` está confirmado obsoleto (Fase 1: describe un esquema plano single-DB con `risk_tier`, que no existe en el código — 0 ocurrencias verificadas por grep) — no lo uses como referencia de arquitectura.

## Qué es este repo

CLI interactivo (Click + Rich) de trading journal, multi-cuenta/multi-activo. Cada cuenta tiene su propia SQLite en `.data/flight_account_{cuenta}_{activo}.db`. El core calcula un "edge" direccional (`calc_edge`/`i_cd`) que alimenta un modelo de probabilidades, pasa por dos auditorías (eficiencia + táctica) y opcionalmente sincroniza a Notion vía un proceso separado.

## Comandos

- Ejecutar el CLI: `python cli/main.py` o `python -m cli.main`, desde la raíz (la función `trading` del `.bashrc` del usuario corre `python -m cli.main start`). Las dos formas funcionan desde T33b (spec 002, 2026-10-03); antes, `python cli/main.py` fallaba con `No module named 'core'`. Entrypoint `cli()` en `cli/main.py`. Subcomandos de la spec 002: `resolution-report` (velas contra el audit manual; escribe el `.md` en `.data/reports/`), `candles {status|import-legacy|export}`, `backfill [--apply] [--account ID] [--hide-unchanged] [--accept CAMPO]` (sin `--apply` solo muestra; con `--apply` pasa por ensayo sobre copias, backup de 24 h y la confirmación `APPLY`; `--accept` acepta todos los conflictos de un campo sin preguntar, N53) y `p2-model --trade-id ID [--model NAME]` (muestra el P2 sistemático registrado de un análisis; nunca escribe).
- **El día a día del usuario** (spec 002 cerrada el 2026-10-05):

  | Cuándo | Comando |
  |---|---|
  | Todos los días | `trading`; las velas se exportan solas (ver "Export automático" más abajo) |
  | Ver los win rates | `python cli/main.py resolution-report` |
  | Ver el P2 de un análisis | Ctrl+J en el detalle del análisis, o `python tools/p2_vista.py --trade-id ID` |
  | Cada tanto (mensual) | `python cli/main.py backfill --hide-unchanged` y, si hay algo, con `--apply` |
  | Si las velas no parecen entrar | `python cli/main.py candles status` y `.data/candle_export.log` |
  | Si no corrió el backup de las 8:00 o el USB no estaba montado | `sudo mount /mnt/d` y `python tools/backup.py backup` |
- **Nunca correr el CLI dentro de un worktree, ni siquiera `<subcomando> --help`**: el callback del grupo `cli()` llama a `get_active_engine()`, que crea en la carpeta actual un `.data/` con una cuenta vacía, y eso rompe la regla de correr los tests sin `.data/` (pasó el 2026-10-03). El `--help` del grupo solo, sin subcomando, no lo hace.
- Tests: `pytest` desde la raíz (`pytest.ini` fija `pythonpath = .` y `testpaths = tests` — un `pytest` sin argumentos ya solo recolecta la suite oficial en `tests/`, sin tocar `scratch/test_*.py`, que son exploratorios; para correrlos hay que invocarlos explícitamente, ej. `pytest scratch/test_sync_idempotency.py`).
- Sync manual a Notion: `tools/notion_sync.py` se invoca como proceso separado (`conda run -n blast_master env PYTHONPATH=. python tools/notion_sync.py`), no como import — ver `cli/main.py:859`.
- **Backup 3-2-1**: `python tools/backup.py {backup|restore|list|verify}` (ej. `python tools/backup.py backup --dry-run` o `python tools/backup.py restore --source b2 --date YYYY-MM-DD --target-dir .data/restored/`). Cron configurado a las 8:00 AM diario.
- **Pruebas manuales de flujos del wizard (Tactical Audit, Efficiency Audit, gates nuevos, etc.): usar siempre una Flight Session descartable, nunca `.data/flight_account_*.db` reales.** Desde el menú principal, `t` → Flight Sessions Workspace → crear sesión con cualquier nombre **y una clave de cuenta libre** (el prompt muestra `Keys in use: ...`). Hasta el 2026-10-05 una clave usada pisaba la cuenta: en la demo T61 la clave `000` borró la entrada de XAU de `.data/flight_sessions.json` (la DB quedó intacta y la entrada se restauró desde el backup); desde T61b una clave usada se rechaza y se vuelve a pedir. `FlightSessionManager.create_session()` (`cli/main.py:307-337`) genera una DB nueva y vacía (`flight_account_{idx}_{nickname}.db`) y la activa — cualquier registro de prueba queda ahí, nunca en las cuentas reales. Borrar la sesión al terminar (misma pantalla) también borra el archivo `.db` (`FlightSessionManager.delete_session()`, `:348-357`). Motivo: las pruebas automatizadas (`pytest`) usan SQLite `:memory:` creada con `Base.metadata.create_all()`, así que **nunca ejercitan el `ALTER TABLE` real** de las migraciones aditivas del shim de `init_db()` (`tools/database.py:268-etc.`) — para verificar que una migración de columna nueva corre limpio sobre una DB SQLite ya existente, aplicarla contra una *copia* de un archivo real (`cp .data/flight_account_001_xauusd.db /tmp/x.db && python -c "from tools.database import init_db; init_db('sqlite:////tmp/x.db')"`), nunca sobre el original. Ver ARCHITECTURE.md §15 ("Verificación manual") para un checklist completo usado como ejemplo real de este patrón.

## Arquitectura (resumen — detalle en ARCHITECTURE.md §2-§6)

`cli/main.py` es el hub: importa directamente `cli/ui_manager.py`, `cli/schemas/*.py`, `core/math_engine.py` y `tools/database.py`. No es una cadena lineal — `ui_manager.py` también importa `tools/database.py` de forma independiente. `tools/notion_sync.py` corre como subproceso de SO aparte, no in-process.

Modelo de datos real: 7 tablas (`unified_department`, `analysis_layer`, `efficiency_audit`, `tactical_audit`, `asset_config`, `asset_balance`, `emotion_catalog`) — las últimas dos sin ninguna clase ORM referenciada fuera de su propia definición (ver "Antes de tocar" abajo). Diagrama ER y de estados completos en ARCHITECTURE.md §5.

## Antes de tocar código en este repo

- **`tactical_audit.order_filled` (boolean) es la única señal de "¿se llenó la orden?"** — reemplaza a `tactical_audit.compliance` y `unified_department.trade_status` (ambos eliminados del código y de las 3 DBs de cuenta el 2026-08-12, DROP COLUMN con backup previo en `.data/archives/`). `compliance` mezclaba ejecución con un juicio subjetivo de calidad (Edge_valid/Invalid_edge/No_edge/etc.) que ya no se modela — el gate de KPIs (`core/analytics_engine.py:filter_executed_trades`) y el backtest (`core/backtest_engine.py:reconstruct_execution_outcome`) ahora usan `order_filled` + el signo de `r_multiple` (evidencia de mercado real), no una etiqueta manual. `trade_status` no tenía ningún consumidor analítico — era puramente informativo. `efficiency_audit.specific_bias_compliance` es un campo **distinto** (validez del sesgo estructural) y no fue tocado — no confundirlo con el retirado `compliance`.
- **25 filas de `flight_account_001_xauusd.tactical_audit` son setups analizados pero nunca colocados** (`trade_status='Trade_no_taken'` en el momento del DROP del 2026-08-12 — la columna ya no existe, así que esta lista es la única forma de reidentificarlas; recuperada del backup pre-DROP `.data/archives/backup_pre_order_filled_backfill_flight_account_001_xauusd_20260812_142323.csv`): `35be0fc7`, `70ea32f5`, `63564ff3`, `07336fa0`, `9dc2f626`, `386ea615`, `2d75c2d5`, `1998959d`, `48937943`, `b9c076bf`, `5e5b08e7`, `a4d31d37`, `e06dd235`, `2a7524a4`, `d55f09b2`, `478d3315`, `7ea316f3`, `38d0f2bb`, `b867b660`, `4a166533`, `db7de070`, `2237dc83`, `1b9d7fc1`, `d74b6b37`, `68ff0f26` (ids truncados a 8 chars). Las 25 tienen `order_filled=0` hoy (verificado 2026-08-23), pero **`order_filled=0` no es un proxy suficiente para volver a encontrarlas** — ese flag también cubre otro grupo casi disjunto (13 filas con el patrón placeholder `entry_price==closing_price`/`entry_time==exit_time`, de una corrección manual pre-rediseño del wizard, documentado en `jupyter/p2_order_filled_reached_entry.md`); la lista de arriba es la única fuente de verdad para "nunca se colocó la orden" specíficamente.
  - **No son candidatas de backfill de resultado de ejecución** (`r_multiple`, `pnl_and_cost`, `mfe_favorable`/`mae_adverse`) — no hubo ejecución, no hay resultado que reconstruir. 17 de las 25 no tienen ningún dato cargado (Motor B ni `entry_price`).
  - **Sí son válidas para otros análisis, sin blanket exclusion**: 8 de las 25 (`2a7524a4`, `2d75c2d5`, `35be0fc7`, `386ea615`, `478d3315`, `70ea32f5`, `7ea316f3`, `a4d31d37`) tienen Motor B evaluado (`gates_failed`/`confirmations_count`) — la calidad de la premisa se juzga al momento de colocar la orden, aplica exista o no fill; sus `tier_setup` ya están corregidos (fix del 2026-08-23, ver `tools/backfill_tier_setup.py`). 2 de las 25 (`478d3315`, `70ea32f5`) tienen `entry_price`/`entry_time` reales (no el placeholder `0.0`) — son targets de precisión genuinos que el mercado nunca alcanzó, válidos para el análisis de `entry_chase_R`/`fractal_entry` de `jupyter/custom_analysis.ipynb` (Secciones 15.B/16.B/17.B).
- **`tactical_audit` pasó de 1:1 a 1:many con `unified_department`** (comiteado en `ece30b3` — HEAD actual, ya no es working tree sin commitear — ver `/home/jorgecg/.claude/plans/actualmente-quiero-que-hagamos-robust-giraffe.md` para el diseño completo y `/home/jorgecg/.claude/plans/synchronous-puzzling-wand.md` para el estado de ejecución). Objetivo: registrar varias ejecuciones reales (escalar el mismo edge, retomarlo días después) sobre un mismo análisis sin crear uno nuevo cada vez. `efficiency_audit` sigue 1:1, sin tocar.
  - **Esquema** (`tools/database.py:156-163`): `TacticalAudit.id` dejó de ser la misma PK compartida con `unified_department.id` y ahora es un UUID propio (default `uuid4`); nueva columna `trade_id` (FK normal, no única, a `unified_department.id`, `ondelete="CASCADE"`, mismo patrón que `AnalysisLayer.trade_id` en `tools/database.py:84`) más `created_at`/`updated_at`/`notion_page_id`. `UnifiedDepartment.tactical_audits` (`:126`) es ahora `List["TacticalAudit"]` ordenada por `created_at` (antes `tactical_audit` escalar). `UnifiedDepartment.tactical_page_id` fue eliminado — su valor se traslada al `notion_page_id` de la primera fila durante la migración.
  - **CRUD** (`tools/database.py`): `update_record_state()` (`:413`) ganó el parámetro `tactical_audit_id` para editar una fila específica en vez de siempre insertar una nueva. `get_records_by_state()` (`:514`) mantiene su contrato de "un payload por análisis" — toma deliberadamente solo la fila táctica más reciente, no enumera todas las ejecuciones (documentado en su propio código). Nueva función `get_tactical_audit_sync_targets()` (`:627`) lista cada `(análisis, ejecución)` sin sincronizar a Notion, incluyendo ejecuciones agregadas después de que el análisis ya quedó `SYNCED` — la usa el sync de dos pasadas de abajo.
  - **CLI** (`cli/main.py`): `flow_new_analysis()` pregunta justo después de guardar (`:2808-2832`) si se quiere alimentar un Tactical Audit de una vez — al aceptar, llama a `flow_pending_audits()` con `preselected_trade_id`/`preselected_payload`/`preselected_choice="tac"`/`force_new_tactical=True` para saltar directo al wizard táctico sin pasar por el menú. `flow_pending_audits()` (`:2948`) ganó esos parámetros `preselected_*` más `state_rule` (`"promote"` mantiene la regla de siempre; `"preserve"` no degrada un registro que ya llegó a `READY_FOR_NOTION`/`SYNCED`/`COMPLETED`). Nueva `flow_add_tactical_execution()` (`:3954`, opción "7" del menú principal en `cli/ui_manager.py:213`) deja agregar una ejecución a **cualquier** análisis pasado sin importar su estado, con `state_rule="preserve"`. `flow_repair_analysis_audits()` (`:4432`) pregunta cuál ejecución reparar cuando un análisis tiene 2+ filas tácticas (`:4521-4533`) — reparar una no toca las demás.
  - **Vistas de lista**: las 3 queries raw-SQL de listado (grid "rolling 10" `cli/main.py:1178`, calendario mensual `:2280`, guard de borrado de assets `:4387`) cambiaron su `JOIN` de `t.id = u.id` a `t.trade_id = u.id` y ahora producen una fila por ejecución (no por análisis). La vista de detalle (`:1412`) sigue uniendo solo la ejecución más reciente (evita un cross-product incorrecto con `analysis_layer`) y lista las demás ejecuciones aparte (`:1430`) si las hay.
  - **`tools/notion_sync.py`**: `sync_records()` (`:95`) ahora es de dos pasadas — la primera (análisis `READY_FOR_NOTION`/`FAILED`) sincroniza cada fila táctica sin `notion_page_id` de forma independiente y solo promueve a `SYNCED` si todas quedaron sincronizadas; la segunda (`:182`), vía `get_tactical_audit_sync_targets()`, cubre ejecuciones agregadas después a un análisis ya `SYNCED` — crea solo la página Tactical nueva, nunca recrea la Efficiency.
  - **Bug real encontrado y arreglado al escribir el primer test de `sync_records()`** (no tenía ninguno): `map_tactical_payload()` (`tools/notion_sync.py:62`) pasaba `calc_edge` (columna `Numeric`, se lee como `Decimal`) directo al JSON sin convertir — cualquier sync de un Tactical Audit habría fallado con `TypeError: Object of type Decimal is not JSON serializable`. Preexistía en `HEAD`, sin relación con este rediseño. Arreglado con el mismo `safe_float()` que ya usaba el payload de Efficiency.
  - **`tools/report_data.py`**: tanto el merge principal de `load_report_data()` como el de `llm_df` (export a LLM) ahora unen por `trade_id` en vez de `id`, ya que `tactical_audit.id` dejó de coincidir con `unified_department.id`.
  - **Migración de datos reales — EJECUTADA 2026-08-25, con autorización explícita del usuario.** `tools/migrate_tactical_audit_1n.py` reconstruye la tabla `tactical_audit` (SQLite no permite alterar una PK in-place), con guard de producción, backup CSV y verificación `PRAGMA foreign_key_check`. Se validó primero contra copias descartables, luego se corrió contra las 3 DBs reales (`.data/flight_account_*.db`) tras un snapshot completo manual por `VACUUM INTO` (`tools/backup.py` no pudo usarse — requiere USB montado y credenciales Backblaze B2, ninguno configurado en este entorno). Resultado verificado, 0 filas huérfanas: `flight_account_001_xauusd` 72 unified/68 tactical, `_002_btcusdtp` 18/15, `_003_us100` 3/1. Ningún análisis real tiene todavía 2+ filas tácticas (la función es nueva). El script es idempotente — reconfirmado corriéndolo dos veces contra la misma copia.
  - **Tests nuevos/arreglados**: `tests/test_flow_new_analysis.py`, `tests/test_flow_add_tactical_execution.py`, `tests/test_notion_sync_two_pass.py` (los tres sin equivalente previo — `flow_new_analysis()`, `flow_add_tactical_execution()` y `sync_records()` no tenían ningún test antes de este trabajo). En `tests/test_repair_analysis_audits.py`: 3 tests que ya estaban rotos en `HEAD` (mockeaban `inquirer.select` pero no `inquirer.text`, usado por el prompt "Enter Record #") quedaron arreglados de paso, más un test nuevo para el caso de 2+ filas tácticas. Suite completa: 133/133, reverificada después de migrar las 3 DBs reales.
  - **Notebooks read-only afectados por el mismo cambio**: `jupyter/data_analysis.ipynb` tenía un `JOIN` crudo (`extract_trading_ecosystem`) que se había quedado en `ON u.id = t.id` mientras el resto del archivo ya usaba `trade_id` — corregido. `jupyter/custom_analysis.ipynb`/`custom_analysis.tmp.ipynb` (sin trackear, exploratorios, confirmados en uso activo) tenían 11 sitios con el mismo patrón — se agregó detección de esquema en runtime (`TACTICAL_HAS_TRADE_ID`, helper `_load_tactical_slice()`/`tactical_latest_df`) para que sigan funcionando tanto antes como después de migrar, deduplicando a la ejecución más reciente por análisis.
  - **`flow_add_tactical_execution()`'s tabla** (`cli/main.py:3979-3993`): `market_bias == "Choppy / Neutral"` se imprime como `"Choppy"` (antes envolvía a 2 líneas y desalineaba toda la tabla — arreglado 2026-08-25, mismo patrón `SHORTHANDS`/`no_wrap=True` que ya usan `render_ledger_table` y el grid de `flow_repair_analysis_audits`).
  - **Pendiente, sigue sin resolver**: el sync de dos pasadas de `tools/notion_sync.py` nunca se probó contra la API real de Notion, solo con `requests_mock`. La cuenta 001 tiene 68 registros preexistentes en estado `FAILED` (no causado por este cambio) que la próxima corrida real de `sync_records()` reintentará todos de una vez (pasada 1 cubre `READY_FOR_NOTION` + `FAILED`) — vale la pena investigar la causa raíz de esos `FAILED` antes de correr el sync real.
- **La fórmula del edge (`i_cd`) vive en `core/math_engine.py:calculate_edge_score`**, reusada por los 3 sitios que la calculan en `cli/main.py` (los 2 de `flow_new_analysis` — preview temprano de bias/probabilidades y el recálculo autoritativo del Step 3 review — y `recalculate_unified_metrics` en `flow_repair_analysis_audits`, `cli/main.py:~4806`). **Consolidado en `4f9428f` (2026-09-02)**: el antiguo "Defect 3" (Sitio 3 duplicaba la aritmética y comparaba por string en vez de enum) se eliminó — `get_dir_val`/`get_str_val` son ahora funciones de módulo únicas compartidas por los 3 sitios, validado contra un golden-master de 32 casos (0 divergencias enum-vs-string). Ya no hay copias independientes de la fórmula — si la cambias, un solo sitio (`calculate_edge_score`) basta.
- **`risk_usd` / `notional_size_usd` = `|ep−sl|·size·contract_size` / `ep·size·contract_size`** vía `tools/pnl_calculator` (Fase 2, ver ARCHITECTURE.md §12). El `contract_size` se lee de `config/contract_specs.py` (`CONTRACT_SPECS` + `SYMBOL_ALIASES`), derivado del reporte MT5 con `tools/derive_contract_multiplier.py`. Hoy solo `XAUUSD` (=100, alias de `XAUUSDT.P`) está `[VERIFICADO]`; `BTCUSD`/`NAS100` están `[NO VERIFICADO]` → el validator (Fase 2f, 2026-09-06) resuelve `_cs` una vez y pone los **seis** campos monetarios (`risk_usd`, `notional_size_usd`, `notional_size`, `capital_at_risk`, `pnl`, `pnl_and_cost`) en `None` + `logging.warning` cuando el símbolo no está VERIFICADO / es desconocido / falta `asset` (nunca bloquea el guardado). Antes de 2f solo `risk_usd`/`notional_size_usd` aplicaban `contract_size`; `notional_size`/`capital_at_risk`/`pnl` se persistían crudos (~100× mal en XAUUSDT.P). Backfill puntual de las 2 filas del wizard afectadas: `tools/backfill_fase2f_notional_capital_pnl.py` (ejecutado 2026-09-06, backup en `.data/archives/*.pre_fase2f_*`); las ~36 filas con `size=1` o símbolo NO VERIFICADO pre-2a quedan explícitamente fuera. El modelo pydantic `TacticalAudit` ganó `asset: Optional[str] = None` (transitorio, no es columna) — poblado en los 4 sitios de `flow_pending_audits` desde `payload.get("asset")`. `core/math_engine.calculate_algebraic_metrics` ganó el parámetro `contract_size` (default `None`≡1) y multiplica por él `notional_size`, `notional_size_usd`, `risk_usd`, `capital_at_risk`, `pnl` y (en cascada) `pnl_and_cost` (Fases 2b+2c+2e — excepción acotada, autorizada, ver el registro en ARCHITECTURE.md §12; `r_r`/`r_multiple`/`captured_*`/distancias son ratios y NO escalan; el resto de `core/math_engine.py` sigue off-limits). El repair flow (`recalculate_tactical_math`) resuelve `contract_size` y, si el símbolo es NO VERIFICADO, deja `risk_usd`/`capital_at_risk`/`notional_size`/`notional_size_usd` en `None` (constante `MONEY_FIELDS_REQUIRING_CONTRACT_SIZE` en `cli/main.py`). **Copias de la fórmula: 2** — el validator de `audit_tactical.py` y `calculate_algebraic_metrics`. `show_unified_detail` (panel de "Review History") ya NO reimplementa la aritmética (Fase 2d, 2026-09-06): trae `risk_usd`/`r_r`/`r_multiple`/`captured_mfe`/`trade_decision`/`size_source*` en el `detail_query` y muestra los valores persistidos (`"N/A (símbolo no verificado)"` / `"N/A (no calculado)"` si NULL); solo `dist_to_sl/tp`, `pnl`, `cost` se derivan con una llamada a `calculate_algebraic_metrics`. Migración histórica de `size` real (backfill desde MT5): ver ARCHITECTURE.md §11 y `tools/apply_historical_size_migration.py` (ya ejecutada 2026-09-03). Las columnas `size_source`/`size_match_confidence`/`size_migrated_at` ahora están en el modelo ORM `TacticalAudit` (`tools/database.py`) + el shim de `init_db()`. **Cuadro de P&L potencial** (`render_pnl_box`, ARCHITECTURE.md §13): efímero, en el wizard tras SL/Entry/Size/TP y antes de Entry Time; una sola inserción en el loop main-path de `flow_pending_audits` (las 3 rutas convergen ahí); guarda `session.state["_pnl_box_snapshot"]` (lista) contra reaparición en cada edit del panel final. **Corrección manual de las 9 filas SIN_MATCH — ejecutada 2026-09-15, con autorización explícita del usuario.** Las 9 filas de `SIN_MATCH_TRADE_IDS` (`tools/apply_historical_size_migration.py:77-87`, cuenta 001 XAUUSD, mayo-julio 2026) habían quedado con `size=1` a propósito porque su posición no aparecía en el export MT5 usado como fuente (`size_source='not_in_export'`). El usuario confirmó que los 9 fueron 0.01 lotes (tamaño estándar de la cuenta) sin necesidad de otra fuente — `tools/backfill_sin_match_size_manual.py` (dry-run por defecto, backup `VACUUM INTO` previo, verificación de aislamiento) corrigió `size→0.01` + `size_source='manual_correction'` + `size_migrated_at`, mismo patrón `size_source` que ya usaban otras 16 filas. **Los campos monetarios (`risk_usd`, `notional_size`, `capital_at_risk`, `pnl_and_cost`) NO se tocaron ni había que tocarlos**: se verificó numéricamente con `calculate_algebraic_metrics` que ya coincidían exactamente con lo que da `size=0.01` + `contract_size=100`, porque se habían calculado originalmente con la fórmula pre-Fase-2 (`size=1`, `contract_size` implícito en 1) y `1×1 == 0.01×100` — no hubo ninguna inflación real que corregir, solo la columna `size` estaba mal. Backup en `.data/archives/flight_account_001_xauusd.db.pre_sin_match_size_20260915_122310_856961`.
- **`get_active_engine()` (`cli/main.py:251`, guard de migración en `cli/main.py:263-268`) y `init_db()` (`tools/database.py:227`) hardcodean `flight_account_001_xauusd.db`** como cuenta por defecto/destino de migración legacy. Si trabajas en lógica multi-cuenta, no asumas que esta ruta se generaliza a otras cuentas — no lo hace.
- **`AssetBalance` y `EmotionCatalog`** (`tools/database.py:51`, `:58`) están definidas pero no se usan en ningún otro punto del código — no las asumas como parte de un flujo activo sin confirmar primero con grep.
- **Variables de entorno del modelo de probabilidades (`ICD_NO_TRADE_MAX`, `ICD_NO_TRADE_MIN`, `ICD_EDGE_CAP`) no están en `.env.template`** — si tocas `core/math_engine.py`, revisa el `.env` real del usuario, no solo la plantilla. A la inversa, `TACTICAL_SCALING_FACTOR` está en la plantilla pero no se lee en ningún sitio — no confíes en que cambiarla tenga efecto.
- **`jupyter/iterations.ipynb` ya no contiene la celda de `DROP TABLE`** que causó el incidente de producción del 27-jul-2026 — fue eliminada del notebook (verificado directamente: la celda ya no existe en el árbol de trabajo). Esto ya no es un riesgo activo; se deja la referencia solo para contexto histórico. Ver ARCHITECTURE.md §9(c) para el historial completo del incidente.
- **`TierSetup` es `A, B, C, D, F, SKIP`** (`cli/schemas/audit_tactical.py:13`) — no existe nivel "E". No asumas un rango continuo A-F.
- **Tier D/F es un gate duro, sin override, dentro del wizard de Tactical Audit** (`cli/main.py:3645-3773`, recitada 2026-09-16, desplazada desde `:3610-3763` por inserciones posteriores del gate emocional y Stop Deviation Journaling, rama "camino principal" de `flow_pending_audits`, ver ARCHITECTURE.md §14). Justo después de calcularse `tier_setup` (aritmética existente, `:3634-3643`, no `calc_edge`/P0-P4) y antes de BLOQUE 3 (SL/Entry/Size/TP), si el tier resuelve a D/F (o falla el cálculo — fail-closed) el wizard se detiene ahí: pide solo Lesson Learned + Visual Lesson Path, persiste un `TacticalAudit` con `order_filled=False` y `skip_reason=SkipReason.INVALIDADA_ANTES_DE_LLENAR` (valor **ya existente**, sin cambio de schema), y nunca llega a pedir campos de orden. No existe ningún flag/env var que lo desactive — no agregar uno. El menú "Edit a Field" del panel principal permite editar `Confirmation Status` a `S7_REVENGE_FORCED` sin la exclusión que sí tiene el prompt inicial, pero el `while True:` externo (`:3593`, desplazada desde `:3569`) recalcula `tier_setup` desde cero en cada vuelta (incluidas las que siguen a un edit) y el gate se vuelve a disparar solo — no hace falta cerrar ese loophole con código adicional, ya está cubierto por diseño y por `tests/test_tactical_tier_gate.py`.
- **Gate emocional (`anxiety_level >= 4`), independiente del Tier D/F de arriba y CON override** (`cli/main.py:3858-3877`, recitada 2026-09-16, desplazada desde `:3799-3818` por la inserción de Stop Deviation Journaling justo antes en el mismo bloque — ver más abajo — y de `ask_stop_deviation_reason()` antes de `flow_pending_audits`; ver ARCHITECTURE.md §15). `anxiety_level` es `1-5`, no `1-10` (`cli/schemas/audit_tactical.py:216`, `Field(ge=1, le=5)`) y se captura DESPUÉS de SL/Entry/Size/TP, en "BLOQUE 4" — pausa el guardado/journaling, no impide teclear datos de orden ni nada en el broker real. Si `anxiety_level >= ANXIETY_GATE_THRESHOLD` (`cli/main.py:305`), exige una justificación no vacía (`get_mandatory_text`) persistida en el campo nuevo `TacticalAudit.emotional_gate_override_reason` (columna aditiva, migrada vía el shim de `init_db()`, mismo patrón que `size_source`). Recalculado en cada vuelta del `while True:` de BLOQUE 2-5 (`:3593`, desplazada desde `:3569`) igual que el Tier D/F — bajar el nivel vía "Edit a Field" antes de guardar limpia el requisito solo, sin código adicional (`tests/test_emotional_gate.py`). **Decisión explícita (2026-09-16): NO se agregó override al gate de Tier D/F** para cubrir el mismo caso de forma unificada — eso habría revertido la política absoluta ya shippeada y testeada de esa sección; ambos gates quedan deliberadamente separados y con políticas distintas, no fusionar sin revisar esta decisión primero.
- **Stop Deviation Journaling: auditable, NUNCA bloquea** (`cli/main.py:3796-3835`, ver ARCHITECTURE.md §16). Distinto en naturaleza a los dos gates de arriba (Tier D/F y emocional, ambos bloquean) — este solo registra. `stop_slippage_r` (`(stop_loss - structural_invalidation) / (entry_price - structural_invalidation)`, con signo vía `get_dir_val()`) se calcula SIEMPRE que `unified_department.structural_invalidation` no sea NULL (`get_unified_structural_invalidation()`, `tools/database.py:554-565`); si es NULL, `stop_slippage_r` queda NULL, sin sustituto. Se ubica en el `while True:` de "camino principal", justo después del cuadro de P&L potencial (§13) y ANTES de BLOQUE 4 (donde vive el gate emocional) — recalculado en cada vuelta igual que los otros dos. Solo si `stop_slippage_r > 0` (stop táctico más angosto que el estructural) se exige una selección obligatoria de `StopDeviationReason` (`cli/schemas/audit_tactical.py:185-191`, 6 valores, texto largo aparte en `STOP_DEVIATION_REASON_LABELS` — patrón nuevo en este repo, no usa el `.value` largo de `FailureReason` porque el valor persistido debe ser un slug corto) y se ofrece una nota libre siempre opcional (`stop_deviation_note`, nunca validada). El trade avanza sin importar la razón elegida — no existe combinación de valores que bloquee. Reporte de solo lectura: `tools/audit_stop_deviation.py` (3 grupos siempre separados: `>0`, `<=0`, `NULL`). Tests: `tests/test_stop_deviation_journal.py` (4 casos, incluido el anti-loophole de editar Stop Loss antes de guardar).
- **La spec 002 (velas y auto-resolución) está cerrada (2026-10-05, `verdict: pass` en
  `specs/002-auto-resolucion-velas/validation.md`).** Lo que hay que saber antes de tocar estas piezas:
  - **Esquema:** columnas y una tabla nuevas por el shim de `init_db()`, migradas en las 4 DBs reales el 2026-10-03
    (T58). En `unified_department`, `analysis_start_time`, `mark_price_time` y `saved_at`, que el wizard llena desde
    ese día; las filas viejas quedan vacías. En `efficiency_audit`, `audit_registration_time` y
    `resolution_time_source`. Y `backfill_history`, que solo acepta inserciones: dos triggers abortan UPDATE y DELETE.
  - **`efficiency_audit.resolution_time` es la hora del primer toque según las velas, no la hora del guardado** (N1).
    El backfill real del 2026-10-05 (T63, corrida `e36eadb7`) movió las horas viejas del guardado a
    `audit_registration_time`, en 80 audits de XAU, 24 de BTC y 5 de US100. Los 5 de US100 quedaron con
    `resolution_time` vacía y `clock_unverified`, y se llenan en el primer backfill después de que su reloj se
    verifique (T49b). El reloj se verificó el 2026-10-13: falta correr ese backfill. `resolution_time_source` dice de dónde salió cada hora: `candles`, `corrected` (el operador) o el
    motivo por el que está vacía.
  - **Propuestas de los audits:** el Efficiency y el Tactical traen valores `(auto)` de las velas. Lo que el operador
    juzga nunca se propone: Real Bias B, emociones, gates, la lección (INV-8). `specific_bias_compliance` (Valid o
    Invalid) se calcula solo, de Bias A contra Real Bias B: dice si se dio la estructura anticipada, no qué nivel tocó
    el precio.
  - **MAE/MFE estructurales (cambio del 2026-10-16, plan.md §3.4):** el lado del nivel tocado se mide hasta las 48 h
    desde el ancla (hasta dónde llegó el precio); el otro, hasta la vela del toque. Los audits guardados antes aparecen
    como conflicto en el backfill. Desde el 2026-10-21, mientras no pasen las 48 h ese lado queda vacío (pendiente) y
    lo llena el backfill cuando cierra la ventana.
  - **Overlap es solo una etiqueta (N36, N52):** las propuestas siguen al primer toque. "Overlap Invalidation" se puede
    elegir a mano, pero nunca se propone.
  - **Export automático (`AUTO_EXPORT=true` en el `.env` del principal):** corre al abrir el CLI y al guardar un
    análisis (de fondo), al abrir un audit y antes de `resolution-report` y `backfill` (espera hasta 30 s). Los
    símbolos van de a uno, en un proceso aparte (`tools/auto_export.py`, `tools/candle_sync.py`). **Abre MT5 si está
    cerrado** (`mt5.initialize()`), y el usuario lo aceptó (N54). Con el mercado cerrado se saltea sin tocar el banco.
    Todo queda en `.data/candle_export.log`.
  - **Relojes del banco** (`.data/candle_bank/<SÍMBOLO>/status.json`): XAUUSD, BTCUSD, US500 (desde el 2026-10-05) y
    USTEC están verificados. USTEC se verificó el 2026-10-13 con 10 referencias propias (N43; la décima fue el mark price
    de un análisis de US100), y el banco recibió todo su historial: 740 velas semanales.
    - Una referencia se fecha con la hora de guardado (`created_at`), no con `mark_price_time`. Si el export corre justo
      después de guardar, puede caer fuera del rango exportado y contar recién en el export siguiente.
  - **Velas guardadas incompletas (BTCUSD, 2026-10-13).** El export del domingo 11-10 a las 15:57 guardó la vela de
    ~13:58 GT de cada temporalidad (8 velas, 1M a 1D) antes de que el broker terminara de llenarla. Los exports
    siguientes traían la versión final, y la fusión los rechazaba con `clock_misaligned (overlapping candles differ
    from the bank in ...)`.
    - **Cómo reconocerlo:** solo difiere una vela por temporalidad, todas con el mismo cierre, y el resto de la
      superposición coincide.
    - **Qué se hizo, con autorización del usuario:** se reemplazaron esas 8 líneas por la versión final del broker,
      con el candado del banco tomado. El respaldo está en `.data/archives/candle_bank_BTCUSD_pre_fix_20261013_073237`.
      El export siguiente fusionó.
    - **Pendiente:** que el export no guarde la última vela de una temporalidad cuando el precio lleva rato quieto,
      como en un fin de semana. Hasta entonces el problema puede repetirse.
  - **Registro del P2 sistemático (N38, N40, N42):** el P2 del modelo D de `tools/p2_backtest.py` se calcula para cada
    análisis nuevo (con `analysis_start_time`) de las cuentas reales, y se agrega a `.data/p2_model_log.jsonl`. Nunca
    se muestra en el wizard: se ve con `p2-model` y con la vista P2. Un modelo nuevo se suma en `P2_LOG_MODELS` con la
    fecha del día, sin cambiar la receta de uno existente.
  - **Vista P2 (2026-10-11):** Ctrl+J en el detalle de un análisis arma `.data/reports/p2_<id>.html` y lo abre en el
    navegador (`tools/p2_vista.py`). Muestra el P2 del operador, el de D y D600 con su cuenta por temporalidad, las velas
    de esas temporalidades con sus EMA y el resultado del análisis.
    - El P2 de cada modelo sale del registro; si no hay línea, se calcula al abrir con `model_p2`.
    - **Muestra el P2 sistemático siempre,** también con el análisis abierto (decisión del usuario). Desde ese día, el P2
      del operador ya no se compara a ciegas contra D.
    - **El P0 sistemático (O2-v1.0) aparece solo con el análisis resuelto** (tocó un nivel o pasaron 48 h; opción A del
      usuario, 2026-10-15). Antes, la vista dice cuánto falta y el dato no entra al HTML. Sale del registro del P0, o se
      calcula al abrir con `model_p0`.
    - Ctrl+J llega como salto de línea (LF) y Enter como CR, así que no se confunden.
  - **Velas semanales de los índices y el modelo D600 (2026-10-09):** D necesita 800 velas semanales cerradas (umbral
    del prompt original de P2 sistemático, para que la EMA200 semanal esté formada), así que en los índices da siempre
    `insufficient_history:1W`.
    - US500 tiene 739, desde 2012-08. Su 1D recién empieza en 2022, así que el 1W no se puede armar desde el 1D.
    - **Se resolvió con un modelo nuevo, D600** (`tools/p2_backtest.py:MODEL_D600`, en `P2_LOG_MODELS` desde el
      2026-10-09).
      - Es D con un mínimo de 600 velas semanales (`ModelSpec.min_bars`). Con 600 velas, el arranque de la EMA200 pesa
        0.26%: ya está formada.
      - Donde D tiene 800 velas (XAU, BTC), D600 da exactamente lo mismo.
      - No entra a `MODELS`, las evaluaciones históricas. `min_bars` solo entra a la receta si no está vacío, así que la
        huella de D (`20315fe7bfe2`) no cambió.
      - Probado con datos reales: en los 4 análisis de US500 del 05 al 08-10, D da `insufficient_history:1W` y D600 da
        un valor.
    - La otra alternativa, velas semanales externas, no se usó: rompe la regla de "solo velas verificadas" (T4).
    - USTEC tiene velas en el banco desde el 2026-10-13 (740 semanales): D600 corre ahí y D no.
    - El P0 sistemático no usa 1W: esto no lo afecta.
  - **Registro del P0 sistemático:** es igual al del P2, pero escribe solo después de cada export fusionado, no al
    guardar. Detalle en la sección "P0 sistemático y opción 2".
  - **Otras piezas:** las excepciones de toque por análisis en `config/auto_resolution.py:TOUCH_EXCEPTIONS` (N46), y
    la retención de `_incoming` en 3 corridas por símbolo (N47).
  - **Spec 003 (órdenes en la cuenta demo): en curso.** El estado está en `specs/003-ordenes-mt5/tasks.md`; la regla
    del broker, en la sección "Acceso a APIs de broker" de abajo.
    - **El Mark Price ya no se tipea (2026-11-29, T76f).** En un análisis nuevo es el precio de venta (bid) vivo de
      MetaTrader al guardar, leído del último estado del programa automático (solo lectura); `mark_price_time` es la
      hora de ese estado. Sin canal, sin programa o con un estado de más de 60 s, el análisis se guarda sin Mark Price y
      avisa. Un retroactivo o un clon con hora tipeada lo sigue tipeando. **El envío de órdenes nunca lo lee**: el plan
      usa el precio vivo y los niveles del análisis. Los tests dejan la cuenta del broker sin canal
      (`tests/conftest.py:_no_real_metatrader_channel`): ninguno lee el `.env` real.
    - **Un plan sin orden guarda por qué (2026-11-29, T76e).** `order_plan.detail` (lo que midió la regla) y
      `validation_price`/`invalidation_price` (los niveles que el plan juzgó, que el análisis puede cambiar después).
      Se ven con `python cli/main.py orders plans [--rejected] [--last N]`. Columnas nuevas por el shim de `init_db`:
      las DBs reales las reciben la primera vez que el CLI las abre; los planes anteriores las tienen nulas.
- **3 de los 8 valores de `LifecycleState`** (`PENDING_TACTICS`, `OPEN`, `COMPLETED`) no tienen transición de escritura confirmada en el código — si necesitas usarlos, verifica primero si de verdad hay un flujo que los setea o si vas a ser el primero en escribir esa transición.
- **Backup 3-2-1 (`tools/backup.py`): Operacional en producción**
  > **[Anotación ingresada por Antigravity — 2026-09-18]**: Esta sección y la infraestructura asociada fueron implementadas, configuradas y verificadas en producción por el agente Antigravity (no por Claude). La nota histórica de la línea 36 (`tools/backup.py no pudo usarse — requiere USB montado y credenciales Backblaze B2, ninguno configurado en este entorno`) queda **SUPERADA Y RESUELTA**.
  - **Infraestructura activa**:
    - **Medio 1 (Local / Staging)**: Snapshot consistente vía `VACUUM INTO` a `.data/backups/YYYYMMDD_HHMMSS/` para cada base de datos SQLite. Protegido por lockfile atómico (`.data/backups/.lock`, stale timeout 2h).
    - **Medio 2 (USB)**: Montado y verificado en `USB_BACKUP_PATH=/mnt/d/blast_master_backups` (unidad `D:\` en Windows mapeada a `/mnt/d/` en WSL2 vía `drvfs` persistido en `/etc/fstab`). `tools/backup.py:copy_to_usb()` incluye fallback graceful de `shutil.copy2` a `shutil.copyfile` ante `PermissionError` para compatibilidad con sistemas de archivos FAT32/exFAT de Windows que rechazan `copystat`/`utime` POSIX. **Ojo: el montaje no siempre sobrevive.** El cron dio 0/5 el 2026-10-01 y el 2026-10-03 porque `/mnt/d` no estaba montado (el 2026-10-02 dio 5/5). Si el resumen dice `usb=False`, revisar que el disco D: esté conectado.
    - **Medio 3 (B2 Cloud)**: Bucket `B2_BUCKET_NAME=blast-master-backups` en Backblaze B2 con Object Lock Governance (retención inmutable de 30 días contra borrado y ransomware). Cada artefacto subido se descarga inmediatamente y se valida por SHA256 (`b2_verified=True`).
  - **Descubrimiento multi-cuenta**: Descubre dinámicamente las bases desde `flight_sessions.json` (evita glob de `.data/*.db` para no arrastrar DBs temporales/huérfanas). Actualmente respalda 4 cuentas activas (`000` XAUUSD, `001` US500, `002` BTCUSD, `003` US100) más el propio `flight_sessions.json` y, desde el 2026-10-03 (spec 002, N48), el banco de velas como `candle_bank.tar.gz` (solo los CSV de temporalidades y el `status.json` de cada símbolo, ~6 MB comprimido) y, desde la spec 003 (T57), `.data/execution/` como `execution.tar.gz`: 7 artefactos en total. `restore` descomprime el banco en `<destino>/candle_bank/` y valida cada entrada antes de escribir (todo o nada).
  - **CLI (`tools/backup.py`)**:
    - `python tools/backup.py backup [--dry-run]`
    - `python tools/backup.py restore --source {local|usb|b2} [--date YYYY-MM-DD] [--target-dir DIR]`
    - `python tools/backup.py list --source {local|usb|b2}`
    - `python tools/backup.py verify --db-path PATH`
  - **Seguridad en Restore**: `_validate_restore_target()` bloquea cualquier intento de restaurar sobre `.data/` para proteger las bases vivas de producción (lanza `ValueError`). Destino por defecto: `.data/restored/`.
  - **Automatización**: Crontab diario a las 8:00 AM (`0 8 * * * /home/jorgecg/miniconda3/bin/conda run -n blast_master python /home/jorgecg/projects/trading/blast_master/tools/backup.py backup >> /home/jorgecg/projects/trading/blast_master/.data/archives/cron_backup.log 2>&1`) instalado mediante `scripts/setup_backup_cron.sh`.
  - **Estatus verificado**: 26/26 tests de backup pasando (`tests/test_backup.py`), suite completa 310/310 en verde, snapshot real ejecutado y verificado en los 3 destinos (5/5 artefactos), restore real de prueba descargado desde B2 y verificado con `PRAGMA integrity_check` (81 filas unified / 82 tactical en `flight_account_001_xauusd.db`).
  - **El banco de velas entra en el backup desde el 2026-10-03** (spec 002, N48). Reemplaza la decisión del
    2026-09-27 de dejarlo fuera: pesa poco (~2 GB por año en B2, centavos) y MT5 guarda poco historial de 1M, así que
    si se pierde el disco el 1M viejo del banco no se puede volver a descargar.

## Acceso a APIs de broker (lectura vs escritura)

Este repo accede al broker en **solo lectura** (velas, estado de la cuenta, transacciones), con **una única excepción
nombrada**: el módulo de ejecución de la spec 003 (`specs/003-ordenes-mt5/`), y **solo en la cuenta demo**
(`ICMarketsSC-Demo`, `DEMO_ACCOUNT_LOGIN`; D24, D26, RF-22). Aprobada por el usuario el 2026-11-04 (T74, RF-63).
- **Cómo:** blast_master nunca llama a MetaTrader. Escribe las órdenes como archivos en el canal
  `Common\Files\BlastMaster\<cuenta>\`, solo desde `tools/execution_channel.py` y `tools/execution_engine.py` (y
  `tools/ea_scenarios.py`, que escribe solo en la carpeta del probador). Quien coloca, modifica y cierra es el programa
  de MetaTrader `mt5/BlastMasterExecutor.mq5`, solo sobre las posiciones con su número mágico, y no arranca en una
  cuenta que no sea demo.
- **Guarda:** `tests/test_broker_write_guard.py` falla si otro archivo escribe órdenes o llama a una función de envío
  (RF-62). `MT5_COMMON_FILES_DIR` no tiene valor por defecto, y el canal se niega a escribir bajo `/mnt/c` dentro de
  los tests.
- **Para enviar:** activo con contrato y reloj verificados, topes de riesgo activos (1%, 3 análisis, −3% / −6%),
  apagado de emergencia disponible, golden master aprobado, modo `confirm` o `auto`, y las etapas del pre-registro
  (`docs/preregistro-ordenes-demo.md`).
- **En la demo**, la colocación sigue apagada en el código hasta T76 (`BM_DEMO_PLACEMENT_ENABLED` en
  `mt5/include/BlastMaster/Trade.mqh`).
- `MetaTrader5` sigue fuera de `requirements.txt`: los scripts de Windows (`windows_export/`) son de solo lectura, y
  los tests nunca se conectan a un terminal real (usan el programa simulado `tests/fakes/fake_ea.py`).
- Una cuenta real queda fuera de esta excepción: necesita su propia spec (D24).

**Reloj de las velas exportadas (trampa verificada 2026-09-22):** `copy_rates_range`
devuelve la **hora del servidor del broker** (UTC+3 en verano, UTC+2 en invierno)
codificada como si fuera UTC, no UTC real. Todo CSV exportado antes del 2026-09-22 está
corrido +3h: las entradas llenadas reales caían dentro de su vela 15M en 2/29 casos sin
desplazar, contra 26/34 con +3h. `windows_export/export_p2_ohlc.py` ahora convierte desde
la hora del servidor (`--server-utc-offset`, que por defecto se detecta del último tick y
exige mercado abierto), y `tools/p2_backtest.py:calibrate_clock_offset()` valida el reloj
contra fills + `mark_price` y aborta los pipelines si no cuadra. Para US100 el símbolo MT5
es `USTEC`, y su historia semanal (740 velas en el banco) no alcanza el mínimo de 800 de los modelos P2; D600, que
pide 600, sí corre.

## Auditoría de análisis de datos (`jupyter/*.ipynb`)

**Los notebooks de `jupyter/` no están auditados, y ya se encontraron bugs que invierten
conclusiones escritas en ellos.** Antes de reusar un número, una tabla o una "Lectura de
los resultados" de un notebook, verificá cómo se calculó. Una sesión futura dedicada puede
recorrerlos sección por sección con el checklist de abajo. Todo acceso a las DBs reales,
en solo lectura (`sqlite3 "file:.data/...db?mode=ro"`).

Bugs ya encontrados, como ejemplo de qué buscar:
- **`core/edge_analysis.py:analisis_edge()` cuenta todo análisis Choppy como pérdida.**
  `get_market_outcome()` da `Market_Outcome=0` para Choppy, y `sign(Px) != 0` se anota
  como fallo. Reproducido 2026-09-22: el win rate de P2 da 20/42 = 47.6%, pero 16 de los
  42 son pérdidas automáticas por Choppy. Sin ese efecto da 20/26 = 76.9%. Afecta a los
  cinco parámetros (P0 52→71%, P1 44→68%, P3 45→66%, P4 40→67%) y también a Net Profit,
  Profit Factor, Participación y Correlación. La conclusión de la Sección 7 de
  `custom_analysis.ipynb` (*"P2, P3, P4 por debajo de 50%, restan al compuesto"*) **no se
  sostiene**. **Sin corregir todavía**: es código de producción y cambia la Sección 7, así
  que espera decisión del usuario. `profit_factor_by_edge_bins()` tiene el artefacto espejo
  (Choppy `0 == 0` cuenta como acierto), ya señalado en la propia celda 86.
- **Cualquier análisis sobre CSV de MT5 exportados antes del 2026-09-22** está contaminado
  por el desfase de +3h (sección anterior).
- **Look-ahead por la vela en formación** (corregido 2026-09-23). `time` en los CSV de MT5 es
  la hora de **apertura** de la vela. `CsvOHLCProvider` filtraba `time < as_of`, así que la
  vela todavía abierta entraba con su cierre, máximo y mínimo finales. En 1W, un análisis de un
  miércoles veía el cierre del viernes. Ahora se usa `closed_bars()` (`time + duración <=
  as_of`), con tests en `tests/test_p2_closed_bars.py`. Todo número de modelos P2 o de
  baselines de tendencia calculado antes de ese día está inflado. Ejemplo: el consenso de P2
  daba 83% y, corregido, da 70%.
- **Ancla tardía** (corregido 2026-09-23). `resolve_anchor()` ancla en la primera `entry_time`.
  Esa hora llega una mediana de 30 min después del análisis y puede ser la de una orden nunca
  llenada. Para juzgar una decisión del análisis (P2, edge), medí desde el momento del análisis:
  `anchor_mode="analysis"`, que es `created_at` − 15 min. Nunca desde la entrada. `created_at`
  es el instante de "Confirm & Save", posterior a la carga de P2.
- **Etiquetas de exclusión cruzadas en `tools/p2_backtest.py`** (corregido): 25 de 26
  análisis "sin filas tácticas" sí tenían filas, con `entry_time` nulo.
- **Lectura de DBs no migradas:** una cuenta que el CLI no abrió desde la última migración
  aditiva de `init_db()` no tiene las columnas nuevas (US100 no tenía `stop_slippage_r` y
  3 más). `SELECT` de la entidad ORM completa falla con "no such column". El código de
  análisis de solo lectura debe pedir columnas explícitas, nunca migrar.

**Criterios de acierto (decididos 2026-09-27 y actualizados el 2026-10-03, spec 002).** La cifra
principal es **S4 estricto** (N51): gana el análisis que tocó primero el objetivo dentro de las 48 h
desde el ancla, y pierde el que tocó primero la invalidación en 48 h y también el que no llegó al
objetivo en 48 h (lo tocó después, o no tocó nada). No deja a nadie fuera. Al lado van **S1** (el
primer toque, sin límite de tiempo) y **S4** (lo mismo, pero solo los toques dentro de 48 h,
informando cuántos quedan fuera). S4 sale siempre igual o más alto que S4 estricto solo porque deja
fuera a los lentos, que en estos datos son casi todos pérdidas: no usarlo como cifra principal.
**Overlap** (hubo un análisis nuevo antes de la resolución) es solo una etiqueta: nunca excluye
análisis. Los retroactivos quedan fuera por defecto (R11), salvo los 7 de XAU recuperados después del
DROP del 2026-07-27 (N50, `RECOVERED_BACKDATED`). Implementación única: `core/outcome_metrics.py`.
Descartados: S2, S3 y S3b. Definiciones, ejemplos y motivos en `docs/criterios-de-acierto.md`.

Checklist para auditar un análisis:
1. **¿Contra qué verdad se mide?** Coexisten tres ground truths que no son intercambiables:
   la etiqueta `market_bias` × `specific_bias_compliance` (`get_market_outcome`), el precio
   (qué nivel estructural tocó primero, `core/p2_ground_truth.py`) y el signo de
   `r_multiple` (el trade real). Coinciden en dirección ~86% (etiqueta vs precio) y ~70%
   (precio vs trade).
2. **¿Cómo trata Choppy, los ceros y los NaN?** Ya aparecieron los dos artefactos opuestos:
   Choppy como victoria automática y como derrota automática.
3. **¿Hay look-ahead?** Cualquier dato con timestamp ≥ al del anchor, o velas con el reloj
   corrido.
4. **¿Qué filas entran y por qué?** Tamaño de muestra e intervalo de confianza. Con n de
   decenas, diferencias de 10 puntos suelen ser ruido (`core/stats_tests.py`).
5. **Reproducí el número titular desde la DB por fuera del notebook** antes de creerlo.
   Los outputs guardados pueden ser de un snapshot viejo de la DB.
6. **¿Usa S4 estricto como cifra principal, con S1 y S4 al lado, y trata Overlap como etiqueta?** Si
   usa otro criterio, tiene que decirlo y justificarlo.

### Evaluación "P2 banco v2" (temporalidades cortas), hecha 2026-09-29/30

Se evaluó si un P2 sistemático con temporalidades más cortas (1D, 2H, 1H, 30M, 5M) debería
reemplazar al modelo **D** como feedback impreso. Prompt: "v1.2 — P2 banco v2". Rama
`claude/p2-banco-v2-eval-f63a69` (worktree del mismo nombre), sin push ni merge.
- **Qué se evaluó:** cinco variantes de pesos fijos, **2A** a **2E**. Una sexta, **2F**, con pesos
  elegidos por walk-forward sobre una grilla. Todas contra **D**, contra el P2 manual del usuario
  (P2-DISC) y contra otros controles, en una familia de 13 modelos.
- **Pre-registro:** `jupyter/p2_banco_v2/preregistro.md`, versión 1.0 en `e99e69d` y 1.1 en `c43f2b7`.
  Cada versión se comiteó sola, antes de calcular cualquier predicción. El protocolo, con citas a la
  evaluación v1 y 13 discrepancias entre el prompt y el código, está en
  `jupyter/p2_banco_v2/00_protocolo.md`.
- **Qué commit trae qué:**
  - `eff7b85`: agrega el 2H al exportador, solo cuando se pide (`ON_DEMAND_TIMEFRAMES`). No se
    exporta por defecto ni entra al banco.
  - `8f09b2c`: agrega `tools/p2_bank_v2.py` (funciones puras), `tests/test_p2_bank_v2.py` y
    `jupyter/p2_banco_v2.ipynb`.
  - `0816ed9`: agrega el HTML y `resultados.csv`. Van en un commit propio porque tienen datos del
    journal y el repo tiene remoto en GitHub; se puede descartar.
- **Datos:**
  - Son 90 análisis (68 de XAU y 22 de BTC), con ancla en `created_at` − 20 min y resueltos por S1
    con velas de 1M.
  - El 2H nativo lo exportó el usuario y se lee directo de la carpeta del export. Coincide 100% con
    el 2H armado desde las velas de 1H.
- **Resultado:** ningún 2X reemplaza a D.
  - D acierta 25/38 = 66% (neto +12, p = 0.073). El mejor 2X, **2D**, acierta 23/36 = 64%. El P2
    manual del usuario acierta 26/47 = 55%.
  - Donde un 2X y D opinan los dos, **nunca apuntan para lados distintos**.
  - Corregido por la familia de 13 modelos, el mejor es D (p = 0.132).
  - La acción que fija la regla pre-registrada es **mantener D como feedback**, por un margen mínimo:
    solo pasa 2F fuera de muestra, con p = 0.047. Corregido por tres pruebas, sería 0.141.
- **Para no repetir:**
  - **No volver a buscar pesos sobre estos mismos 90 análisis.** Ya se usaron para elegir D y 2F.
  - La evidencia nueva sale solo de análisis creados después de `c43f2b7`: se vuelve a correr el
    notebook con los pesos de 2F congelados (2H 0.50, 30M 0.25, 5M 0.25).
  - El 66% de D es compatible con un acierto real de entre 50% y 79%. Si ese 66% fuera real,
    confirmarlo pediría unos 75 casos en los que D opine, o sea unos 175 análisis.
- **Hallazgos aparte:**
  - (a) Las velas 4H, 12H, 1D y 1W del banco guardaban cada vela de invierno dos veces, 1 h aparte y con
    el mismo OHLC; esta evaluación las quitaba al leer. **Arreglado en el banco el 2026-09-30** (spec 002,
    N44, T16c y T59c): se quitaron los 3.824 pares y el import legacy ya filtra todas las TF, así que ya no
    hace falta quitarlas al leer.
  - (b) El walk-forward de 2F usa, en 9 de los 45 análisis de prueba, resultados que todavía no se
    conocían. Repetido sin esos resultados da lo mismo.
  - (c) La 1D sola acierta 1 de 10, y un peso alto en 1D empeora cualquier combinación.
- **Pendiente de decisión del usuario:** el merge o push de la rama, y si se conserva `0816ed9`.

### P0 sistemático y opción 2 (2026-10-06 a 2026-10-11)

Rama `claude/p0-sistematico`, integrada el 2026-10-11 en `feature/tactical-tier-gate-df` y `main` (fast-forward, sin
push).

- **Evaluación pre-registrada (2026-10-06): resultado "Insuficiente" (D18).**
  - Se probaron fractales de 2 velas con Fibonacci: modelos A a H, cada uno con su gemelo de niveles falsos (placebo).
  - Los niveles de Fibonacci reaccionan igual que niveles falsos cercanos: XAU OR 0.97 [0.82, 1.14]. Ningún modelo le
    gana al azar ni al P0 del operador.
  - Pre-registro y protocolo en `jupyter/p0_sistematico/`, commits `3c12d0f` a `60f9171`. El notebook ejecutado
    (`jupyter/p0_sistematico.ipynb`), su HTML y `resultados.csv` tienen datos del journal: se sacaron de la historia
    antes del primer push (2026-10-11) y quedan solo en el checkout principal, sin seguimiento.
  - El confirmatorio ya corrió una vez: no volver a correrlo.
- **Visor (opción 3):** `tools/p0_visor.py` y `jupyter/p0_visor.ipynb`.
  - Por short-id, dibuja los fractales y Fibonacci de cada TF.
  - El operador puede elegir su tramo A→B, por letra o por la fecha de la vela, y se recalcula el P0.
  - Oculta por defecto lo que pasó después del ancla.
  - Los HTML de casos (`jupyter/p0_visor_casos/`) no se commitean: tienen datos del journal.
- **Opción 2 (las reglas del operador):** `docs/p0-reglas-opcion2.md`, v1.0 congelada en `ac00ae8`.
  - El motor es `core/p0_tramos.py`: pivotes de al menos 2 ATR14 de la TF, quiebre con 2 cierres seguidos, y A y B
    como los lee el operador.
  - `tools/p0_opcion2.py` agrega la lectura D8, con eventos que vencen a las 10 velas, y combina las TF de abajo hacia
    arriba.
  - El modelo congelado es `O2-v1.0` (`MODELS_BY_NAME`, huella `0265dd400d07`). Cambiar un valor es una versión
    nueva, nunca un arreglo.
  - En los 97 análisis de la evaluación da 39/71 en S4 estricto (+7), contra 34/65 (+3) de B y 43/91 (−5) del P0 del
    operador. Es optimista y no se distingue del azar.
- **Hallazgos de la calibración** (velas anteriores al 2026-05-15):
  - Ninguna regla de quiebre predice mucho; el margen en ATR suma unos 3 puntos, sin significancia.
  - Un pivote más grande no hace más confiable su quiebre.
  - Un rechazo en un nivel de Fibonacci deja de servir a las 3 velas, y pasa lo mismo con los niveles falsos.
  - Los P0 y P2 sistemáticos coinciden en 35 de 36 análisis donde opinan los dos: combinarlos no aporta.
- **Medición prospectiva** (§9 del doc, con sus adendas):
  - Entran los análisis de XAU, BTC, US500 y USTEC con ancla posterior a 2026-10-09 17:00 GT, medidos con S4
    estricto. USTEC entró con la adenda `3d099ec` (2026-10-14), con sus dos análisis ya guardados (`c01c9e93`,
    `d4f26e3b`), antes de mirar su resultado.
  - **Un análisis sin objetivo o sin invalidación queda fuera** (filtro `no_levels`, el mismo de la evaluación): sin
    los dos precios no hay carrera que medir. Pasa con los análisis Choppy que se guardan sin niveles: en US500, 5 de 6
    desde el 2026-09-28; en oro, 5 de 35. Además de achicar la población, sesga H3, que gana sobre todo en análisis
    Choppy en los que el P0 sistemático sí ve dirección. Se le recomendó al usuario cargar los dos precios también en
    los Choppy.
  - La decisión llega a las 190 opiniones del modelo y se compara contra el **azar justo** (adenda `8e52447`), no
    contra 50%. El azar justo es el acierto de 10,000 sorteos con la misma mezcla de Long y Short del modelo, y da
    alrededor de 44%: en S4 estricto, que en 48 h no se toque ningún nivel es pérdida para cualquiera. Contra 50%, la
    prueba habría tenido 28% de chances de confirmar un acierto real de 55%; contra el azar justo, 91%.
  - Desde `f0fade9`, la decisión principal se mira en tres cortes: a las 63, 127 y 190 opiniones (O'Brien-Fleming).
    "Sirve" pide p unilateral menor que 0.0015, 0.0182 y 0.0436, con 100,000 sorteos. "No sirve" se decide solo a las
    190. Cada corte usa exactamente las primeras N opiniones por orden de ancla.
  - Dos hipótesis de asistente: H1, el P0 del operador cuando el sistema no opina (se decide a los 66 casos); H2, el
    P0 del operador contra su propia tesis (a los 29).
  - H3 (`bf74600`): el edge del operador con el P0 sistemático en lugar del manual, recalculado con
    `calculate_edge_score` y sus P1 a P4. En los 97 análisis, sin haberlo registrado antes, acertó 65% con neto +17,
    contra 59% y +11 del edge real: el P0 sistemático dejó en Choppy 15 análisis en los que el edge real había acertado
    5. Se decide junto con la principal, con una prueba de signos en los análisis donde los dos edges difieren.
    Desde `8fd328f` tiene dos partes: H3a (solo P0 sistemático) y H3b (P0 sistemático y el P2 de D600), corregidas
    con Holm. En los 97 dieron lo mismo: cambiar el P2 movió 4 análisis.
  - Las miradas cada 3 meses, desde el 2027-01-09, son solo descriptivas.
  - **No buscar valores ni reglas sobre esos análisis.**
  - **El P2 sistemático está a la vista** (vista P2, Ctrl+J): la población se mide entera así, y H3 responde para ese
    régimen, no a ciegas (adenda "el P2 sistemático se ve siempre"). **El P0 sistemático se ve solo con el análisis
    resuelto** (adenda del 2026-10-15): H1, H2 y H3 responden para ese régimen. P0 a P4 se cargan antes de guardar, así
    que la vista no toca las capas de su propio análisis; el efecto posible es de aprendizaje entre análisis.
  - **El cálculo también quedó fijado antes de tener datos:** `tools/p0_prospectivo.py` (adenda "el script de la
    medición"). Desde la raíz del checkout principal, `python tools/p0_prospectivo.py` muestra cuánto falta para cada
    corte y cada hipótesis, y el resultado solo de los que ya llegaron a su número. `--descriptivo` agrega las cifras
    acumuladas, para las miradas trimestrales. Solo lee.
- **Registro en segundo plano** (`1bcd240`, `tools/p0_model_feedback.py`):
  - Agrega a `.data/p0_model_log.jsonl` una línea por análisis nuevo de las cuentas reales y por modelo de
    `P0_LOG_MODELS` (`config/auto_resolution.py`). Usa el formato, los reintentos y el candado del registro del P2.
  - Corre solo en el catch-up después de cada export fusionado (`tools/candle_sync.py`), nunca al guardar.
  - Usa solo velas cerradas en el ancla, así que da lo mismo cuándo corra.
  - No se muestra en el wizard, y no tiene un comando como `p2-model`.
  - Para ver que escribe: después de un export fusionado con análisis nuevos, `.data/candle_export.log` dice
    `P0 model log: N new line(s)`.
- **Push del 2026-10-11, sin los datos del journal.** Sacarlos de la historia cambió los identificadores de los commits
  posteriores al 2026-10-06, con las mismas fechas. Este archivo ya cita los nuevos. Las adendas del plan citan los
  viejos, y la tabla de equivalencias está al final de `docs/p0-reglas-opcion2.md`.

## Estándar de este repo para research/arquitectura

Este proyecto ha tenido descripciones de arquitectura contradictorias entre sesiones (ver ARCHITECTURE.md, encabezado). El estándar establecido: **ningún claim arquitectónico se acepta sin comando verificado**, citado con archivo:línea. No repitas narrativa de sesiones anteriores (incluida la de este mismo archivo) sin volver a verificarla si ha pasado tiempo o el código pudo haber cambiado — trata este documento como snapshot verificado en su fecha de generación, no como fuente perpetua de verdad.
