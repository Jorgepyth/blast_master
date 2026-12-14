# Tareas — Spec 003: órdenes automáticas en la cuenta demo

- **Fecha:** 2026-10-28.
- **Fase:** F5. **Aprobada por el usuario el 2026-10-28.**
- **Base:** `spec.md` (aprobada en `1bf527c`) y `plan.md` (aprobado en `3808271`).
- **Ritmo:** una tarea por turno, con la suite en verde y la salida mostrada (F7). Desde el 2026-10-29, a pedido del
  usuario, por lotes: tarea tras tarea, un commit por tarea, parando solo donde hace falta el usuario.

**Convenciones**
- `WT` = `/home/jorgecg/projects/trading/blast_master/.claude/worktrees/spec-003-ordenes-mt5-b048db`, sin `.data/` ni
  `.env` reales.
- **SUITE** = tres pasos, siempre en `WT`:
  1. `ls -d $WT/.data` debe fallar (no existe);
  2. `/home/jorgecg/miniconda3/envs/blast_master/bin/python -m pytest -q -p no:cacheprovider`;
  3. `ls -d $WT/.data` vuelve a fallar después de correr.
- "En verde" significa `0 failed`, con el conteo de `passed` informado. Referencia de partida: `1392 passed,
  3 skipped`.
- La guarda de `tests/conftest.py` (spec 002) ya hace fallar cualquier test que abra algo bajo `.data/` o `/mnt/c/`.
- **🖐 = tarea manual:** necesita que estés presente o tu aprobación explícita (MetaTrader abierto, datos reales o
  documentos protegidos).
- **Ninguna tarea coloca una orden en la cuenta demo, salvo T76.** El comportamiento del programa automático con
  órdenes se prueba en el probador de estrategias de MetaTrader, que simula. Las órdenes en la demo empiezan en la
  Etapa 2, con el sistema terminado (D3): T76 se hace ahí, con cada orden confirmada por el usuario en ese momento.
- **Ninguna tarea corre el CLI en `WT`:** abrirlo crea `.data/` (CLAUDE.md). Las comprobaciones con MetaTrader usan
  programas sueltos (`python -m tools.…`), que no abren blast_master; el CLI se prueba con `CliRunner` en los tests.
- **La rama no se integra al checkout principal antes de T73** (consistencia, K3): `init_db` migra cada DB al
  abrirla, y la migración de las DBs reales tiene que pasar antes por las tres puertas.

## Estado y pendientes (actualizado 2026-11-02, para seguir en otra sesión)

- **Rediseño de las pantallas de órdenes (2026-12-13):** sección O (`U1` a `U9`), solo presentación. Las ramas que
  pedía integrar antes ya están en `main` (ver abajo); no espera a las 30 órdenes conciliadas de T76. Empieza por las
  decisiones de `U1`; el prompt de arranque está en `prompt-arranque-ux.md`.
- **Traspaso del 2026-12-07 — leer esto primero, antes del traspaso del 2026-11-26 de abajo (ya superado).**
  - **Hecho: las 10 pruebas a propósito de la Etapa 2 (T76).** Las 9 con evidencia real en `validation.md`;
    `breakeven_missed` cerrada por decisión explícita del usuario el 2026-12-04 después de 8 intentos reales (la
    mecánica ya estaba verificada de forma determinística en el probador, T64) — detalle completo en `validation.md`.
    `orders stage` no tiene ninguna prueba pendiente.
  - **El otro criterio de la Etapa 2, 30 órdenes conciliadas sin diferencias, sigue en curso.** Estaba trabado en
    2/30 por un bug real en `core/execution_results.py:reconcile()` (una mitad cerrada a mano en la terminal queda con
    `magic=0` en su transacción de salida, y la conciliación la buscaba solo por el número mágico — nunca la
    encontraba). Arreglado y comiteado el 2026-12-04 (`351ddeb`, 4 tests nuevos), confirmado en vivo el 2026-12-07
    (subió a 6/30). Desde entonces sube solo, con cada análisis real que se guarda y cierra.
  - **Si el usuario dice que ya tiene las 30:** correr `/home/jorgecg/miniconda3/envs/blast_master/bin/python
    cli/main.py orders stage` desde el checkout principal (nunca desde un worktree) con MetaTrader abierto, para que
    la conciliación corra y el conteo quede al día antes de confirmarlo. Si de verdad da 30/30 (y las 10 pruebas
    siguen `done`), **lo único que falta es escribir el veredicto final de `validation.md`** (RF por RF, INV por INV,
    NFR por NFR — ya hay un borrador de la mayoría, hecho en T75) y cerrar T76. Con T76 cerrada, la spec 003 completa
    queda cerrada: falta solo RF-63 (a mano, con aprobación del usuario, reemplazar la sección "Acceso a APIs de
    broker" de `CLAUDE.md` por la excepción nombrada de spec.md §9).
  - **Integración a `main`: hecha el 2026-12-13, con autorización explícita del usuario.** Se fusionaron, en este
    orden y con merge (no rebase, para que los commits que cita este archivo sigan existiendo): esta rama
    (`claude/spec-003-t76-continuation-fe1f7f`), el commit `8147f73` (T76e y T76f, de
    `claude/blast-master-confidence-intervals-5d552a`) y la rama del rediseño de pantallas
    (`claude/spec003-trading-output-63e4e4`, sección O). `main` avanzó por fast-forward hasta el merge `5126f2b`
    (SUITE `2289 passed, 3 skipped`). La migración de las 3 columnas de T76e se probó antes sobre copias de las 4
    DBs reales: sin filas perdidas, los 8 triggers iguales, `integrity_check ok`; las reales se migran al abrir el CLI.
- **Hecho:** T1 a T76f y T32b, T37b, T45b, cada una con su registro "Hecho" abajo, y las correcciones R1 a R6 de la
  revisión externa del 2026-11-01 (sección K2). **Etapa 0 completa el 2026-11-04** (`SPREAD_MAX_PRICE` agregado al `.env` con la aprobación del usuario; `stage0_missing` no encuentra nada). **Sigue:** T76 (las 10 pruebas de la Etapa 2 en la demo, la última tarea); de T76 en adelante son
  🖐 (MetaTrader abierto y el usuario presente).
- **Balance de la demo: 20,000 USD (decisión del usuario del 2026-11-05).** Con el 1% y dos mitades de al menos el lote mínimo, la demo de 1,700 dejaba sin orden casi todo el oro: el tamaño mínimo arriesga una mediana de 79 USD en XAUUSD, 61 en USTEC, 28 en BTCUSD y 8 en US500 (90 análisis con dirección desde mayo). Con 20,000 entran los 90; con 5,000, 37 (5 de 49 de oro). Los criterios de la validación están en unidades de riesgo y porcentajes, así que no dependen del balance. Cómo operar una cuenta real más chica (más riesgo, una sola posición u operar solo lo que cabe) es de la spec de la cuenta real (D24). Cambia `DEMO_ACCOUNT_LOGIN` si la demo es una cuenta nueva.
- **Traspaso del 2026-11-26 (para seguir en otro chat; leer esto primero).**
  - **Hecho:** T1 a T75 y la validación (74 de 75); el golden master (83 de 83) y el backtest completo del 2026-11-14 en el
    probador (99 de 99 operaciones iguales a la simulación, +5,142 USD sobre 20,000, caída máxima 4.7%, riesgo medio por
    operación 0.87%, ninguna sobre 1% del balance del momento). La demo tiene unos 21,700 USD. `EXECUTION_MODE=suggest`,
    `golden_master_passed` anotado, Etapa 0 completa.
  - **Pendiente de código y pruebas, en este orden:**
    1. **T76a a T76d: hechas el 2026-11-27** (programa versión 1.11, `5ceb637`; las cinco corridas del probador, con sus
       líneas reales en `tests/test_ea_tester_events.py`, y RF-53 y `validation.md` corregidos). Falta solo poner la
       versión 1.11 en el gráfico de la demo: quitar el programa y volver a arrastrarlo.
    2. **Etapa 1: cumplida el 2026-11-27** (12 planes distintos revisados, todos `matches`; ver abajo).
    3. **T76:** encender la colocación en la demo (`BM_DEMO_PLACEMENT_ENABLED`, su test), `EXECUTION_MODE=confirm`, 30
       órdenes conciliadas y las 10 pruebas a propósito; después el veredicto final de `validation.md`.
  - **Hallazgos de la Etapa 1 que piden una decisión del usuario (no se resolvieron):**
    - **Oro y el tope de spread:** de 9 planes de XAUUSD, **ninguno tuvo orden**: 4 `spread_too_wide` (spread 0.16 a 0.21
      contra el tope de 0.14 del pre-registro, el p99 de 14 días; a las 06:40-07:15 GT, que es cuando el usuario guarda), 1
      `stale_data` y 2 `lot_below_minimum` (stops de 110 y 126 dólares: el lote mínimo arriesga más del 1%) y 2 Choppy. Si
      sigue así, la Etapa 3 casi no tendría oro, que es la mayor parte de la ganancia del backtest. Opciones: medir de nuevo
      el spread de los últimos días y por hora (`windows_export/measure_spread.py`), un tope por hora, o aceptar que el oro se
      opera menos. Cambiar el tope es una versión nueva del pre-registro (`docs/preregistro-ordenes-demo.md`), antes de la Etapa 3.
    - **Resuelto el 2026-11-27 (decisión del usuario: preparar la versión 1.1).** No era la hora ni la suerte: el 0.14 salió
      del historial de ticks (`copy_ticks_range`), y la orden se valida contra la cotización del terminal
      (`SymbolInfoTick`: `status.txt` y `Checks.mqh`), que en el oro es 0.10 más ancha (bid −0.05, ask +0.05). Medido de 06:58 a
      07:35 de Guatemala, 2,213 muestras de 1 s: spread del sistema mínimo 0.15, mediana 0.20, p99 0.23, máximo 0.27; en el
      historial de la misma ventana, mediana 0.10 y p99 0.14; diferencia media 0.100; 1 de 206 cotizaciones del estado existía
      en la historia. Con 0.14 el oro no habría enviado ninguna orden. **Pre-registro 1.1: tope del oro 0.24** (0.14 + 0.10, la
      regla de D39 sobre lo que ve el sistema). No hace falta un tope por hora (solo 14:00–15:59 GT es distinto, y sigue
      bloqueado). El efecto se comprobó solo en el oro.
      - **(a) `.env`:** el usuario cambió `SPREAD_MAX_PRICE` del oro a `XAUUSD=0.24` el 2026-11-27.
      - **(b) Segunda medición del estado, el mismo día** (07:44 a 08:25 GT, 2,460 muestras): spread mínimo 0.15, mediana
        0.19, p99 0.20, máximo 0.21; diferencia media con el historial 0.100 (bid −0.05, ask +0.05); 0 de 232 cotizaciones del
        estado existían en la historia. Confirma el +0.10, pero **no es una muestra independiente** (mismo día): falta otra
        mañana (por ejemplo un lunes) antes de dar el p99 por firme. Con las dos ventanas (4,673 muestras) el máximo fue 0.27,
        así que 0.24 bloquea unos pocos momentos (10 de 2,213 en la primera ventana, 0 en la segunda).
      - **(c) Respuesta del chat del probador** (solo lectura, backtest del 2026-11-14): el probador usó un spread de entre
        0.05 y 0.10 (las 27 ventas de oro entran exactamente al bid; las 19 compras, de 0.05 a 0.10 sobre el bid, mediana
        0.07), cerca del de las barras y no del 0.20 del terminal. El tope de spread estaba **desactivado** en esa corrida
        (`spread_max_price=1000000`, `spread_max_pct_of_risk=100`, también sin topes de exposición ni de riesgo), y no hubo
        ningún `spread_too_wide`. De las 46 operaciones de oro, con el spread del terminal (historial + 0.10, entre 0.15 y
        0.21): con el tope de 0.14 pasan 0 de 46, con 0.24 pasan 46 de 46. Pagar 0.10 más por operación cuesta unos 18 USD
        sobre los 2,652 del oro (0.7%; 0.4% del total de +5,142) y del 0.10% al 0.45% de la unidad de riesgo por operación.
        Apoya el 0.24. Margen a vigilar: el máximo del backtest fue 0.21 y el p99 en vivo 0.20–0.23; revisar los
        `spread_too_wide` del oro en las primeras semanas de `confirm`.
      - **`lot_below_minimum` del oro (stops de 110 y 131 dólares): decisión del usuario del 2026-11-27, se dejan como están.**
        Siguen siendo por el balance de 21,700 USD (el lote mínimo exige 22,032 y 26,136); sin cambio de balance.
    - **Etapa 1 cumplida el 2026-11-27:** 12 planes distintos revisados, todos `matches`.
    - **`stale_data`:** 2 planes (11-11) con MetaTrader sin informar hace más de 60 s: MetaTrader tiene que estar abierto cuando se
      guarda el análisis.
    - **Corregir niveles después de guardar no recalcula el plan: resuelto el 2026-11-27 (decisión del usuario, opción A: el plan
      es el del guardado, sin recalcular).** El caso que lo motivó (US500, 06-11) se corrigió unas 5 horas después, fuera de los
      15 minutos, y era el único de 30 planes con ese motivo. Recalcular entraría a otro precio que el del guardado (D16, D18) y
      con información posterior; costaba código en el motor y en la CLI, una regla nueva en la spec, y chocaba con T76d.
      Escrito en el pre-registro 1.2. Sin tarea nueva.
    - **Análisis contrarios del mismo activo: resuelto el 2026-11-27 (decisión del usuario).** Cada uno es una operación
      independiente (cuenta de cobertura, número mágico propio por plan y mitad, `Magic.mqh`); cuentan por separado para el tope
      de 3, el 1%, el spread, el criterio de validación y los topes de pérdida. Ya ocurre: 5 cambios de dirección consecutivos en
      los planes con dirección de la Etapa 1 (3 en el oro, 2 en US500). Se descartaron bloquear el contrario (código nuevo y
      contradice D1) y netear (no sirve en cobertura). Escrito en el pre-registro 1.2.
  - **A validar más adelante (anotado 2026-12-01, pedido del usuario, sin tocar código):** un error de tecleo en el
    precio de validación (BTCUSD, puso 6,400 en vez de 64,000) y la reparación posterior dejaron el análisis sin poder
    enviar orden, con el motivo `levels_contradict_direction` (`core/order_plan.py:_levels_ok`, no
    `level_already_touched`, que es un chequeo distinto y anterior en `core/execution_rules.py`, RF-6). Revisado en la
    DB: el análisis quedó con `market_bias=Bullish`, `edge_validation_price=64000` (reparado),
    `structural_invalidation=59000`, pero `mark_price=64153` — ya por encima del objetivo reparado. El chequeo exige
    `stop < entry < target` en una compra; con el precio de entrada ya pasado del objetivo, la relación es imposible
    para un long y el sistema tiene razón en no dejar enviar. La reparación tardó unos 9 minutos (12:37 a 12:46 GT) y
    en ese rato el precio subió de debajo de 64,000 a 64,153: la ventana para que el nivel corregido siguiera siendo
    válido ya se había cerrado antes de terminar de repararlo. Queda para más adelante evaluar, sin implementar nada
    todavía: (a) si el mensaje debería distinguir este caso ("el precio ya pasó el nivel corregido") del de un dato mal
    cargado sin relación con el tiempo, y (b) si el flujo de reparación debería avisar cuanto antes que el precio se
    movió, en vez de dejar que el operador lo descubra al terminar. No es un bug del gate: es, en este caso, el gate
    funcionando con datos que ya no describen el mercado actual.
  - **Otros pendientes:** `NOTION_ORIGIN_PROPERTY` en el `.env` (las operaciones automáticas esperan hasta tenerla); el push de
    `main` a GitHub (lo hace el usuario, unos 140 commits); la versión 1.11 del programa en el gráfico de MetaTrader (quitar
    la copia y volver a arrastrarla; MetaTrader carga la última versión compilada al abrirse); la tercera medición del
    spread del oro, otra mañana (por ejemplo un lunes, de 06:30 a 07:30 GT).
  - **Reglas de trabajo:** integrar con `git -C /home/jorgecg/projects/trading/blast_master merge --ff-only
    claude/spec-003-ordenes-mt5-b048db` (nunca `git fetch . HEAD:main`); el checkout principal tiene 14 cambios sin
    comitear y 36 archivos sueltos de otras sesiones que no se tocan; nunca correr el CLI dentro del worktree; los datos del diario no van al repo.
    **Varios agentes:** cada uno en su propio worktree, nunca dos en el mismo (el 2026-11-27 un `tasks.md` quedó a medias en el
    worktree y la rama quedó por detrás de `main`); antes de editar, `git merge --ff-only main` (o `git rebase main` si ya
    hay commits propios) y comitear en seguida; quien toca `mt5/` o `tasks.md` lo avisa, porque son los archivos donde se pisan.
- **MetaTrader:** el programa (`mt5/BlastMasterExecutor.mq5`) se instala y compila con `python -m tools.ea_deploy`
  (T58). Un programa ya puesto en un gráfico sigue con la versión vieja hasta quitarlo y volver a ponerlo. En la demo
  corre una sola copia, en el gráfico de XAUUSD (las de otros gráficos no arrancan por el candado, T59); las órdenes
  de prueba del probador van solo a `Common/Files/BlastMaster/tester/` (`python -m tools.ea_scenarios`).
- **Agregadas el 2026-11-01, a pedido del usuario:** T74b (la demo en una sesión de prueba) y T76 (las pruebas a
  propósito de la Etapa 2). La spec las pide para cerrarse ("Criterios de finalización") y no tenían tarea. T76 es lo
  último antes de cerrar la spec.
- **`main` ya contiene esta rama.** El 2026-11-01, a pedido del usuario para seguir en sesiones en la nube, `main`
  local se avanzó (sin merge) hasta la punta de la rama; el push lo hace el usuario. El checkout principal sigue en
  `feat/ctrl-j-p0-fib-bias-trades`; **las DBs reales se migraron el 2026-11-04 (T73).** Las decisiones de abajo
  ya están implementadas (T32b, T37b, T45b). Desde R1, abrir el CLI con este código sobre una DB sin migrar no la
  toca: sale con un mensaje que manda a la migración de T73. Igual, no pasar el checkout principal a `main` antes de
  T73b: `trading` no abriría hasta migrar.
- **Decisiones del usuario del 2026-11-01** (aprobó las tres recomendaciones):
  1. **Etapa 0, automática:** se da por terminada cuando `COMMISSION_PER_LOT` está configurada, cada símbolo de
     `MT5_SYMBOL_MAP` tiene su tope en `SPREAD_MAX_PRICE` y su horario en `MARKET_HOURS`, existe
     `docs/preregistro-ordenes-demo.md` (T71) y `docs/p0-reglas-opcion2.md` tiene la adenda de RF-58 (T72; la adenda
     cita `RF-58`). Tarea T32b.
  2. **Etapa 1, con un comando:** `orders review-plan PLAN --matches` o `--differs NOTA` anota en el registro de
     control cada plan revisado a mano; cuentan los seguidos sin diferencias desde el último que difirió. Las órdenes
     conciliadas de la Etapa 2 se cuentan solas, desde las DBs (T49). Tareas T32b y T45b.
  3. **Golden master (RF-61):** `confirm` y `auto` no envían nada hasta que haya en el registro de control un
     `golden_master_passed`, que deja T67 al aprobar la comparación; hasta entonces el motivo es
     `golden_master_pending`. Tarea T37b.
  4. **Cambio de horario del broker (spec 002):** `BROKER_DST_RULE=us` quedó confirmada por los exports de XAUUSD,
     BTCUSD, US500 y USTEC fusionados el 28 y el 29 de octubre, dentro de la ventana. **Hecho:** anotado en
     `specs/002-auto-resolucion-velas/spike.md` y borrado el recordatorio de CLAUDE.md, con su aprobación.
- **Agregados al protocolo del canal** (los tiene que respetar el programa de MetaTrader, T58 a T66): el evento
  `not_placed` con `reason` (distinto de `rejected`, el rechazo del broker); `server_utc_offset_s` en el estado (hora
  del servidor − UTC, en vivo; las sesiones van en hora del servidor); las posiciones propias como
  `position.<n>.<dato>`; y todo evento de cierre nombra su mitad, con su propio resultado (un `stop_out` de las dos
  mitades son dos eventos; la ingesta rechaza uno sin mitad, R5). Detalle en los registros de T15, T19, T22, T31 y R5.
- **Estados agregados a los de RF-40:** `awaiting send (N min left)`, `closed: manual` y `closed: protection failed`
  (T30).
- **Antes de usar el sistema:** `COMMISSION_PER_LOT` es obligatoria fuera de `off` (T70); sin tope de spread, sin hora
  de Windows o sin horario de un activo, no se envía (lado seguro).
- **Para el cambio de CLAUDE.md de T74 (con aprobación):** la sección del backup dice "6 artefactos en total"; desde
  T57, con `.data/execution/` existente, son 7 (`execution.tar.gz`).
- **Pendientes de la spec 002, aparte:** el backfill de US100, la causa de las velas incompletas, las fallas del export
  de XAU del 26-10 y el aviso de pydantic.

## A. Punto de partida

- [x] T1. Esqueleto: los módulos vacíos del plan (`config/execution.py`, `core/order_plan.py`,
      `core/execution_rules.py`, `core/execution_status.py`, `core/execution_results.py`,
      `tools/execution_channel.py`, `tools/execution_store.py`, `tools/execution_engine.py`) y
      `tests/test_execution_skeleton.py`, que los importa. (RF: —)
      Hecho cuando: SUITE en verde con `1393 passed, 3 skipped`.
      **Hecho 2026-10-28:** el test se escribió primero y falló (`ModuleNotFoundError`); después se crearon los
      ocho módulos, solo con su docstring (qué van a contener y qué RF cubren). `core/` sigue sin `__init__.py`, como
      hoy. SUITE: `1393 passed, 3 skipped, 511 warnings in 81.32s`; `.data/` no existe antes ni después.

## B. Configuración y esquema

- [x] T2. `config/execution.py`: las claves de la tabla "Configuración" de la spec, leídas del `.env`, con sus valores
      por defecto, y su plantilla en `.env.template`. `EXECUTION_MODE` acepta solo `off`, `suggest`, `confirm` o
      `auto` (por defecto `off`); `RISK_PCT` mayor que 1 levanta un error. (RF-11, RF-14)
      Hecho cuando: `tests/test_config_execution.py` cubre los valores por defecto, un modo inválido y `RISK_PCT=1.5`,
      y SUITE en verde.
      **Hecho 2026-10-28:** tests primero (fallaron al importar). `load_execution_config(env)` es una función pura y
      `CONFIG` la aplica al entorno real; los tests no recargan el módulo. Los límites de decisiones (D4, D7,
      D10/D30, D17, D18, D38) aceptan valores iguales o más estrictos y rechazan los más flojos; el resto solo exige
      números positivos. `COMMISSION_PER_LOT` y `MT5_COMMON_FILES_DIR` sin valor por defecto. `MAGIC_BASE` fijo en el
      código (protocolo). Las 24 claves están en `.env.template` (test). 36 tests nuevos; SUITE:
      `1429 passed, 3 skipped, 511 warnings in 141.00s`; `.data/` no existe antes ni después.
- [x] T3. `BrokerAccount` (número, servidor, tipo, modo, carpeta del canal = `MT5_COMMON_FILES_DIR/BlastMaster/<número>`).
      Sin `MT5_COMMON_FILES_DIR`, el canal queda desactivado con un error claro, nunca con una ruta inventada.
      (RF-22, RF-62)
      Hecho cuando: tests de la carpeta derivada y del caso sin `MT5_COMMON_FILES_DIR`, y SUITE en verde.
      **Hecho 2026-10-28:** tests primero (fallaron al importar). `BrokerAccount` en `config/execution.py`, con
      `channel_enabled` y `channel_dir` (`posixpath`, sin barra doble); `ChannelNotConfigured` si falta la carpeta o el
      número de cuenta. El número tiene que ser solo dígitos (evita rutas como `../x`) y el tipo solo `demo` (D24,
      D26). `BROKER_ACCOUNT` sale de `CONFIG`. 10 tests nuevos; SUITE: `1439 passed, 3 skipped, 511 warnings in
      122.15s`; `.data/` no existe antes ni después.
- [x] T4. Tabla `order_plan` en `tools/database.py`, sin clave foránea, con los dos triggers de solo inserción.
      (RF-1, RF-49)
      Hecho cuando: un test sobre `:memory:` inserta un plan, comprueba que `UPDATE` y `DELETE` abortan y que borrar
      el análisis no toca el plan; SUITE en verde.
      **Hecho 2026-10-28:** tests primero (fallaron al importar `OrderPlan`). Modelo `OrderPlan` en
      `tools/database.py` con las columnas de plan.md §2.1 (`plan_number` único; precios y tamaños nulos cuando no hay
      orden) y los triggers `order_plan_no_update`/`order_plan_no_delete`, mismo patrón que `backfill_history`.
      `tests/test_database_spec003_schema.py`: 8 tests, incluidos borrar el análisis con `PRAGMA foreign_keys=ON` sin
      tocar el plan y `init_db` sobre un archivo en `tmp_path` sin la tabla (la crea con sus triggers). SUITE:
      `1447 passed, 3 skipped, 511 warnings in 114.93s`; `.data/` no existe antes ni después.
- [x] T5. Tablas `order_event` (`event_uid` único) y `shadow_signal`, con sus triggers. (RF-37, RF-50)
      Hecho cuando: tests de inserción, de `event_uid` repetido rechazado y de `UPDATE`/`DELETE` abortados; SUITE en
      verde.
      **Hecho 2026-10-29:** tests primero (fallaron al importar). Modelos `OrderEvent` (`event_uid` único; `half` y
      `payload` JSON) y `ShadowSignal` (`kind`, `row_type` = `signal`/`result`) en `tools/database.py`, sin clave
      foránea. Los triggers de las tres tablas de la spec salen de un solo bucle (los nombres de T4 no cambian). 12
      tests nuevos en `tests/test_database_spec003_schema.py`, incluido `init_db` sobre un archivo sin las tablas.
      SUITE: `1459 passed, 3 skipped, 511 warnings in 168.77s`; `.data/` no existe antes ni después.
- [x] T6. Columnas `tactical_audit.origin` (por defecto `manual`) y `tactical_audit.order_plan_number`, en el modelo y
      en el shim de `init_db`. (RF-46)
      Hecho cuando: un test crea en `tmp_path` una DB con el esquema actual sin esas columnas, corre `init_db` y lee
      `origin = 'manual'` en las filas que ya estaban; SUITE en verde.
      **Hecho 2026-10-29:** tests primero (4 fallaron). `origin` (`NOT NULL DEFAULT 'manual'`, también en el modelo) y
      `order_plan_number` (`INTEGER`, nulo) en `TacticalAudit` y en el shim de `init_db`. 4 tests nuevos: DB en
      `tmp_path` con el esquema de hoy y una fila manual → `manual` después de `init_db`; `init_db` dos veces; fila
      nueva manual; fila `demo_auto` con número de plan. SUITE: `1463 passed, 3 skipped, 511 warnings in 116.27s`;
      `.data/` no existe antes ni después. **Ensayo sobre copias de las 4 DBs reales** (copiadas con `mode=ro` a la
      carpeta temporal): las 143 filas tácticas (21 + 86 + 30 + 6) quedan `manual`, sin número de plan; las tres
      tablas nuevas con sus 6 triggers; `PRAGMA integrity_check` = `ok`; los originales sin cambios de tamaño ni
      fecha. La migración real sigue siendo T73.
- [x] T7. Numeración de planes (índice de la cuenta × 1 000 000 + `id`) y número mágico (`MAGIC_BASE` + plan × 10 +
      mitad), con su decodificación y el rango propio (`MAGIC_BASE` a `MAGIC_BASE + 10^10`). (RF-35)
      Hecho cuando: tests con el ejemplo del plan (`1000042` → `300310000421` y `300310000422`) y con los bordes del
      rango; SUITE en verde.
      **Hecho 2026-10-29:** tests primero (fallaron al importar). En `config/execution.py`, junto a `MAGIC_BASE`:
      `plan_number_for`, `account_key_of`, `magic_for`, `is_own_magic` y `decode_magic`; cuentas 000 a 999, ids 1 a
      999 999, mitades A/B; error ante números ajenos o mal formados. `tests/test_execution_numbering.py`: 23 tests
      (ejemplo del plan, bordes del rango, el plan más grande, ida y vuelta). SUITE: `1486 passed, 3 skipped, 511
      warnings in 119.99s`; `.data/` no existe antes ni después.

## C. Cálculo del plan

- [x] T8. `core/order_plan`: dirección y niveles, con los motivos `choppy`, `no_levels` y
      `levels_contradict_direction`. (RF-4, RF-5)
      Hecho cuando: `tests/test_order_plan.py` cubre los tres motivos, la entrada igual al stop y una compra y una
      venta válidas; SUITE en verde.
      **Hecho 2026-10-29:** tests primero (fallaron al importar). `direction_for` (Bullish → `buy`, Bearish →
      `sell`, `Choppy / Neutral` → sin dirección; cualquier otro valor es un error, no Choppy) y
      `check_direction_and_levels` (niveles estrictamente a cada lado de la entrada). Choppy y `no_levels` se deciden
      sin precio; con niveles hace falta la entrada. Precios en `Decimal`. 22 tests con niveles de análisis reales de
      US500. SUITE: `1508 passed, 3 skipped, 511 warnings in 100.68s`; `.data/` no existe antes ni después.
- [x] T9. Entrada al precio de compra o venta según la dirección, unidad de riesgo, primer objetivo y objetivo de la
      mitad B, con la regla de las dos mitades al precio de validación. (RF-8, RF-9)
      Hecho cuando: tests con los dos ejemplos de §3.1 del plan y con un primer objetivo más allá del precio de
      validación; SUITE en verde.
      **Hecho 2026-10-29:** tests primero (fallaron al importar). `entry_price_for` (ask en una compra, bid en una
      venta) y `compute_targets` → `Targets(entry, stop, unit, tp_a, tp_b, partial)`; si el primer objetivo llega o
      pasa el precio de validación, las dos mitades van ahí (`partial=False`). Rechaza niveles que T8 rechaza. 11
      tests nuevos: los dos ejemplos de oro de plan.md §3.1, una venta de US500, primer objetivo más allá en compra y
      en venta, primer objetivo justo en la validación. SUITE: `1519 passed, 3 skipped, 511 warnings in 112.32s`;
      `.data/` no existe antes ni después.
- [x] T10. Tamaño con `Decimal`: riesgo por lote con la comisión de ida y vuelta, redondeo hacia abajo a 2 × el paso,
      `lot_below_minimum`. (RF-10, RF-11)
      Hecho cuando: tests con los dos ejemplos de §3.1 (0.0199 → `lot_below_minimum`; 0.0495 → 0.04) y con
      `0.06 / 0.02` sin error de coma flotante; SUITE en verde.
      **Hecho 2026-10-29:** tests primero (fallaron al importar). `compute_size` → `Sizing(volume_total,
      volume_half, risk_per_lot, risk_money, reason)` y `round_down_to_multiple`. El riesgo por lote usa
      `tools.pnl_calculator.leg_usd` (la única copia de la fórmula) más la comisión de ida y vuelta; primer import
      de `core/` hacia `tools/`, a un módulo sin consola, disco ni red. Rechaza riesgo fuera de (0, 1%], balance 0 y
      comisión sin configurar o negativa. 12 tests nuevos: los dos ejemplos de oro, 0.06 exacto, nunca redondea
      hacia arriba, venta de US500 (2.4 lotes), balance chico en índice, riesgo más estricto. SUITE: `1531 passed,
      3 skipped, 511 warnings in 91.97s`; `.data/` no existe antes ni después.
- [x] T11. Entrada de la orden límite en paralelo (mitad de camino entre el precio al guardar y la entrada
      estructural). (RF-50)
      Hecho cuando: test con el ejemplo de la spec (precio 7739.70, validación 7770, invalidación 7680 →
      7723.91); SUITE en verde.
      **Hecho 2026-10-29:** `core/order_plan.py:shadow_limit_entry(price_at_save, validation_price,
      invalidation_price, *, tick_size)` reusa `core.math_engine.calculate_structural_entry` (la única copia de la
      fórmula, con `STRUCTURAL_TARGET_RR`) y devuelve la mitad de camino redondeada al tick más cercano
      (`round_to_tick`, la mitad exacta sube), para que sea un precio que el broker aceptaría; el tick llega por el
      canal (plan §2.4, `US500.tick_size=0.01`). Ejemplo: estructural 7708.125, mitad 7723.9125 → 7723.91. 11 tests
      nuevos: el ejemplo, una venta (7692.56), otro `STRUCTURAL_TARGET_RR`, floats y textos, cinco redondeos (tick
      0.25 y 1 incluidos) y tick 0 o negativo. SUITE: `1542 passed, 3 skipped, 511 warnings in 89.98s`; `.data/` no
      existe antes ni después.
- [x] T12. Script de solo lectura `specs/003-ordenes-mt5/exploracion/verify_calculator.py`: compara `core/order_plan`
      con "siempre a mercado al guardar" de `al_guardar.py`, con el mismo precio de entrada, en los análisis de la
      exploración. (RF-13)
      Hecho cuando: el script, corrido sobre una copia de los datos en la carpeta temporal, informa 0 diferencias en
      los 68 análisis no excluidos y lista los excluidos con su motivo.
      **Hecho 2026-10-29:** compara dirección (el `market_bias` guardado contra el edge que recalcula la simulación),
      entrada, stop, unidad, objetivos de las dos mitades, cierre parcial y la entrada límite en paralelo (contra la
      propuesta A al guardar, sin redondear al tick), con tolerancia de 1e-6; el tamaño no, porque la simulación mide
      en unidades. `build_dataset_opcion_b.py` ganó `DATA_DIR` (por defecto, la ruta de siempre). Corrido sobre una
      copia de las 4 DBs (copia de SQLite desde una conexión de solo lectura) y del banco de velas, en la carpeta
      temporal: `run_all.py` vuelve a dar `Reglas n=62 Σ +33.6 E+0.54 PF3.10 DD4.3`, y el script da **113 análisis:
      68 comparados con 0 diferencias**, 45 excluidos y listados (38 `choppy`, 7 `backdated`, 6 de ellos operados por
      la simulación), 0 que la simulación no opere; fuera de la simulación, 13 `no_levels` (XAU 6, BTC 2, US500 5).
      En ningún análisis el `market_bias` guardado difiere del edge recalculado; `levels_contradict_direction` no
      ocurre. 35 de los 68 tienen cierre parcial y en 33 las dos mitades van al precio de validación. Control de que
      la comparación detecta errores: con el stop del plan corrido 0.01 da 68 diferencias, y sin cierre parcial 35;
      las dos salen con 1. Las DBs reales quedaron iguales (md5) y no apareció ningún `.data/`. SUITE: `1542 passed,
      3 skipped, 511 warnings in 97.15s`.

## D. Canal y programa automático simulado

- [x] T13. `tools/execution_channel`: interfaz `Channel` e implementación por archivos; formato `key=value` con
      `version=1` y `checksum` SHA-256; escritura en archivo temporal y renombre; `unsupported_version`; negativa a
      escribir bajo `/mnt/c` dentro de los tests. (RF-62, NFR-4)
      Hecho cuando: tests en `tmp_path` de ida y vuelta, de suma de verificación alterada, de versión desconocida y de
      la negativa; SUITE en verde.
      **Hecho 2026-10-29:** `Channel` (abstracta) habla de mensajes con dirección (`status`, `instructions/1000042`);
      `FileChannel` los guarda como `<dirección>.txt` bajo su carpeta, y `FileChannel.for_account(BrokerAccount)` usa
      la carpeta de la cuenta. `encode`/`decode`: ASCII, `version=1` primero, `checksum` último, sobre las líneas en
      forma canónica (sin `\r`, cada una con `\n`), así que acepta `\r\n` de MetaTrader; acepta la suma en mayúsculas.
      Al leer, primero la versión (`unsupported_version`) y después la suma (`bad_checksum`); lo demás es `malformed`
      (clave repetida o reservada, línea vacía, sin suma, no ASCII). Valores: texto, entero o `Decimal` sin notación
      exponencial; float y bool se rechazan. Escritura: temporal oculto `.<nombre>.<pid>.<azar>.tmp` en la misma
      carpeta, `fsync` y `os.replace`; si falla, queda el archivo anterior y se borra el temporal. La negativa bajo
      `/mnt/c` usa `PYTEST_CURRENT_TEST`, sigue enlaces simbólicos comparando cada tramo como texto antes de mirarlo
      en el disco (nunca toca `/mnt/c`) y no hace nada fuera de los tests. 56 tests nuevos, entre ellos: todo corte
      posible del archivo se rechaza, y con el chequeo del módulo apagado los 3 tests de la negativa fallan (la guarda
      de `conftest.py` frena con otro error), así que prueban la negativa propia. SUITE: `1598 passed, 3 skipped, 511
      warnings in 86.89s`; `.data/` no existe antes ni después.
- [x] T14. Escritura de órdenes en `instructions/<plan>.txt`, con `expires_utc` = el menor entre guardado + 15 min y
      escritura + 60 s. (RF-28)
      Hecho cuando: test que compara el archivo con el ejemplo de §2.4 del plan y los dos casos de vencimiento; SUITE
      en verde.
      **Hecho 2026-10-29:** `Instruction` (dataclass congelada: número de plan positivo, `buy`/`sell`, login de dígitos,
      volumen > 0, horas con zona) y `Channel.write_instruction(instruction, *, written_utc, cfg)`, que escribe
      `instructions/<plan_number>` con las claves en el orden de plan.md §2.4 y devuelve el vencimiento.
      `instruction_expiry` = el menor entre guardado + `CONFIRM_WINDOW_MIN` y escritura + `INSTRUCTION_MAX_AGE_S`; una
      orden que ya nace vencida no se escribe. `utc_text`: horas en UTC con `Z`, truncadas al segundo; una hora sin zona
      es error (las DBs guardan Guatemala sin zona; la conversión es del motor, T35). 12 tests nuevos: el archivo es
      byte a byte el ejemplo de §2.4 (con un login de prueba), los dos casos de vencimiento (12:46:24 y 13:00:21),
      límites configurados, la orden nacida vencida, zonas y valores inválidos. SUITE: `1610 passed, 3 skipped, 511
      warnings in 79.58s`; `.data/` no existe antes ni después.
- [x] T15. Lectura de `status.txt` (cuenta, contrato, precios, spread, sesiones), escritura de `symbols.txt` y el
      programa suelto `python -m tools.execution_channel status`. (RF-7, RF-38)
      Hecho cuando: test que lee el ejemplo de §2.4 y escribe `symbols.txt` con la lista de activos que recibe (qué
      activo está verificado lo decide T25); SUITE en verde.
      **Hecho 2026-10-29:** `parse_status` → `AccountStatus` (cuenta, servidor, modo, margen, moneda, balance, permisos
      de operar, `written_utc`, `age_seconds`) con un `SymbolStatus` por activo (precios, `spread` = compra − venta,
      contrato, tick, volúmenes, `stops_level`, `trade_open`, hora del último tick del servidor y sesiones sin
      interpretar, que son de T22); claves `<símbolo>.<dato>` separadas por el último punto; lo que falta queda en
      `None` (lo juzga T24), lo ilegible es `malformed`, lo desconocido va a `extra`. `Channel.read_status` y
      `Channel.write_symbols` (`symbols.txt`: `symbols=BTCUSD,US500,...`, ordenada y sin repetidos, vacía permitida).
      `python -m tools.execution_channel status` (`main(argv, account=, now_utc=)`): estado con su edad; 1 sin canal,
      sin estado o con estado roto; 2 con otros argumentos. 25 tests nuevos, entre ellos el ejemplo de estado de plan.md
      §2.4. SUITE: `1635 passed, 3 skipped, 511 warnings in 77.83s`; `.data/` no existe antes ni después.
- [x] T16. Lectura de `events/*.log`: ignora la última línea sin salto, no repite eventos por `uid`. (RF-37)
      Hecho cuando: tests con una línea cortada a la mitad y con un evento repetido; SUITE en verde.
      **Hecho 2026-10-29:** `Channel.read_events()` → `EventsRead(events, problems, pending)`: lee
      `events/<yyyymmdd>.log` en orden de nombre (ignora otros archivos, como temporales); cada línea `clave=valor`
      separada por `|` se lee con `parse_event_line` → `Event(uid, at_utc, kind, plan_number, half, fields)`, con `at`,
      `uid` y `kind` obligatorios; la última línea sin salto se ignora y cuenta en `pending`; un `uid` repetido se lee
      una vez, y si trae otros datos va a `problems` como `uid_conflict`; una línea completa ilegible (sin hora UTC,
      plan no numérico, mitad que no es A ni B, clave repetida, no ASCII) va a `problems` como `bad_line`, nunca se
      descarta en silencio. Acepta `\r\n` y líneas vacías. 16 tests nuevos (línea cortada que después se completa,
      evento repetido entre dos días, conflicto de `uid`). SUITE: `1651 passed, 3 skipped, 511 warnings in 77.38s`;
      `.data/` no existe antes ni después.
- [x] T17. Pedidos y respuestas: velas de 1 minuto entre dos horas y transacciones desde una hora, con tiempo
      máximo. (RF-6, RF-38)
      Hecho cuando: tests de ida y vuelta y de respuesta que no llega; SUITE en verde.
      **Hecho 2026-10-29:** `Channel.request(kind, params, *, timeout_s, clock, sleep, poll_s)` escribe `requests/<id>`
      (id con fecha UTC y azar), espera `responses/<id>` hasta el tiempo máximo, y al leerla borra los dos; si se vence,
      borra el pedido y es `ResponseTimeout`; `status=error` es `RequestFailed`; una respuesta a otro pedido es
      `malformed`. `request_candles(symbol, from_utc, to_utc)` → `MinuteCandle` (hora UTC con zona, `Decimal`; tipo
      propio, no la `Candle` del banco, que es hora de Guatemala sin zona):
      `candle.<n>=hora,apertura,máximo,mínimo,cierre`, en orden, sin horas repetidas y con apertura y cierre dentro del
      rango. `request_deals(since_utc)` → `Deal` (`deal.<n>.<dato>`: ticket, hora, tipo y opcionales entrada, símbolo,
      volumen, precio, resultado, comisión, swap, fee, número mágico, posición, motivo, comentario). `delete_message`
      también se niega bajo `/mnt/c` en los tests. 16 tests nuevos con reloj falso y un programa falso en la función de
      espera. SUITE: `1667 passed, 3 skipped, 511 warnings in 77.56s`; `.data/` no existe antes ni después.
- [x] T18. Archivo bandera del apagado de emergencia y registro de control `.data/execution/control_log.jsonl` (solo
      agregar, con candado). (RF-53, RF-54)
      Hecho cuando: tests de encender, apagar y registrar en `tmp_path`; SUITE en verde.
      **Hecho 2026-10-29:** Archivo bandera en el canal: `Channel.set_kill_switch(on, *, at_utc, by)` escribe
      `kill_switch.flag` de una vez (`state=on`, hora y quién, con el formato del canal) o lo borra; repetir el estado
      no cambia nada (queda la primera hora); `kill_switch_on()`; también se niega bajo `/mnt/c` en los tests. Registro
      de control en `tools/execution_store.py`: `append_control(kind, *, at, data_dir, **campos)` agrega una línea JSON
      a `<ACCOUNTS_DATA_DIR>/execution/control_log.jsonl` con `fcntl.flock` y `fsync`, para `kill_switch`,
      `weekly_pause_lifted` y `stage2_test`; horas de Guatemala sin zona (con zona es error); una línea cortada por una
      escritura anterior queda sola y `read_control_log` la saltea, igual que las ilegibles. 13 tests nuevos: el ejemplo
      de plan.md §2.3 línea por línea, encender y apagar, solo agrega, y 4 procesos escribiendo a la vez dejan 100
      líneas enteras. SUITE: `1680 passed, 3 skipped, 511 warnings in 81.04s`; `.data/` no existe antes ni después.
- [x] T19. Programa automático falso para los tests (`tests/fakes/fake_ea.py`): lee órdenes y escribe estado,
      eventos y respuestas según un guion. (NFR-2)
      Hecho cuando: un test de ida y vuelta orden → `placed` → `filled` pasa; SUITE en verde.
      **Hecho 2026-10-29:** `tests/fakes/fake_ea.py`: `FakeEA(root, *, clock, login, scripts)` hace del lado de
      MetaTrader con el canal real: `write_status` (el estado de plan.md §2.4, con cambios y claves borradas), `emit`
      (eventos con `uid` `ea-<hora>-<n>`, también a medias), `process_instructions` (mueve la orden a `processing/`
      antes de colocar; `not_placed` con `reason` si es ilegible —el código del canal—, ya procesada, vencida, con la
      bandera o de otra cuenta, `not_demo_account`; colocada: `placed` y `filled` por mitad al precio de compra o venta
      del estado, o al del guion; `rejected` por mitad si el guion lo pide; `ignore` simula el programa caído),
      `answer_requests` (velas y transacciones, o error) y `as_sleep` para `Channel.request`. Decisión de protocolo: el
      programa informa que no colocó con `not_placed` + `reason`, distinto de `rejected` (rechazo del broker, que tiene
      su propia regla de reintento, plan §3.5); el programa real (T62 a T66) usa los mismos nombres. 11 tests en
      `tests/test_fake_ea.py`, entre ellos la ida y vuelta orden → `placed` → `filled`. SUITE: `1691 passed, 3 skipped,
      511 warnings in 77.75s`; `.data/` no existe antes ni después.

## E. Reglas al enviar

- [x] T20. "El precio ya tocó un nivel" con velas de 1 minuto y la cobertura del intervalo (`level_already_touched`,
      `touch_unknown`). (RF-6)
      Hecho cuando: tests de §3.2 del plan: toque en una compra y en una venta, vela que contiene el ancla, hueco
      durante mercado abierto y falta de cobertura; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py:level_touch_reason(direction, validation, invalidation, anchor_utc,
      now_utc, bars, is_open=None)`. Ventana: desde la vela que contiene el ancla hasta el minuto de ahora. Compra:
      máximo ≥ validación o mínimo ≤ invalidación; venta, al revés. Un toque visto es `level_already_touched` aunque
      falten velas. Sin toque, `touch_unknown` si hay más de 1 minuto seguido sin vela con el mercado abierto; el hueco
      de 1 minuto se tolera (MetaTrader no crea la vela de un minuto sin ticks). La misma regla vale en los bordes, así
      que con el mercado abierto equivale a la del plan (primera vela a ≤ 1 min del ancla, última a ≤ 2 min de ahora,
      sin contar el minuto que se forma) y no bloquea un ancla en la pausa diaria. `is_open` llega de T22; sin ella todo
      minuto cuenta como abierto (lado seguro). Las velas se reciben por forma (`time`, `high`, `low`), sin importar
      `tools/` desde `core/`. 22 tests: toque en compra y en venta, la vela que contiene el ancla, velas fuera de la
      ventana, hueco de 1 y de 2 minutos, hueco con el mercado cerrado, toque con huecos, cobertura en los dos bordes,
      sin velas, ancla en la pausa, dirección inválida. SUITE: `1712 passed, 3 skipped, 511 warnings in 78.97s`;
      `.data/` no existe antes ni después.
- [x] T21. Edad de los datos y desfase de relojes, con la lectura de la hora de Windows por `powershell.exe`
      reemplazable en los tests. (RF-19)
      Hecho cuando: tests de §3.3 del plan (61 s, −6 s, desfase de 6 s, todo en orden); SUITE en verde.
      **Hecho 2026-10-29:** Regla pura `core/execution_rules.py:data_age_check(written_utc, now_utc, windows_utc, *,
      max_age_s, max_skew_s)` → `DataAge(reason, age_s, skew_s)`: `stale_data` si la edad pasa `DATA_MAX_AGE_S`, si es
      negativa en más de `CLOCK_SKEW_MAX_S`, si el desfase WSL − Windows pasa `CLOCK_SKEW_MAX_S` en valor absoluto, o si
      falta alguna hora (lado seguro); devuelve edad y desfase para el aviso. Lectura en
      `tools/execution_engine.py:read_windows_utc(run=, clock=, timeout_s=5)`: `powershell.exe -NoProfile -Command
      [DateTime]::UtcNow.ToString(o)`, hora de WSL en el punto medio de la llamada (el arranque de PowerShell no cuenta
      como desfase), `parse_dotnet_utc` con hasta 7 decimales; si la llamada falla o devuelve otra cosa,
      `windows_utc=None`. 21 tests (los cuatro casos de plan §3.3: 61 s, −6 s, desfase de 6 s, todo en orden, con sus
      bordes), ninguno llama a PowerShell. SUITE: `1733 passed, 3 skipped, 511 warnings in 78.72s`; `.data/` no existe
      antes ni después.
- [x] T22. Horario de mercado desde `MARKET_HOURS` o desde las sesiones del estado (`market_closed`). (RF-20, RF-57)
      Hecho cuando: tests con un sábado, la pausa diaria y un día hábil; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py`: `parse_sessions` (`MON 01:05-23:15;...`, separadas por `;` o `,`,
      varias por día, `24:00` como fin), `session_clock(sesiones, desfase)` → `is_open(momento_utc)` (la función de T20)
      y `market_closed_reason(now_utc, *, status_sessions, configured_sessions, server_utc_offset_s, trade_open)`.
      Decisión técnica: las sesiones están en hora del servidor del broker, como las informa MetaTrader, y no se mueven
      con el cambio de horario; la hora actual se pasa a hora del servidor con el desfase en vivo que manda el programa
      automático, nueva clave del estado `server_utc_offset_s` (hora del servidor − UTC, en segundos;
      `AccountStatus.server_utc_offset_s`, también en el programa falso), así no se adivina `BROKER_DST_RULE`. Manda la
      sesión del estado y, si falta, `MARKET_HOURS`; `market_closed` también con `trade_open=0` o sin horario o sin
      desfase (lado seguro). 26 tests: sábado, domingo antes de abrir, la pausa diaria de US500 (23:15 a 01:05 del
      servidor) en sus bordes, cierre del viernes, invierno contra verano, reserva en la configuración, sesiones
      inválidas, y la pausa que no cuenta como hueco en la regla del toque. SUITE: `1759 passed, 3 skipped, 511 warnings
      in 80.87s`; `.data/` no existe antes ni después.
- [x] T23. Spread: el menor entre el 10% de la unidad y el tope fijo del activo (`spread_too_wide`). (RF-21)
      Hecho cuando: test con el ejemplo de la revisión 1 (stop de 3.00 y spread 0.55 → no se envía) y con un spread
      normal; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py:spread_check(spread, unit, *, max_pct_of_risk, max_price)` →
      `SpreadCheck(reason, limit)`: se envía solo si el spread ≤ el menor entre `SPREAD_MAX_PCT_OF_RISK` % de la unidad
      y `SPREAD_MAX_PRICE` del activo; si no, `spread_too_wide`. Sin tope fijo para el activo (se mide en la Etapa 0,
      D39) o sin spread, `spread_too_wide` (lado seguro), así que ningún activo envía antes de cargar su tope del
      pre-registro (T71). 7 tests: el ejemplo de la revisión 1 (stop de 3.00, spread 0.55 contra 0.30 → no se envía), el
      borde exacto, US500 normal (manda el tope fijo), un spread de noticia, otro porcentaje y los faltantes. SUITE:
      `1765 passed, 3 skipped, 511 warnings in 78.69s`; `.data/` no existe antes ni después.
- [x] T24. Cuenta demo (modo, número y servidor; dato faltante) y datos del contrato (`not_demo_account`,
      `contract_mismatch`). (RF-12, RF-22)
      Hecho cuando: tests con cada dato distinto, uno faltante y la moneda distinta de USD; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py`: `demo_account_check(*, trade_mode, login, server, expected_login,
      expected_server)` → `Check(reason, differences)`, `not_demo_account` si el modo no es `demo` o el número o el
      servidor no son los de `DEMO_ACCOUNT_LOGIN`/`DEMO_SERVER`, o falta alguno (también si `DEMO_ACCOUNT_LOGIN` no está
      configurado). `contract_check(*, reported, spec, account_currency)`: `contract_mismatch` si el tamaño de contrato,
      el lote mínimo o el paso difieren de `config/contract_specs.py`, si el valor del tick no es tick × tamaño de
      contrato (la tabla no guarda la moneda del activo; así se ve uno que no cotiza en USD), si la moneda de la cuenta
      no es USD, o si falta un dato. Cada regla devuelve qué difiere, para el aviso. 18 tests: cada dato distinto,
      faltantes, moneda EUR y vacía, oro y US500 que coinciden, y un símbolo no verificado. SUITE: `1783 passed, 3
      skipped, 511 warnings in 78.64s`; `.data/` no existe antes ni después.
- [x] T25. Activo verificado: contrato `VERIFICADO` y reloj verificado en el banco (`symbol_not_verified`,
      `clock_not_verified`), y la lista de activos verificados que se escribe en `symbols.txt` con T15. (RF-7)
      Hecho cuando: tests con `status.json` de prueba en `tmp_path`, incluido uno que arma la lista; SUITE en verde.
      **Hecho 2026-10-29:** `tools/execution_engine.py:symbol_check(asset, *, bank_root, symbol_map)` →
      `SymbolCheck(asset, mt5_symbol, reason, detail)`: `symbol_not_verified` si el activo no tiene símbolo en
      `MT5_SYMBOL_MAP` o su contrato no está `VERIFICADO` (reusa `tools.pnl_calculator.resolve_spec`);
      `clock_not_verified` si el `status.json` de su carpeta del banco no dice `verified` (reusa
      `tools.auto_resolution.bank_clock_reason`; sin archivo es `clock_unverified`). `verified_mt5_symbols(assets, *,
      bank_root, symbol_map)` arma la lista ordenada para `symbols.txt`. Va en `tools/` porque lee el banco; los dos
      motivos quedan en `core/execution_rules.py` con los demás. 9 tests con `status.json` de prueba: oro y US500
      verificados, BTC con reloj desalineado, USTEC sin `status.json`, activo sin símbolo, contrato no verificado,
      activo fuera de la tabla, la lista escrita en `symbols.txt` y la lista que cambia con el banco. SUITE: `1792
      passed, 3 skipped, 511 warnings in 78.90s`; `.data/` no existe antes ni después.
- [x] T26. Exposición: análisis distintos con posición abierta u orden enviada sin resolver (`max_exposure`). Es una
      función pura sobre los estados que recibe; la lectura de las DBs de `REAL_ACCOUNTS` llega en T34. (RF-23)
      Hecho cuando: tests con 2 y 3 análisis expuestos, de dos cuentas, en datos de prueba; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py:exposure_check(exposed, *, max_exposed)` → `Check(reason,
      differences)`: recibe los análisis expuestos de las cuentas de `REAL_ACCOUNTS` como pares (cuenta, análisis);
      varios planes del mismo análisis cuentan una vez; con `MAX_EXPOSED_ANALYSES` o más, `max_exposure`, con la lista
      de los expuestos para el aviso. Qué estado cuenta como expuesto lo fija la máquina de estados (T30); la lectura de
      las DBs es de T34. 5 tests: 2 análisis de dos cuentas envían, 3 bloquean, planes repetidos de un análisis, ninguno
      expuesto, tope más estricto. SUITE: `1797 passed, 3 skipped, 511 warnings in 78.39s`; `.data/` no existe antes ni
      después.
- [x] T27. Topes en % del balance: balance de referencia reconstruido con las transacciones, día y semana de Guatemala,
      operación contada el día en que cierra su última mitad, levantamiento semanal hasta el lunes. (RF-24, RF-25,
      RF-26)
      Hecho cuando: tests de §3.4 del plan, incluidos una operación cuyas mitades cierran en días distintos, un
      levantamiento vigente y uno vencido; SUITE en verde.
      **Hecho 2026-10-29:** `core/execution_rules.py`: `day_start_utc`, `week_start_utc` (Guatemala, UTC−6 sin horario
      de verano: el día empieza 06:00 UTC, la semana el lunes), `next_monday_gt` (vencimiento de un levantamiento, D29),
      `reference_balance(balance, deals, since_utc)` (balance actual − resultado, comisión, swap, fee y movimientos de
      balance de todas las transacciones desde esa hora) y `loss_caps_check(now_utc, *, balance, deals, closed_trades,
      daily_cap_pct, weekly_cap_pct, weekly_lift_until_utc)` → `CapsCheck(reason, day_pct, week_pct, day_balance,
      week_balance, weekly_lifted)`. `ClosedTrade(plan_number, close_times_utc, net)`: la operación cuenta en el período
      de la hora más tardía de cierre de sus mitades. −3% o menos en el día → `daily_loss_cap` (manda sobre el semanal;
      el levantamiento nunca lo levanta); −6% o menos en la semana sin levantamiento vigente → `weekly_loss_cap`.
      Balance de referencia ≤ 0 → tope (lado seguro). 12 tests de plan §3.4: períodos, el ejemplo del levantamiento de
      §2.3, balance reconstruido (depósito y operación manual), −3% justo y −2.99%, mitades que cierran lunes y martes
      (cuenta el martes, no el lunes ni el miércoles), −6.1% semanal, levantamiento vigente y vencido, diario con
      levantamiento, topes más estrictos y balance 0. SUITE: `1809 passed, 3 skipped, 511 warnings in 78.00s`; `.data/`
      no existe antes ni después.
- [x] T28. Duplicados, con la excepción del rechazo de las dos mitades. (RF-27, RF-33)
      Hecho cuando: tests de §3.5 del plan, incluido el escenario de la revisión 2 (una mitad llenada sin evento
      anotado); SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_rules.py:duplicate_check(own_plans, *, anchor_utc, events, deals,
      position_magics=())` → `Check`: con todos los planes del análisis, bloquea con `already_processed` (el código de
      la tabla de la spec) si hay una posición abierta o una transacción desde el ancla con su número mágico
      (`config.execution.decode_magic`), un evento `placed` o `filled`, o un `sent` sin el rechazo del broker de las dos
      mitades. Excepción: el rechazo doble sin transacción ni posición deja reintentar, una sola vez (el `sent` del
      reintento bloquea el siguiente). Devuelve qué encontró. 15 tests de plan §3.5, entre ellos el escenario de la
      revisión 2: mitad A llenada sin evento anotado y B rechazada, que bloquea por la transacción, aun con los dos
      rechazos anotados. SUITE: `1823 passed, 3 skipped, 511 warnings in 172.23s`; `.data/` no existe antes ni después.
- [x] T29. Elegibilidad: sesión de prueba fuera de `REAL_ACCOUNTS` (`test_session`) y análisis retroactivo
      (`backdated`). (RF-2, RF-3)
      Hecho cuando: tests con una sesión de prueba, un retroactivo y un análisis normal; SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_rules.py:eligibility_reason(*, account_key, db_filename, is_backdated,
      real_accounts)`: la cuenta es real solo si su clave está en `REAL_ACCOUNTS` y su archivo de DB es el de esa clave
      (una sesión de prueba que comparta clave con una real tampoco envía); si no, `test_session`. Un retroactivo o un
      clon con hora tipeada (los dos quedan con `is_backdated`, `cli/main.py:3603`) es `backdated`; sin el dato, también
      (lado seguro). La sesión de prueba manda sobre el retroactivo. 9 tests: análisis normal, sesión de prueba con
      clave libre y con clave real y otro archivo, faltantes, retroactivo y la configuración real. SUITE: `1832 passed,
      3 skipped, 511 warnings in 143.92s`; `.data/` no existe antes ni después.

## F. Estado y resultados

- [x] T30. `core/execution_status`: máquina de estados de §3.6 del plan, con `instruction_expired`,
      `confirmation_expired` y `program offline`. (RF-40, RF-42)
      Hecho cuando: un test por cada estado de la tabla de RF-40; SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_status.py:analysis_state(plans, events, *, now_utc, cfg,
      has_position_or_deal, missing_protection, reconciled)` → `OperationState(trade_id, plan_number, label, exposed,
      closed, needs_reason, closed_at_utc)`, plegando todos los planes de un análisis (al guardar, al confirmar,
      reintentos) y sus eventos en orden. Con un plan enviado como último manda su operación: `order sent` (vence a `not
      sent: instruction_expired` a los 60 + 10 s sin respuesta, posición ni transacción), `order set`, `order filled`,
      `1R reached & new SL set` / `but SL not moved`, `incomplete`, `missing SL/TP`, `manual intervention: reason
      needed` (hasta un `manual_reason`), cierres `target`/`stop`/`breakeven`, `breakeven missed`, `stop out`,
      `unreconciled` después de `UNRECONCILED_AFTER_H`; `not_placed` del programa y el rechazo doble del broker son `not
      sent: <motivo>`. Sin envío manda el último plan: `not sent: <motivo>`, o, si no hay motivo o es reintentable
      (`stale_data`, `spread_too_wide`, `broker_rejected`) y queda ventana, `awaiting confirmation (N min left)` en
      `confirm`. Agregados fuera de la tabla de RF-40, documentados: `awaiting send (N min left)` (lo mismo en `auto`),
      `closed: manual`, `closed: protection failed`. `exposed` alimenta la exposición de T26. Líneas aparte:
      `program_offline` (más de `DATA_MAX_AGE_S`) y `brake_lines` (apagado, tope diario, pausa semanal). Nombres de los
      eventos fijados en el módulo (`sent`, `placed`, `filled`, `rejected`, `not_placed`, `first_target`, `sl_to_entry`,
      `breakeven_missed`, `protection_failed`, `stop`, `final_target`, `stop_out`, `manual_intervention`,
      `manual_reason`, `confirmation_expired`, `declined_by_operator`). 42 tests, uno o más por estado de la tabla.
      SUITE: `1874 passed, 3 skipped, 511 warnings in 87.93s`; `.data/` no existe antes ni después.
- [x] T31. Alertas de reglas incumplidas: sin stop u objetivo, mitad B fuera de la entrada después del primer
      objetivo, más de una operación por análisis, riesgo por encima del tope. (RF-41)
      Hecho cuando: un test por alerta; SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_status.py:rule_alerts(positions, plans, *, offline)` → `Alert(kind,
      plan_number, trade_id, detail, action)` sobre las posiciones abiertas propias (por número mágico) y `PlanFacts` de
      cada plan: `missing_sl_tp` (sin stop u objetivo), `b_stop_not_at_entry` (la A cerró en su primer objetivo y el
      stop de la B no está en su entrada), `more_than_one_operation` (posiciones de más de un plan de un análisis) y
      `risk_above_cap` (distancia real al stop × volumen × contrato + comisión por encima de `RISK_PCT` del balance
      usado; se mantiene abierta, D21). Cada alerta dice qué hace el programa; con el programa caído, que queda
      pendiente. Agregado de protocolo: el estado trae las posiciones abiertas propias como `position.<n>.<dato>`
      (`ticket`, `magic`, `symbol`, `side`, `volume`, `price_open`, `sl`, `tp`; `0` es sin poner), leídas en
      `AccountStatus.positions`. 15 tests (uno o más por alerta, comisión, programa caído, posiciones ajenas o de un
      plan desconocido, lectura de posiciones). SUITE: `1888 passed, 3 skipped, 511 warnings in 104.49s`; `.data/` no
      existe antes ni después.
- [x] T32. Criterios de las etapas y bloqueo del modo `auto`. Función pura sobre los conteos que recibe; los conteos
      reales de órdenes conciliadas llegan con T49. (RF-59, RF-60)
      Hecho cuando: tests con los criterios de la Etapa 2 incompletos (`auto` trabaja como `confirm`) y completos;
      SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_status.py:stage_status(*, stage0_done, reviewed_plans_in_a_row,
      reconciled_orders_without_diff, tests_done)` → `StageStatus(stage, criteria, auto_allowed)` con los criterios de
      la etapa en curso y su avance (`7/10`, `29/30`, cada prueba hecha o pendiente); `STAGE2_TESTS` fija los nombres de
      las 10 pruebas a propósito de RF-59 (los que validará `orders record-test`, T45); `effective_mode(configured,
      stage)`: `auto` sin la Etapa 2 cumplida trabaja como `confirm`, con aviso (RF-60). Es el único bloqueo de modo que
      pide la spec: `suggest` y `confirm` no se tocan. 12 tests (Etapa 0, 1, 2 incompleta por una prueba o por 29
      órdenes, completa, otros modos, nombres desconocidos). SUITE: `1898 passed, 3 skipped, 511 warnings in 121.58s`;
      `.data/` no existe antes ni después.
- [x] T32b. Registro de las etapas (plan T31): la Etapa 0 derivada de la configuración y de los dos documentos, los
      planes revisados de la Etapa 1 (`plan_review` en el registro de control) y las órdenes conciliadas sin
      diferencias contadas desde las DBs, en `current_stage`. (RF-59, RF-60)
      Hecho cuando: tests con la Etapa 0 incompleta por cada requisito y completa, con 10 revisiones seguidas y con una
      que difiere en el medio, y con órdenes conciliadas; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_engine.py`: `stage0_missing(cfg, *, repo_root, symbol_map)` lista lo que le
      falta a la Etapa 0 (`COMMISSION_PER_LOT`; `SPREAD_MAX_PRICE` y `MARKET_HOURS` de cada símbolo de `MT5_SYMBOL_MAP`;
      `docs/preregistro-ordenes-demo.md`; la adenda que cita `RF-58` en `docs/p0-reglas-opcion2.md`);
      `reviewed_plans_in_a_row(entries)` cuenta los `plan_review` seguidos sin diferencias desde el último que difirió;
      `reconciled_orders_without_diff(rows)` cuenta los planes con `reconciled` y sin `reconcile_mismatch` en todas las
      cuentas; `current_stage(...)` los junta con las pruebas `stage2_test`, y el criterio de la Etapa 0 dice qué falta
      (`missing: ...`). `core/execution_status.stage_status` ganó `stage0_detail`; `tools/execution_store.py` ganó los
      tipos `plan_review` y `golden_master_passed` del registro de control. 9 tests: Etapa 0 completa, incompleta por
      cada dato de la configuración y por los dos documentos, 10 revisiones seguidas, una que difiere en el medio,
      órdenes conciliadas con y sin diferencias, y la etapa armada con los registros. SUITE: `2086 passed, 3 skipped,
      511 warnings in 94.96s`; `.data/` no existe antes ni después.
- [x] T33. `core/execution_results`: resultado combinado en unidades y en % del balance, conciliación con diferencias
      y `unreconciled` a las 24 h. (RF-44, RF-45)
      Hecho cuando: tests de §3.8 del plan (dos mitades, una sola en su primer objetivo = +0.5, deslizamiento, una
      diferencia de comisión); SUITE en verde.
      **Hecho 2026-10-30:** `core/execution_results.py`: `combined_result(halves, *, side, planned_unit,
      planned_volume_total, balance_used)` → `CombinedResult(units, pct_balance, net_money)` (unidades = Σ (salida −
      entrada) × signo × volumen / (unidad × volumen planeados), con los precios reales, así el deslizamiento entra
      solo; % = resultado + comisión + swap sobre el balance usado). `reconcile(plan_number, halves, deals, *, now_utc,
      unreconciled_after_h)` → `Reconciliation(status, differences)`: por mitad, sus transacciones por número mágico
      (entrada `in`; salida `out`/`out_by` promediada por volumen si cerró en partes; comisión de todas); cualquier
      diferencia de entrada, salida, volumen, resultado, comisión o swap es `reconcile_mismatch` con su detalle; sin
      transacciones, `pending` y `unreconciled` pasadas `UNRECONCILED_AFTER_H` del cierre. 13 tests de plan §3.8: dos
      mitades (+1.075), una sola en su primer objetivo (+0.5), deslizamiento, stop con costos, compra, una diferencia de
      comisión, cierre en partes, pendiente y sin conciliar a las 24 h. SUITE: `1911 passed, 3 skipped, 511 warnings in
      105.98s`; `.data/` no existe antes ni después.

## G. Persistencia y motor

- [x] T34. `tools/execution_store`: guardar y leer planes y eventos por cuenta, y sumar entre las cuentas de
      `REAL_ACCOUNTS`. (RF-1, RF-23)
      Hecho cuando: tests con dos DBs de cuenta en `tmp_path`; SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_store.py`: `insert_plan(session, *, account_key, **columnas)` (calcula el
      próximo `id` y escribe `id` y `plan_number` de una vez, porque la tabla no acepta `UPDATE`; si otro proceso tomó
      el `id`, reintenta; horas de Guatemala sin zona), `insert_event` (un `event_uid` repetido devuelve `False`; hora
      UTC con zona, guardada sin zona; payload JSON), `plan_record` y `status_event` (a UTC con zona, para las reglas),
      `read_accounts(accounts, data_dir)` (solo lectura `mode=ro`, columnas explícitas, sin migrar; una DB sin las
      tablas nuevas cuenta como sin planes, una que no existe se saltea), `exposed_analyses` (pares cuenta-análisis
      expuestos de todas las cuentas, con la máquina de estados de T30) y `closed_trades` (operaciones cerradas de todas
      las cuentas, con la hora de la última mitad y la suma de resultado, comisión y swap de sus eventos) para los topes
      de T27: las cuatro cuentas del diario operan en la misma cuenta demo. 9 tests con dos DBs de cuenta en `tmp_path`
      (números de plan, solo inserción, horas, eventos sin repetir, suma entre cuentas, DB vieja y faltante, lectura que
      no escribe). SUITE: `1919 passed, 3 skipped, 511 warnings in 106.18s`; `.data/` no existe antes ni después.
- [x] T35. `tools/execution_engine`: plan al guardar en los modos `off` y `suggest`, con todas las reglas y su motivo.
      (RF-1, RF-2, RF-3, RF-14)
      Hecho cuando: tests con el programa falso: `off` no guarda nada, `suggest` guarda el plan con `suggest_mode`;
      SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py`: `SavedAnalysis`, `EngineContext` (configuración, cuenta del
      broker, canal, sesión de la DB activa, clave y archivo de la cuenta, carpeta de datos, banco, `REAL_ACCOUNTS`,
      mapa de símbolos, reloj, espera, reloj de Windows, tiempo máximo de pedidos), `PlanOutcome`, `compute_plan`,
      `save_plan` y `plan_on_save` (`None` en `off`, sin guardar nada). Orden de las reglas: elegibilidad, dirección y
      niveles sin precio, activo verificado; estado (sin canal o sin estado `stale_data`, edad y relojes, cuenta demo,
      contrato, mercado); cálculo (entrada, niveles contra la entrada, objetivos, tamaño, spread, orden límite en
      paralelo); y lo que pide datos (toque con velas de 1 minuto desde el ancla, exposición de todas las cuentas, topes
      con las transacciones desde el lunes, duplicados, apagado de emergencia). Queda el primer motivo; el cálculo sigue
      mientras haya datos (RF-2: una sesión de prueba se calcula y se muestra) y los pedidos se saltean si ya hay
      motivo. `suggest` sin otro motivo → `suggest_mode`. `COMMISSION_PER_LOT` sin configurar fuera de `off` →
      `ExecutionConfigError`. `gt_to_utc`/`utc_to_gt` en el borde con la DB; `caps_snapshot` con el % del día y la
      semana, los expuestos y la hora. 11 tests con el programa falso: `off` no guarda nada, `suggest` guarda el plan
      completo (venta a 7686.00, 2.4 lotes, límite 7692.56) con `suggest_mode`, Choppy, sesión de prueba, retroactivo,
      estado viejo, sin canal, nivel tocado, apagado, reloj sin verificar, comisión faltante. SUITE: `1930 passed, 3
      skipped, 511 warnings in 109.10s`; `.data/` no existe antes ni después.
- [x] T36. Camino del modo `confirm`: recálculo al confirmar, vencimiento a los 15 min, rechazo, y la regla del nivel
      de ansiedad. (RF-15, RF-16, RF-18)
      Hecho cuando: tests de confirmación a tiempo, a los 16 min y rechazada; SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py`: `confirm_plan(analysis, ctx, *, anxiety_level, justification)`
      recalcula con el precio de ese momento en un plan `on_confirm` (el stop y el precio de validación salen del
      análisis, así que no cambian) y, sin motivo, registra el evento `confirmed` con el nivel de ansiedad y la
      justificación (para la fila del Tactical Audit, T49); pasada la ventana desde el guardado, `expire_confirmation`
      registra `confirmation_expired` una sola vez y no recalcula; `decline_plan` registra `declined_by_operator`;
      `check_anxiety`: 1 a 5, desde `ANXIETY_JUSTIFICATION_FROM` = 4 (el mismo umbral que
      `cli/main.ANXIETY_GATE_THRESHOLD`, comprobado por un test) la justificación es obligatoria, sin bloquear.
      `record_event` (`bm-<uuid4>`) y `latest_plan`. El envío lo agrega T37. 10 tests nuevos: espera en `confirm`,
      confirmación a las 12:52 con precio nuevo (entrada 7680.00, unidad 46, las dos mitades a 7640, 2.0 lotes), a los
      16 min, rechazada, ansiedad alta con y sin justificación, niveles inválidos y el umbral. SUITE: `1940 passed, 3
      skipped, 511 warnings in 108.43s`; `.data/` no existe antes ni después.
- [x] T37. Envío: escribir la orden, registrar `sent`, y reintentar dentro de la ventana ante `stale_data`,
      `spread_too_wide` y `broker_rejected`. (RF-19, RF-21, RF-33)
      Hecho cuando: tests con el programa falso que responde datos viejos y después frescos; SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py`: `send_plan` arma la `Instruction` (símbolo de MetaTrader, lado,
      volumen por mitad, stop, objetivos, niveles, ancla, guardado, riesgo, balance y hora de los topes), la escribe con
      `write_instruction` y registra `sent` con `expires_utc`; `plan_on_save` en `auto` envía al guardar si no hay
      motivo y `confirm_plan` envía al confirmar. `send_with_retries` (modo `auto`) recalcula en planes `retry` ante
      `stale_data` o `spread_too_wide`, esperando `ACCOUNT_STATUS_INTERVAL_S`, hasta enviar o hasta que no quede
      ventana; los demás motivos no se reintentan. `retry_rejected`: si el broker rechazó las dos mitades del último
      plan (eventos ingeridos) y queda ventana, reintenta; la regla de duplicados decide. 9 tests nuevos con el programa
      falso: `auto` envía y el programa llena, `suggest` nunca escribe una orden, `confirm` envía al confirmar, datos
      viejos y después frescos, spread ancho y después normal, fin de la ventana (8 esperas de 12:59:00 a 13:00:20),
      motivo final sin reintento, rechazo doble reintentado una vez, rechazo de una mitad no reintentado. Un test que
      esperaba con una función que no avanzaba el reloj quedó colgado y se corrigió (era el test, no el motor). SUITE:
      `1949 passed, 3 skipped, 511 warnings in 108.12s`; `.data/` no existe antes ni después.
- [x] T37b. Bloqueo del golden master (plan T32): `confirm` y `auto` calculan y muestran el plan pero no envían sin un
      `golden_master_passed` en el registro de control; motivo `golden_master_pending`. (RF-61)
      Hecho cuando: tests de envío bloqueado sin el registro y permitido con él, en los dos modos; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_engine.py`: `golden_master_passed(data_dir)` mira si el registro de control
      tiene un `golden_master_passed` (lo deja T67 al aprobar la comparación); `compute_plan`, en `confirm` y `auto`,
      sin ese registro deja el motivo `golden_master_pending` justo después de la elegibilidad: el plan se calcula y se
      muestra entero, pero no se envía nada (tampoco al confirmar); `suggest` no lo necesita. En los tests, el mundo de
      prueba de `tests/test_execution_engine_plan.py` agrega la aprobación salvo `golden_master=False`, y
      `operator_log(ctx)` lee el registro de control sin ella (9 tests que miraban el registro entero lo usan ahora). 5
      tests nuevos: bloqueado en `confirm` y en `auto` (con el plan calculado y sin orden escrita), bloqueado al
      confirmar, `suggest` sin bloqueo, y con la aprobación sale la orden. SUITE: `2091 passed, 3 skipped, 511 warnings
      in 112.15s`; `.data/` no existe antes ni después.
- [x] T38. `tools/execution_worker`: proceso de fondo del modo `auto`, lanzado como el export automático. (RF-19,
      RF-21, RF-33)
      Hecho cuando: test que lanza el proceso con `Popen` reemplazado y comprueba que termina al enviar o al vencer;
      SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_worker.py`: `start_worker(account_key, trade_id, *, data_dir, popen)` lanza
      `python -m tools.execution_worker --account K --trade-id ID` como el export automático (`start_new_session`,
      salida a `<ACCOUNTS_DATA_DIR>/execution/worker.log`, `PYTHONPATH` en el repo) y vuelve enseguida; si no se puede
      lanzar, lo anota en el log. `main(argv, *, context_factory)`: lee el análisis, toma un candado por análisis
      (`worker_<id>.lock`, el segundo proceso sale sin hacer nada) y corre `send_with_retries`; sale con 0 si envió, 1
      si se cerró la ventana, 2 sin análisis, 3 si el modo no es `auto`. En el motor: `load_saved_analysis(session,
      trade_id)` y `build_context(account_key, db_filename, ...)` con la configuración del `.env`. El reintento tras un
      rechazo del broker se suma en T40, con la ingesta de eventos. 6 tests con `Popen` reemplazado y el programa falso:
      lanzamiento, falla de lanzamiento, termina al enviar, termina al cerrarse la ventana, fuera de `auto` y sin
      análisis. SUITE: `1955 passed, 3 skipped, 511 warnings in 100.88s`; `.data/` no existe antes ni después.
- [x] T39. Apagado de emergencia en el motor (cancela planes que esperan, bloquea envíos) y levantamiento de la pausa
      semanal con motivo. (RF-25, RF-53, RF-54)
      Hecho cuando: tests de envío bloqueado con la bandera y de levantamiento registrado; SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py`: `set_kill_switch(ctx, on, *, by)` escribe o borra la bandera,
      lo anota en el registro de control (`kill_switch`, `on`/`off`, quién) y al encender `cancel_waiting_plans` cancela
      con un evento `kill_switch` los planes que esperan confirmación o envío en todas las cuentas de `REAL_ACCOUNTS` y
      en la activa (la máquina de estados los muestra `not sent: kill_switch`); `send_plan` vuelve a mirar la bandera
      justo antes de escribir y, si se encendió después del cálculo, no envía y deja el evento; solo apagarla deja
      enviar otra vez (RF-54). `lift_weekly_pause(ctx, reason)` anota el levantamiento con motivo obligatorio, válido
      hasta el lunes siguiente a las 00:00 de Guatemala; `live_caps(ctx)` calcula los topes en vivo para saber si hay
      pausa (T45). Los topes del plan y los en vivo comparten `_caps`. 9 tests: cancelación y envío bloqueado aunque se
      confirme, bandera encendida entre el cálculo y la escritura, apagar deja enviar, levantamiento con el ejemplo de
      plan.md §2.3, motivo vacío, sin canal, topes en vivo, y el estado `not sent: kill_switch`. SUITE: `1965 passed, 3
      skipped, 511 warnings in 102.77s`; `.data/` no existe antes ni después.
- [x] T40. Ingesta de eventos del programa automático a `order_event` de la cuenta que corresponde, sin repetir.
      (RF-37, RF-43)
      Hecho cuando: tests con eventos de dos cuentas y una ingesta repetida; SUITE en verde.
      **Hecho 2026-10-30:** Nuevo `tools/execution_reconcile.py` (el módulo del plan para RF-43 a RF-46):
      `ingest_events(channel, accounts, *, data_dir, sessions)` → `IngestResult(inserted, repeated, pending_lines,
      problems)` lleva cada evento completo del programa a `order_event` de su cuenta (la cuenta sale del número de plan
      con `account_key_of`, el análisis del plan guardado ahí), con el resto de las claves de la línea como payload; un
      `event_uid` ya ingerido no se repite; un evento sin plan, de una cuenta fuera de la lista o de un plan
      desconocido, y las líneas ilegibles del canal, van a `problems`. En `tools/execution_worker.py`,
      `follow_sent_plan`: después de enviar, cada `ACCOUNT_STATUS_INTERVAL_S` ingiere eventos; termina cuando el
      programa coloca, llena o rechaza (`not_placed`), o cuando la orden ya vencida no tuvo respuesta; si el broker
      rechazó las dos mitades, `retry_rejected` (RF-33). 7 tests: eventos de dos cuentas en su propia DB, ingesta
      repetida, eventos sin lugar, línea ilegible, el proceso que reintenta tras el rechazo doble y llena el segundo
      plan, y el que deja de seguir una orden sin respuesta. SUITE: `1971 passed, 3 skipped, 511 warnings in 105.07s`;
      `.data/` no existe antes ni después.

## H. CLI

- [x] T41. Gancho después de guardar en `flow_new_analysis`: `suggest` muestra el plan y deja la pregunta del Tactical
      Audit; `confirm` y `auto` la reemplazan. Un error del plan nunca deshace el guardado. (RF-1, RF-17, INV-1,
      INV-2)
      Hecho cuando: tests en el estilo de `tests/test_flow_new_analysis.py` en los cuatro modos y con el motor que
      falla; `tests/test_tactical_tier_gate.py`, `tests/test_emotional_gate.py`, `tests/test_stop_deviation_journal.py`
      y `tests/test_icd_consolidation.py` pasan sin cambios (INV-3); SUITE en verde.
      **Hecho 2026-10-30:** `cli/main.py`: `order_plan_after_save(trade_id)` se llama después de guardar, junto al
      export y el registro del P2: en `off` no hace nada; en `suggest` muestra el plan (`render_order_plan`, sin P0
      sistemático ni registros en paralelo, INV-4) y la pregunta del Tactical Audit queda; en `confirm` muestra el plan
      y abre `confirm_order_screen` (escrita acá para no dejar un marcador que se colgara; sus tests son de T42), y en
      `auto` avisa la orden enviada o, ante un motivo reintentable, lanza el proceso de fondo (T38); en los dos la
      pregunta se reemplaza (RF-17). `auto` sin la Etapa 2 trabaja como `confirm` con aviso (`effective_mode` con
      `tools/execution_engine.current_stage`, que hoy solo tiene las pruebas de la Etapa 2 del registro de control: el
      fin de la Etapa 0, los planes revisados de la Etapa 1 y las órdenes conciliadas cuentan 0, el lado seguro; cómo
      registrar la Etapa 0 y la 1 queda para decidir con el usuario). Cualquier error del motor se avisa y la pregunta
      queda: nunca deshace el guardado (INV-2). `active_account()` da la clave y el archivo de la cuenta activa. 9 tests
      en `tests/test_order_plan_hook.py` (los cuatro modos, `auto` antes de la Etapa 2, el reintento de fondo, el motor
      que falla, y el wizard que se saltea la pregunta); `test_tactical_tier_gate.py`, `test_emotional_gate.py`,
      `test_stop_deviation_journal.py`, `test_icd_consolidation.py` y `test_flow_new_analysis.py` sin cambios. SUITE:
      `1980 passed, 3 skipped, 511 warnings in 104.84s`; `.data/` no existe antes ni después.
- [x] T42. Pantalla de confirmación: panel con el plan y el tiempo que queda, nivel de ansiedad y justificación si es
      4 o más. (RF-15, RF-18)
      Hecho cuando: tests con `inquirer` simulado para ansiedad 3 y 4; SUITE en verde.
      **Hecho 2026-10-30:** `cli/main.py:confirm_order_screen(analysis, ctx, outcome)` (escrita en T41): el tiempo que
      queda (`Time left to confirm: N min SS s`), confirmar o rechazar; al confirmar, el nivel de ansiedad de 1 a 5
      (`ANXIETY_CHOICES`) y, desde `ANXIETY_GATE_THRESHOLD` (4), una justificación obligatoria con `get_mandatory_text`,
      como el gate emocional, sin bloquear el envío; `engine.confirm_plan` recalcula y envía; ante un motivo
      reintentable con ventana abierta deja confirmar otra vez; un motivo final o el fin de la ventana terminan la
      pantalla; rechazar llama a `engine.decline_plan`. 6 tests con `inquirer` simulado: ansiedad 3 sin justificación,
      ansiedad 4 con justificación (y se envía igual), rechazo, `stale_data` y segunda confirmación, motivo final,
      opciones 1 a 5. SUITE: `1986 passed, 3 skipped, 511 warnings in 120.27s`; `.data/` no existe antes ni después.
- [x] T43. Verificación de estado al abrir, antes del menú, con tiempo máximo de 10 s. (RF-40, RF-41, RF-42)
      Hecho cuando: tests del comando `start` con planes en distintos estados, con el programa fuera de línea y con el
      tiempo máximo vencido (el menú igual aparece); SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py`: `opening_check(ctx, report)` llena un `OpeningReport` paso a
      paso (estado del programa y `offline`, bandera, ingesta de eventos de T40, los planes de todas las cuentas con la
      máquina de estados: cierra con `confirmation_expired` los que pasaron la ventana —una vez— y arma una línea
      `cuenta símbolo análisis plan N: estado` por cada análisis que no esté cerrado y conciliado, con los `not sent` y
      los cerrados solo de las últimas `UNRECONCILED_AFTER_H` horas; las alertas de T31 sobre las posiciones; los topes
      en vivo si el programa está en línea; `needs_reason` para T44) y `run_opening_check(make_context, *, timeout_s)`
      lo corre en un hilo con tiempo máximo y devuelve lo que haya armado (una falla queda en `problems`).
      `cli/main.py:show_order_status_on_open()` se llama en `start` antes del menú: muestra las líneas, los frenos, las
      alertas con lo que hace el programa, `program offline` y el aviso de tiempo vencido; si hay algo que ver espera un
      Enter (el menú ocupa la pantalla entera); con `off` y sin canal no hace nada; nunca impide llegar al menú. 13
      tests: orden llenada e ingerida, confirmación vencida cerrada una sola vez con el programa fuera de línea,
      intervención manual, alerta sobre una posición sin stop, frenos, nada que mostrar, tiempo vencido, falla, lo que
      ve el operador, y `start` que muestra el estado antes del menú incluso si la verificación falla. SUITE: `1999
      passed, 3 skipped, 511 warnings in 106.93s`; `.data/` no existe antes ni después.
- [x] T44. Pedido del motivo de una intervención manual al abrir. (RF-43)
      Hecho cuando: tests con motivo cargado (desaparece la alerta) y omitido (la alerta sigue); SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_engine.py:record_manual_reason(item, reason, *, data_dir, clock)` anota un
      evento `manual_reason` con el motivo en la DB de la cuenta de la operación (el `item` de
      `OpeningReport.needs_reason`, que ahora lleva también el archivo de la DB); un motivo vacío no anota nada.
      `cli/main.py:ask_manual_intervention_reasons(report)`, llamada después del panel de T43: pide el motivo de cada
      intervención manual; es obligatorio pero nunca bloquea: con Enter se deja para la próxima apertura y la alerta
      sigue. 6 tests: con motivo la alerta desaparece y la operación vuelve a `order filled`; con motivo vacío o en
      blanco sigue; el CLI pregunta al abrir y anota solo si hay respuesta. SUITE: `2005 passed, 3 skipped, 511 warnings
      in 111.24s`; `.data/` no existe antes ni después.
- [x] T45. Grupo de comandos `orders`: `status`, `kill-switch`, `lift-weekly-pause`, `record-test`, `stage`. (RF-25,
      RF-53, RF-59)
      Hecho cuando: tests con `CliRunner` y los códigos de salida de §4.1 del plan; SUITE en verde.
      **Hecho 2026-10-30:** `cli/main.py`: grupo `orders` con `status` (las líneas de RF-40 con `run_opening_check`;
      salida 0), `kill-switch on|off` (`set_kill_switch`; 1 sin `MT5_COMMON_FILES_DIR`), `lift-weekly-pause --reason
      TEXT` (1 sin motivo o sin una pausa semanal activa según `live_caps`; si la hay, la levanta hasta el lunes),
      `record-test NAME --notes TEXT` (1 si el nombre no está en `STAGE2_TESTS`; si no, lo anota en el registro de
      control) y `stage` (etapa y criterios hechos o pendientes; salida 0). `order_status_lines(report, timeout_s)` arma
      las líneas que comparten la apertura (T43) y `orders status`; `_orders_context()` da el contexto de la cuenta
      activa. 11 tests con `CliRunner`, el programa falso y el registro de control en `tmp_path` (nunca el `.data/`
      real). SUITE: `2016 passed, 3 skipped, 511 warnings in 115.20s`; `.data/` no existe antes ni después.
- [x] T45b. Comando `orders review-plan PLAN --matches | --differs NOTA` y la misma acción en el menú Orders. (RF-59)
      Hecho cuando: tests con `CliRunner` de una revisión que coincide, una que difiere (con nota obligatoria) y un
      plan que no existe (salida 1); SUITE en verde.
      **Hecho 2026-11-01:** `cli/main.py`: `orders review-plan PLAN --matches | --differs NOTA` y la opción [8] del menú
      Orders anotan en el registro de control un `plan_review` (`plan_number`, `matches`, `note`) con
      `orders_review_plan`, que comparten. Si difiere, la nota es obligatoria (salida 1 sin ella); el plan tiene que
      existir en alguna cuenta de `REAL_ACCOUNTS` (salida 1 si no); exactamente una de las dos opciones (salida 2 si
      no). `current_stage` (T32b) cuenta los seguidos sin diferencias. 6 tests con `CliRunner` y con el menú: coincide,
      difiere con nota y sin nota, plan inexistente, sin veredicto o con los dos, y desde el menú. SUITE: `2097 passed,
      3 skipped, 511 warnings in 107.04s`; `.data/` no existe antes ni después.
- [x] T46. Opción "[O] Orders" en el menú principal, con las mismas acciones. (RF-53, RF-59)
      Hecho cuando: test de navegación del menú hasta el estado y vuelta; SUITE en verde.
      **Hecho 2026-10-30:** `cli/ui_manager.py`: opción `("o", "Orders (demo account)")` en el menú principal;
      `cli/main.py`: `start` la despacha a `flow_orders_menu()`, que ofrece Status, Kill switch ON/OFF, Lift the weekly
      pause (motivo obligatorio), Record a stage 2 test (elige de `STAGE2_TESTS`, notas obligatorias), Stage y Back.
      Para que el comando y el menú hagan lo mismo, la lógica de `orders` se separó en `orders_status_text`,
      `orders_kill_switch(on, by)`, `orders_lift_weekly_pause(reason)`, `orders_record_test(name, notes)` y
      `orders_stage_text`, que devuelven el mensaje (y si salió bien); los comandos salen con 1 si no. 4 tests: la
      opción en el menú, el submenú hasta el estado y vuelta, el apagado desde el menú (anotado como `menu`), y la
      navegación desde el menú principal con `o` y después `x`. SUITE: `2020 passed, 3 skipped, 511 warnings in 99.69s`;
      `.data/` no existe antes ni después.
- [x] T47. Bloqueo de la purga de un análisis con un plan enviado. (RF-49)
      Hecho cuando: tests de purga bloqueada y de purga permitida (plan no enviado, que queda como historial); SUITE en
      verde.
      **Hecho 2026-10-30:** `tools/execution_store.py:sent_plan_numbers(session, trade_id)` (planes con evento `sent`);
      en `cli/main.py`, la opción de purga de la reparación primero lo consulta y, si el análisis tiene una orden
      enviada, muestra el motivo con los números de plan y no purga; si no, la purga sigue como hoy y los planes y
      eventos quedan como historial con su `trade_id` (no tienen clave foránea). 2 tests en
      `tests/test_repair_analysis_audits.py` (purga bloqueada con un plan enviado; purga permitida con un plan
      `suggest_mode`, que queda en `order_plan`); los 6 tests de antes del archivo siguen igual. SUITE: `2022 passed, 3
      skipped, 511 warnings in 101.14s`; `.data/` no existe antes ni después.
- [x] T48. La reparación del Tactical Audit no ofrece filas `demo_auto`. (RF-47)
      Hecho cuando: test en el estilo de `tests/test_repair_analysis_audits.py` con una fila manual y una
      `demo_auto`; SUITE en verde.
      **Hecho 2026-10-30:** `cli/main.py`, `flow_repair_analysis_audits`: la elección de la fila táctica a reparar usa
      solo las filas de origen manual (`origin` distinto de `demo_auto`); si hay filas automáticas lo avisa en una
      línea. Con una sola fila manual no pregunta cuál. Su juicio se edita con su propio flujo (T50). 1 test en el
      estilo de `tests/test_repair_analysis_audits.py`: una fila manual y una `demo_auto`; se edita la manual y la
      automática queda igual; los 8 tests de antes del archivo siguen igual. SUITE: `2023 passed, 3 skipped, 511
      warnings in 108.08s`; `.data/` no existe antes ni después.

## I. Conciliación, reportes y Notion

- [x] T49. Conciliación con las transacciones de la cuenta y fila `demo_auto` en el Tactical Audit, una sola por
      operación, con la tabla de §2.2 del plan. (RF-44, RF-45, RF-46)
      Hecho cuando: tests con dos mitades, una sola, una diferencia de precio y una conciliación repetida (no duplica);
      SUITE en verde.
      **Hecho 2026-10-30:** `tools/execution_reconcile.py`: `half_results(events)` arma cada mitad con sus eventos
      (entrada y volumen del `filled`; salida, resultado, comisión y swap del cierre: `first_target`, `final_target`,
      `stop`, `breakeven_missed`, `protection_failed`, `stop_out` sin mitad = todas, o `manual_intervention` con
      `action=close`) y da `None` si alguna mitad sigue abierta; `reconcile_operation(session, plan, events, deals, *,
      now_utc, unreconciled_after_h)` concilia con `core.execution_results.reconcile`: conciliada, crea una sola fila
      `demo_auto` por operación (`demo_auto_row`: tabla de plan §2.2, más el nivel de ansiedad y la justificación del
      evento `confirmed`; juicio vacío) y anota `reconciled` una vez; con diferencias anota `reconcile_mismatch` con el
      detalle, una vez, sin fila. En el motor, `reconcile_closed_operations` corre en la verificación al abrir con el
      programa en línea (pide las transacciones desde la primera llenada menos 1 h); las operaciones conciliadas dejan
      de listarse y las que pasan 24 h sin conciliar se muestran `unreconciled`. 10 tests: dos mitades (fila con r
      1.075, resultado 103.2, riesgo 96, cierre promedio 7643), una sola mitad (0.575), diferencia de precio (anotada
      una vez, sin fila), conciliación repetida (no duplica), operación abierta, sin transacciones a las 26 h, ansiedad
      de la confirmación, `stop_out`, y en la apertura: conciliada fuera de la lista con su fila, y `unreconciled` a las
      25 h. SUITE: `2033 passed, 3 skipped, 511 warnings in 107.71s`; `.data/` no existe antes ni después.
- [x] T50. Flujo de juicio de una operación automática: lección y emociones sobre su propia fila, sin gates de
      entrada y sin crear filas. (RF-47)
      Hecho cuando: test que edita la lección de una fila `demo_auto` y comprueba que no hay filas nuevas; SUITE en
      verde.
      **Hecho 2026-11-01:** `tools/execution_reconcile.py`: `update_demo_auto_judgement(session, tactical_id, **campos)`
      edita solo los campos de juicio (`JUDGEMENT_FIELDS`: lección, imagen de la lección, emoción principal, emociones
      antes, durante y después, niveles de impaciencia y claridad, errores de conducta, patrones cognitivos, si siguió
      el plan) de una fila `demo_auto` existente; un campo de ejecución o de gates, o una fila manual, es error; nunca
      crea filas. `demo_auto_rows(session)`. `cli/main.py:flow_judge_automatic_operation()`, opción [7] del menú Orders:
      elige la operación (análisis, plan, cierre, resultado en R) y pide lección, emoción principal y emociones, todo
      opcional y sin gates. 7 tests: editar la lección sin filas nuevas y sin tocar la ejecución, campos de ejecución y
      de gates rechazados, fila manual rechazada, la pantalla con `inquirer` simulado y sin operaciones. SUITE: `2040
      passed, 3 skipped, 511 warnings in 137.97s`; `.data/` no existe antes ni después.
- [x] T51. Reportes: `origin` en `tools/report_data.py` y en las columnas de segmento de `core/analytics_engine.py`.
      (RF-46)
      Hecho cuando: test con filas manuales y `demo_auto` que muestra los totales en dinero por origen; SUITE en verde.
      **Hecho 2026-11-01:** `tools/report_data.py:load_report_data` trae `origin` en `merged` (y en
      `tactical_df`/`llm_df`, que llevan la tabla entera); una DB que todavía no tiene la columna se lee como `manual`
      (RF-46). `core/analytics_engine.py:compute_trade_kpis_extended` agrega `origin` a las columnas de segmento por
      defecto, así el reporte muestra los totales en dinero también por origen (D37). 3 tests: totales por origen
      (manual +30.00 en 2, demo_auto +4.30 en 2), `merged` con los dos orígenes desde una DB de prueba, y una DB sin la
      columna leída como manual. SUITE: `2043 passed, 3 skipped, 511 warnings in 170.87s`; `.data/` no existe antes ni
      después.
- [x] T52. Notion: la propiedad de origen solo si `NOTION_ORIGIN_PROPERTY` está configurada. (RF-46)
      Hecho cuando: tests con `requests_mock` con y sin la clave; SUITE en verde.
      **Hecho 2026-11-01:** `tools/notion_sync.py`: `origin_property()` lee `NOTION_ORIGIN_PROPERTY` del entorno (el
      sync corre como proceso aparte y no depende del resto de la configuración de órdenes; vacía o en blanco es "sin
      propiedad"); `map_tactical_payload` agrega `{<propiedad>: {"select": {"name": origen}}}` solo si está configurada
      (una fila sin origen va como `manual`); las dos pasadas del sync pasan el origen de cada fila
      (`tools/database.get_tactical_audit_sync_targets` y la primera pasada). Sin la clave el payload queda como antes,
      así una base de Notion sin esa propiedad no rechaza la página (plan T17). 6 tests con `requests_mock` (con la
      clave, para `demo_auto` y `manual`; sin la clave, vacía y en blanco; fila sin origen);
      `tests/test_notion_sync_two_pass.py` sigue igual. SUITE: `2049 passed, 3 skipped, 511 warnings in 664.05s`;
      `.data/` no existe antes ni después.

## J. Registros en paralelo

- [x] T53. `tools/execution_shadow`: orden límite en paralelo con vencimiento de 4 h y sin vencimiento, con el motor
      de la simulación de referencia. (RF-50)
      Hecho cuando: tests con velas de prueba (se llena, se cancela por el objetivo, vence); SUITE en verde.
      **Hecho 2026-11-01:** Nuevo `tools/execution_shadow.py`: `simulate_limit(direction, limit_entry, stop, target,
      path, *, start, expiry_h)` → `ShadowLimitResult(status, R, fill_time, exit_time)` con el motor de la simulación de
      referencia (`opcion_b.simulate`, rama límite): desde el guardado, se cancela si la vela toca el precio de
      validación (también si en esa misma vela se llenaría), se llena si llega a la entrada límite (con el stop en la
      misma vela, −1), vence a las `expiry_h` horas (`None` = sin vencimiento) o queda `pending` si el banco todavía no
      cubre el vencimiento (por el cierre de la última vela, como la referencia); `manage(entry, stop, target, bars)` es
      la Regla 2 de `opcion_b.manage` (la A a +1 unidad, la B a la validación o a la entrada; si la validación llega
      antes que la unidad, sale todo ahí). Una venta se espeja como `sim_lib.normalized`. 13 tests con velas de prueba:
      llenada con +2.0 y con +0.5, stop, llenado y stop en la misma vela, cancelada por el objetivo (también en la misma
      vela), vencida a las 4 h y llenada sin vencimiento, pendiente, abierta, velas anteriores al guardado, la venta
      espejada, validación antes que la unidad, dirección inválida. SUITE: `2062 passed, 3 skipped, 511 warnings in
      119.19s`; `.data/` no existe antes ni después.
- [x] T54. Edge mixto y O2 desde los registros del P0 y el P2, ocultos. (RF-51)
      Hecho cuando: tests del cálculo y un test que recorre las salidas del CLI y no encuentra `mixed_edge` ni `o2`;
      SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_shadow.py`: `shadow_signals(layers, *, p0_line, d600)` → señales `o2` (la
      dirección del P0 sistemático) y `mixed_edge` (el edge del operador con el P0 de O2 y el P2 de D600, sin D600 vale
      0); reusa la receta H3b congelada de la medición prospectiva (`tools/p0_prospectivo.h3_directions`,
      `valid_log_line`, `MODEL`, `MODEL_HASH`) sin copiarla ni tocarla, con un import local porque trae `cli.main` (los
      pesos y `determine_market_bias` solo viven ahí), así importar el módulo no carga el CLI. `signals_for_analysis`
      toma las líneas vigentes de los dos registros (sin línea válida de O2 —otra huella o pendiente— no hay señales;
      los registros solo tienen análisis posteriores al alta de cada modelo). `record_signals` las guarda en
      `shadow_signal` (`row_type=signal`) una vez por análisis y tipo. 8 tests: compra con todo largo, edge mixto Choppy
      con el P0 y el P2 sistemáticos en contra, D600 faltante, sin línea de O2, lectura de los registros con huella
      vieja y pendiente, registro una sola vez, ningún módulo de `cli/` los lee, y `orders status`, `orders stage` y el
      panel del plan no muestran `mixed_edge`, `o2` ni `shadow` con señales guardadas. SUITE: `2070 passed, 3 skipped,
      511 warnings in 675.70s`; `.data/` no existe antes ni después.
- [x] T55. Resultado medido de cada plan y gancho en el catch-up de `tools/candle_sync.py`. (RF-52)
      Hecho cuando: test del catch-up con un export fusionado falso que agrega los registros una sola vez; SUITE en
      verde.
      **Hecho 2026-11-01:** `tools/execution_shadow.py:catch_up(symbol, accounts_data_dir, bank_root, real_accounts,
      symbol_map)`: por cada análisis con plan de `symbol` en las cuentas de `REAL_ACCOUNTS` (sin retroactivos ni
      sesiones de prueba), desde el guardado y con las velas del banco (`forward_path` hasta `horizon_end`), registra en
      `shadow_signal` con `row_type=result`: `plan_outcome` ("siempre a mercado al guardar" con la Regla 2,
      `market_outcome`; entrada la del plan o, si falta, el cierre del banco; `no_order` si al guardar ya había pasado
      un nivel), `limit_midpoint_4h` y `limit_midpoint_noexp` (T53), y para `o2` y `mixed_edge` la señal (T54) y su
      resultado entrando al cierre del banco con los niveles del análisis orientados a esa dirección. Solo registra lo
      resuelto o lo que el banco cubre hasta el fin del horizonte; lo demás espera. Una fila por análisis, tipo y
      `row_type`. Gancho en `tools/candle_sync.py` después de cada export fusionado, junto a los del P2 y el P0, que
      nunca cambia el resultado del export (`SyncResult.shadow_logged` / `shadow_error` en `tools/candle_bank.py`; el
      log dice solo cuántas filas: `order records: N new rows`, sin valores, INV-4). 6 tests: el catch-up con banco y
      registros de prueba agrega 7 filas y un segundo no repite, lo no resuelto espera al siguiente catch-up, sin banco
      no hay filas, `no_order`; y en `tests/test_p0_model_feedback.py` el gancho con un export fusionado falso y uno que
      falla sin tocar la fusión. SUITE: `2076 passed, 3 skipped, 511 warnings in 137.78s`; `.data/` no existe antes ni
      después.

## K. Guarda y backup

- [x] T56. `tests/test_broker_write_guard.py`: falla si algún archivo fuera del módulo de esta spec escribe órdenes
      del canal o contiene una función de envío de órdenes, o si `MetaTrader5` aparece en `requirements.txt`. (RF-62,
      INV-6)
      Hecho cuando: el test pasa sobre el repo y falla sobre un archivo de prueba que viola cada regla; SUITE en verde.
      **Hecho 2026-11-01:** `tests/test_broker_write_guard.py`: `violations(root)` recorre el código Python del repo
      (menos `tests/` y las carpetas ocultas) y marca: escribir órdenes (`write_instruction`, la carpeta `instructions`
      del canal o `INSTRUCTIONS`) fuera de `WRITERS` (`tools/execution_channel.py`, `tools/execution_engine.py`); llamar
      a una función de envío (`plan_on_save`, `confirm_plan`, `send_plan`, `send_with_retries`, `retry_rejected`) fuera
      de `SENDERS` (el motor, el proceso de fondo y `cli/main.py`); usar la API de órdenes de MetaTrader (`order_send`,
      `order_check`, `OrderSend`, `TRADE_ACTION_*`) en cualquier archivo, también en `specs/` y `windows_export/` (leer,
      como `copy_rates_range`, está permitido); y `MetaTrader5` en `requirements.txt` (en `requirements-windows.txt`
      sí). Cambiar quién puede escribir o enviar es cambiar esas listas, a la vista en el diff. 6 tests: el repo pasa, y
      una violación de cada regla en un repo de prueba falla (incluida una escritura disimulada con `os.path.join`), y
      no se recorren `tests/` ni las carpetas ocultas. SUITE: `2103 passed, 3 skipped, 511 warnings in 98.09s`; `.data/`
      no existe antes ni después.
- [x] T57. `tools/backup.py` incluye `.data/execution/`. (NFR-1)
      Hecho cuando: test en el estilo de `tests/test_backup.py` que lista el artefacto nuevo; SUITE en verde.
      **Hecho 2026-11-01:** `tools/backup.py`: artefacto nuevo `execution.tar.gz` (`archive_execution_dir`: solo los
      `.jsonl` y `.log` de `.data/execution/`, con rutas `execution/<archivo>`, sin candados, temporales, enlaces ni
      subcarpetas) en los tres medios con su verificación SHA-256 (`backup_execution`, B2 en
      `execution/<fecha>.tar.gz`), sumado a `main_backup` después del banco de velas; `restore_execution_archive` lo
      descomprime en `<destino>/execution/` validando cada entrada antes de escribir (todo o nada). Sin la carpeta no
      hay artefacto. 11 tests en `tests/test_backup_execution.py`: qué entra, los tres medios con la misma huella, sin
      carpeta, `main_backup` lo lista, restore desde local, y seis archivos adulterados rechazados sin escribir nada.
      CLAUDE.md dice "6 artefactos": con este son 7; queda anotado para el cambio de CLAUDE.md de T74. SUITE: `2114
      passed, 3 skipped, 511 warnings in 98.71s`; `.data/` no existe antes ni después.

## K2. Correcciones de la revisión externa del 2026-11-01

Una revisión de solo lectura de la rama en `d602fe2` dio 0 hallazgos bloqueantes, 2 altos, 4 medios y 4 menores. Todos
se verificaron contra el código antes de corregirlos. Van antes de T58 porque T62 a T66 se construyen sobre el mismo
protocolo.

- [x] R1. Guarda del esquema (alto, A2): `init_db` no agrega las tablas de la spec 003 a una DB del diario que ya
      existe; falla cerrado, con un mensaje que manda a la migración de T73, el único camino. (NFR-1)
      Hecho cuando: tests de una DB vieja que queda igual (sin tablas ni columnas nuevas), de una DB nueva y de una ya
      migrada que abren, y del CLI que sale con el mensaje; SUITE en verde.
      **Hecho 2026-11-01:** `tools/database.py`: `execution_schema_pending(db_url)` lee el archivo en solo lectura
      (`mode=ro`) antes de abrir el motor y da verdadero si ya es un diario (`unified_department`) sin `order_plan`;
      `init_db(..., migrate_execution_schema=False)` levanta entonces `ExecutionSchemaPending` sin tocar la DB (ni
      tablas, ni columnas, ni el modo del diario). Una DB nueva, vacía o en memoria se crea entera como siempre, y una
      ya migrada abre como siempre. Solo la migración de T73 pasa `migrate_execution_schema=True`. En `cli/main.py`, el
      grupo `cli()` convierte el error en un `ClickException` (sale con 1 y el mensaje, sin traceback) y cargar una
      Flight Session vieja muestra el mensaje y no la activa ni toca `flight_sessions.json`. Con la guarda, `trading`
      sobre `main` en el checkout principal se detiene antes de migrar. Mientras T73 no corra, también fallan cerrado el
      resto de los usos de `init_db` sobre DBs viejas (el ensayo del backfill de la spec 002 sobre copias, los scripts
      sueltos, Notion). 6 tests en `tests/test_execution_schema_guard.py`: diario viejo intacto byte por byte, la
      migración que agrega el esquema, DB nueva y en memoria, qué DBs están pendientes, el CLI que sale con el mensaje y
      la Flight Session vieja que no se carga; en `tests/test_database_spec003_schema.py` la DB "como las reales de hoy"
      ya no tiene las tres tablas, y los casos sobre DBs existentes pasan por la migración. SUITE: `2120 passed, 3
      skipped, 511 warnings in 93.42s`; `.data/` no existe antes ni después.
- [x] R2. Topes y exposición con los eventos al día (alto, A1): las reglas que leen las cuentas ingieren antes los
      eventos del programa; la exposición cuenta un plan con posición o transacción propia aunque no tenga eventos; y
      el estado `missing SL/TP` sale de las posiciones sin stop u objetivo (menor). (RF-23 a RF-25, RF-40)
      Hecho cuando: tests en el estilo de T27 y T37 con eventos sin ingerir: las pérdidas del día frenan con
      `daily_loss_cap`, y una orden enviada con posición y sin eventos cuenta como expuesta; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_engine.py`: `fresh_rows(ctx)` ingiere los eventos del programa de todas las
      cuentas (con `ingest_events`, reusando la sesión activa) antes de leerlas; la usan las reglas que leen las cuentas
      (`_ask_the_program`: exposición, topes y duplicados) y `live_caps` (`orders lift-weekly-pause`).
      `live_plan_numbers(positions, deals)` da los planes con posición o transacción propia por número mágico;
      `tools/execution_store.exposed_analyses` ganó `live_plans` y se lo pasa a la máquina de estados como
      `has_position_or_deal`, así una orden enviada con posición no vence por falta de eventos. La verificación al abrir
      pasa `has_position_or_deal` y `missing_protection` (posiciones sin stop u objetivo) desde el estado, y la línea de
      RF-40 ahora dice `missing SL/TP` (menor de la revisión). 6 tests nuevos: tres operaciones cerradas en el stop con
      los eventos solo en el canal frenan con `daily_loss_cap` (día −3.30%) y los seis stops quedan ingeridos;
      `live_caps` también; tres órdenes enviadas hace 10 min sin eventos pero con posición dan `max_exposure`, y sin
      posición vencen (control); en la verificación al abrir, `missing SL/TP` y la orden con posición que sigue `order
      sent` hasta que la posición desaparece. Un test viejo (`test_broker_rejected_both_halves_is_retried_once`) anotaba
      rechazos en la DB mientras el programa falso llenaba la orden en el canal; con la ingesta nueva el motor veía el
      llenado. Se corrigió el test (el programa falso rechaza), no el motor. SUITE: `2126 passed, 3 skipped, 511
      warnings in 93.48s`; `.data/` no existe antes ni después.
- [x] R3. `sent` antes de escribir la orden (medio, M1); `send_failed` si la escritura falla; un plan con eventos del
      programa cuenta como operación aunque le falte `sent`. (RF-33, RF-37, RF-40)
      Hecho cuando: tests con la DB que falla al anotar `sent` (no se escribe la orden), con la escritura que falla
      (queda `send_failed`) y con eventos del programa sin `sent`; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_engine.py:send_plan`: valida el vencimiento con `checked_expiry` (nuevo en
      `tools/execution_channel.py`, el mismo chequeo que ya hacía `write_instruction`), anota `sent` y recién después
      escribe la orden. Si anotar `sent` falla (por ejemplo, la DB ocupada), no se escribe nada. Si la escritura falla y
      la orden no quedó en el canal, anota `send_failed` con el error y el error sigue; si quedó igual (el error vino
      después), cuenta como enviada. `core/execution_status.py`: `send_failed` sin eventos del programa es `not sent:
      send_failed`, no expuesta; un plan con eventos del programa (`PROGRAM_KINDS`) es una operación aunque le falte
      `sent`. `core/execution_rules.duplicate_check`: un `sent` con `send_failed` no bloquea otro intento.
      `tools/execution_store.sent_plan_numbers` (bloqueo de la purga) también ve los planes con eventos del programa. 7
      tests nuevos: la DB que falla al anotar `sent` (no hay orden escrita ni eventos), la escritura que falla (queda
      `send_failed`, la línea dice `not sent: send_failed` y el reintento sale), el error después de escribir (cuenta
      como enviada), tres de la máquina de estados (`send_failed`, eventos sin `sent`, un rechazo sin `sent`) y la
      purga. SUITE: `2133 passed, 3 skipped, 511 warnings in 94.60s`; `.data/` no existe antes ni después.
- [x] R4. El bloqueo de `auto` (RF-60) dentro del motor (medio, M2): `plan_on_save`, `send_with_retries` y el proceso
      de fondo usan el modo permitido por la etapa, no el configurado.
      Hecho cuando: tests del motor y del proceso de fondo en `auto` sin la Etapa 2, que no envían; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_engine.py:allowed_mode(ctx)`: el modo con el que trabaja el motor; `auto`
      sin los criterios de la Etapa 2 (con `current_stage` sobre la carpeta, la configuración, los símbolos y las
      cuentas del contexto) trabaja como `confirm`, con el mismo aviso del CLI. Lo usan `plan_on_save` (el plan se
      guarda en `confirm` y no se envía), `send_with_retries` (levanta `AutoNotAllowed`, así `retry_rejected` tampoco
      envía) y `tools/execution_worker.main` (sale con 3 y el aviso, sin calcular nada). El gancho del CLI sigue igual;
      ahora el motor no depende de él. En los tests, el mundo de prueba de `tests/test_execution_engine_plan.py` cumple
      la Etapa 2 salvo `stage2=False`, como el golden master (la etapa real se prueba en
      `tests/test_execution_engine.py`). 3 tests nuevos: `auto` sin la Etapa 2 guarda un plan `confirm` sin enviar, el
      proceso de fondo sale con 3 sin calcular, y `send_with_retries` se niega. SUITE: `2136 passed, 3 skipped, 511
      warnings in 94.03s`; `.data/` no existe antes ni después.
- [x] R5. Todo cierre nombra su mitad (medio, M4): la ingesta rechaza un cierre sin mitad, y el resultado ya no se
      reparte entre las dos mitades. Agregado al protocolo para T66. (RF-37, RF-44)
      Hecho cuando: tests de un cierre sin mitad rechazado por la ingesta y de un cierre de las dos mitades con un
      evento por mitad, conciliado sin duplicar el resultado; SUITE en verde.
      **Hecho 2026-11-01:** `tools/execution_reconcile.py`: `ingest_events` rechaza un evento de cierre sin mitad
      (`first_target`, `final_target`, `stop`, `breakeven_missed`, `protection_failed`, `stop_out`, o
      `manual_intervention` con `action=close`) y lo informa en `problems`; `half_results` asigna cada cierre solo a su
      mitad, así un resultado nunca se reparte ni se repite. `core/execution_status._closes` hace lo mismo. Regla
      anotada en el protocolo de plan.md §2.4 (para T66): un `stop_out` de las dos mitades son dos eventos, cada uno con
      su resultado. Tests: la ingesta que rechaza dos cierres sin mitad y deja entrar el de la mitad B y una
      intervención que no cierra; el `stop_out` de las dos mitades con un evento por mitad (−8.40 cada una, sin
      duplicar); un cierre sin mitad que no reparte nada; y en la máquina de estados, el `stop_out` y el cierre a mano
      por mitad, y el cierre sin mitad que no cierra ninguna. SUITE: `2139 passed, 3 skipped, 511 warnings in 98.54s`;
      `.data/` no existe antes ni después.
- [x] R6. Notion (medio, M3): mientras `NOTION_ORIGIN_PROPERTY` no esté configurada, las filas `demo_auto` esperan sin
      sincronizar y las manuales siguen como hoy; así nunca suben sin su origen (D37, plan T17). (RF-46)
      Hecho cuando: tests con `requests_mock` con y sin la clave; SUITE en verde.
      **Hecho 2026-11-01:** `tools/notion_sync.py:waits_for_origin(origin)`: una ejecución `demo_auto` espera sin
      sincronizar mientras `NOTION_ORIGIN_PROPERTY` no esté configurada (D37 pide el origen en Notion; plan T17 no lo
      manda sin la propiedad, porque la API rechazaría la página). En la primera pasada la fila se saltea sin error y el
      análisis no pasa a SYNCED ni a FAILED si solo quedan filas esperando; la segunda pasada tampoco la toma. Cuando se
      configura la clave, la sube la pasada que corresponda, con su origen. Las manuales siguen como siempre. Tests:
      `test_without_the_property_nothing_is_sent` ahora usa una fila manual (sube sin la propiedad); 2 nuevos (análisis
      SYNCED y READY_FOR_NOTION): sin la clave la fila automática no sube, no hay error y el estado no cambia; con la
      clave, sube con `demo_auto`. SUITE: `2141 passed, 3 skipped, 511 warnings in 94.16s`; `.data/` no existe antes ni
      después.

Quedan como notas, sin tarea propia: T71 tiene que definir el resultado por operación después de costos (D33), porque
la fila `demo_auto` guarda `r_multiple` sin costos y `pnl_and_cost` con costos; en la Etapa 1 conviene contar los
`touch_unknown` (RF-6 tolera un solo minuto sin velas); y la segunda revisión del programa automático (apagado,
vencimiento, cuenta) es la de T62, mientras que la exposición y los topes los decide blast_master (plan T23).

## L. Programa automático en MetaTrader 🖐

Se valida en el probador de estrategias, que simula. Ninguna de estas tareas coloca una orden en la cuenta demo.

- [x] T58. 🖐 Esqueleto de `mt5/BlastMasterExecutor.mq5` y `tools/ea_deploy.py` (copia a `MQL5/Experts/BlastMaster/`
      y compilación con `MetaEditor64.exe`). (RF-61)
      Hecho cuando: `python -m tools.ea_deploy` muestra la compilación con 0 errores.
      **Hecho 2026-11-01:** `mt5/BlastMasterExecutor.mq5`: el esqueleto (versión 1.00, protocolo 1): pone el
      temporizador de 1 s, avisa en el log de MetaTrader que arrancó y que no opera, y no hace nada más; ningún activo
      ni número de cuenta en el código; ASCII a propósito (MetaEditor lee un archivo sin marca de codificación como
      ANSI). `tools/ea_deploy.py` (`python -m tools.ea_deploy [--terminal-dir] [--metaeditor] [--dry-run]`): copia el
      programa a `MQL5/Experts/BlastMaster/` y los `mt5/include/BlastMaster/*.mqh` a `MQL5/Include/BlastMaster/`,
      compila con `MetaEditor64.exe /compile` lanzado directo desde WSL (sin `powershell.exe`, a diferencia del plan §1,
      para no escapar las rutas dos veces), lee el log en UTF-16 y sale con 0 solo con 0 errores y un `.ex5` nuevo (por
      la hora del archivo, no por los relojes). La carpeta de datos de la terminal sale de `--terminal-dir`, de
      `MT5_TERMINAL_DATA_DIR` (clave nueva, opcional, en `.env.template`) o, al lado de `MT5_COMMON_FILES_DIR`, de la
      única cuyo `origin.txt` dice la carpeta de MetaEditor. 11 tests en `tests/test_ea_deploy.py`, en `tmp_path` con un
      compilador falso: rutas, búsqueda de la terminal, copia y compilación con 0 errores, errores y advertencias,
      `.ex5` viejo, compilador que no corre, `--dry-run`, log de formato viejo, carpeta que no es de una terminal, y
      fuentes en ASCII. Corrida real el 2026-11-01 sobre la terminal `D0E8209F…` (`C:\Program Files\MetaTrader 5`):
      primero `--dry-run`, después la copia y la compilación: `Result: 0 errors, 0 warnings, 368 ms elapsed`, `.ex5` de
      6704 bytes. La versión `0.1` y `0.10` daban la advertencia 68 (MQL5 Market pide `xxx.yyy`); con `1.00`, 0
      advertencias. El `.ex5` y el log quedan solo en Windows. SUITE: `2152 passed, 3 skipped, 511 warnings in 94.25s`;
      `.data/` no existe antes ni después.
- [x] T59. 🖐 Al arrancar: una sola copia, cuenta demo, número de cuenta; rango propio de números mágicos. (RF-22,
      RF-35)
      Hecho cuando: con el programa en un gráfico, una segunda copia no arranca y queda el motivo en el log de
      MetaTrader.
      **Hecho 2026-11-02 (código del 2026-11-01):** `mt5/BlastMasterExecutor.mq5` 1.01: al
      arrancar exige una cuenta demo (si no, no arranca: "is not a demo account", RF-22), abre sin compartir
      `Common\Files\BlastMaster\<cuenta>\executor.lock` (una segunda copia, en otro gráfico o en otra terminal de la PC,
      no lo puede abrir y no arranca: "another copy is already running", RF-27) y cuenta las posiciones propias por número
      mágico, dejando las demás (RF-35). Si al arrancar la terminal todavía no sabe la cuenta, revisa en el temporizador.
      Un cambio de cuenta vuelve a revisar todo. En el probador usa `BlastMaster\tester` sin candado (plan §2.6).
      `mt5/include/BlastMaster/Magic.mqh` (números mágicos) y `Channel.mqh` (carpeta y candado);
      `tests/test_mql5_constants.py` compara sus constantes con `config/execution.py`. Compilado con `python -m
      tools.ea_deploy`: 0 errores, 0 advertencias. Prueba del usuario en la demo, leída de `MQL5\Logs\20261102.log`:
      la copia en XAUUSD M5 arrancó ("started for account …544 (demo, ICMarketsSC-Demo) … 0 own positions, 0 others
      left alone"); las de US500 H1 y BTCUSD H1 no arrancaron ("another copy is already running … executor.lock is
      taken, error 5004", motivo 8 = falló el inicio) y MetaTrader las sacó del gráfico.
- [x] T60. 🖐 Estado cada 10 s: activos de `symbols.txt`, sesiones, datos del contrato, precios, spread, horas en UTC
      y latido. (RF-12, RF-38, RF-57)
      Hecho cuando: `python -m tools.execution_channel status` lee el estado con edad menor a 10 s y los datos
      coinciden con `exploracion/mt5_probe.py`.
      **Hecho 2026-11-02:** `mt5/include/BlastMaster/Channel.mqh` (mensajes `key=value` con SHA-256, escritos en un
      temporal y renombrados; lectura que rechaza versión desconocida o suma que no coincide) y `Status.mqh`: cada 10 s
      el programa (1.03) escribe `status.txt` con cuenta, servidor, modo de cuenta y de margen, moneda, balance,
      permisos de trading de la terminal y del programa, `server_utc_offset_s` (hora del servidor − UTC en vivo,
      redondeada a 15 min), y por cada activo de `symbols.txt` el precio de compra y de venta, la hora del último tick
      (del servidor), los datos del contrato, si se puede operar ahora y sus sesiones de lunes a domingo; al final, las
      posiciones propias. Hueco encontrado y cerrado: nadie escribía `symbols.txt`; ahora lo escribe la verificación al
      abrir y `python -m tools.execution_channel symbols` (`tools/execution_engine.write_symbols_list`, los activos
      verificados de T25), con 2 tests. MetaTrader no recarga un programa compilado desde la línea de comandos (lo hace
      con el MetaEditor de la terminal): `tools/ea_deploy.py` lo recuerda al terminar. Prueba en vivo el 2026-11-02 con
      la cuenta demo: `symbols.txt` = BTCUSD, US500, USTEC, XAUUSD (los cuatro con reloj verificado en el banco);
      `python -m tools.execution_channel status` lee el estado (balance 1699.97, spreads 5.00 / 0.30 / 0.90 / 0.19, los
      cuatro abiertos, desfase 7200); los datos del contrato de los cuatro y los de la cuenta coinciden con
      `symbol_info` y `account_info` del Python de Windows (un script de solo lectura equivalente a
      `exploracion/mt5_probe.py`); las sesiones se leen con `parse_sessions` y dan abierto ahora y cerrado el sábado
      salvo BTCUSD. La edad medida desde WSL dio 22 s porque **el reloj de Windows está ~17 s atrasado** respecto de WSL
      y del servidor del broker (`read_windows_utc`: Windows 15:42:44, WSL 15:43:01); contra el reloj de Windows, el
      estado tenía ~6 s. Hasta sincronizar el reloj de Windows, el desfase de más de 5 s daría `stale_data` en cada
      envío (lado seguro). Las sesiones del broker terminan en 23:59 (los segundos se truncan: el último minuto cuenta
      como cerrado). SUITE: `2157 passed, 3 skipped, 511 warnings in 109.36s`; `.data/` no existe antes ni después.
      **Después de que el usuario sincronizó el reloj de Windows (2026-11-02):** desfase WSL − Windows de −0.8 s en tres
      lecturas, y `python -m tools.execution_channel status` da el estado con 8 s de edad.
- [x] T61. 🖐 Pedidos y respuestas: velas de 1 minuto y transacciones. (RF-38)
      Hecho cuando: un pedido desde WSL devuelve las velas de la última hora de XAUUSD y coinciden con
      `copy_rates_range`.
      **Hecho 2026-11-02:** `mt5/include/BlastMaster/Requests.mqh`: cada segundo el programa responde los pedidos de
      `requests/` en `responses/` (escritura atómica, con `request_id`, `kind`, `status`, `count`): `candles_1m` con
      `CopyRates` de 1 minuto entre dos horas UTC (pasadas a hora del servidor con el desfase en vivo y de vuelta a UTC;
      tope de 5000 velas) y `deals` con el historial de la cuenta desde una hora UTC (ticket, hora, tipo, entrada,
      símbolo, volumen, precio, resultado, comisión, swap, cargo, número mágico, posición, motivo y comentario en
      ASCII). Un pedido que no se puede leer no se responde (blast_master espera su tiempo máximo: lado seguro).
      `tests/test_mql5_constants.py` compara la versión, los nombres de archivos y carpetas y los tipos de pedido con
      `tools/execution_channel.py`. Prueba en vivo el 2026-11-02 desde WSL con `FileChannel.request_candles` y
      `request_deals`: 61 velas de la última hora de XAUUSD en 1.1 s, y las 60 cerradas iguales a `copy_rates_from_pos`
      del Python de Windows (0 diferencias, 0 faltantes); 6 transacciones de 30 días en 1.1 s, las 6 iguales en volumen,
      precio, resultado, número mágico y hora; las carpetas de pedidos y respuestas quedan vacías. Límite conocido: la
      hora del servidor se pasa a UTC con el desfase de hoy, así que una transacción anterior al último cambio de
      horario (las del 05-10 y el 21-10, con el servidor en UTC+3) sale 1 h tarde en UTC. No afecta los topes (la semana
      empieza después del cambio) ni la conciliación (no compara horas). SUITE: `2157 passed, 3 skipped, 511 warnings in
      109.36s`; `.data/` no existe antes ni después.
- [x] T62. 🖐 Lectura de órdenes con suma de verificación y versión, y la lista de verificaciones de RF-28, sin
      colocar. (RF-6, RF-27, RF-28, RF-53)
      Hecho cuando: en el probador, una orden válida pasa todas las verificaciones; una vencida, una con la bandera,
      una procesada y una de otra cuenta se rechazan con su motivo.
      **Hecho 2026-11-02:** `mt5/include/BlastMaster/Checks.mqh` y `Orders.mqh`: cada segundo el programa lee
      `instructions/` en orden de plan, valida versión y suma de verificación, y aplica las verificaciones de RF-28 en
      el orden de plan §2.4 (vencida, apagado de emergencia, cuenta, precio, mercado, spread, exposición, volumen,
      margen, contrato, ya procesada, nivel tocado, riesgo sobre el tope). Una orden rechazada deja `not_placed` con
      motivo y detalle y se borra; una que pasa todo se mueve a `processing/` antes de cualquier colocación y, con
      `BM_PLACEMENT_ENABLED = false` hasta T63, deja `not_placed` con `placement_disabled`. Las órdenes llevan los
      límites de RF-28 (spread, exposición, tolerancia del tope, comisión, contrato, volumen mínimo y paso), agregados
      al protocolo (plan §2.4). En el probador el programa atiende las órdenes recién con el primer tick, porque el
      tiempo solo avanza con ellos. `tools/ea_scenarios.py` escribe las órdenes de prueba solo en `BlastMaster/tester/`.
      Probador del 2026-11-02, XAUUSD M1 del 28-10 al 29-10 (el período no puede tener el mismo día de inicio y fin), 1
      minuto OHLC, depósito 10 000: (1) con el precio mal leído del banco (4043; **el banco está en hora de Guatemala**,
      la vela correcta de las 01:02 del servidor es la de las 16:02 del 27-10, 4061.66) la válida salió `risk_above_cap`
      (`risk 117.50, cap 105.00`: 0.02 × 100 × 58.75 contra 1% de 10 000 + 5%), una verificación más probada; (2) con
      4062, 999000001 `placement_disabled` y marcada en `processing/`, 999000002 `instruction_expired`, 999000003
      `already_processed`, 999000004 `not_demo_account`; (3) con la bandera, 999000005 `kill_switch`. El registro del
      probador no tiene errores. SUITE: `2166 passed, 3 skipped, 511 warnings in 101.61s`; `.data/` no existe antes ni
      después.
- [x] T63. 🖐 Colocación de las dos mitades con stop y objetivo, y cierre si no quedan protegidas en 10 s. (RF-29)
      Hecho cuando: en el probador, las dos posiciones aparecen con stop y objetivo; con stop forzado a fallar, la
      posición se cierra y queda `protection_failed`.
      **Hecho 2026-11-02:** `mt5/include/BlastMaster/Trade.mqh` (nuevo): una orden que pasa las verificaciones abre las
      dos mitades a mercado, con su número mágico y con stop y objetivo adjuntos al envío (A: `tp_a`, B: `tp_b`),
      redondeados al tick; llenado IOC si el activo lo admite (RF-32). Eventos: `placed` si se llenó alguna; por mitad
      `filled` (posición, transacción, precio, volumen, comisión y el stop y objetivo que quedaron en el servidor) o
      `rejected` (código del broker). Cada segundo `BmGuardProtection` revisa las posiciones propias: a una sin stop u
      objetivo se los pone desde `processing/<plan>.txt`, y si a los `protection_timeout_s` sigue sin ellos la cierra a
      mercado y deja `protection_failed` con su mitad y su resultado (sin orden legible, la cierra ya). La orden trae
      `protection_timeout_s` (`PROTECTION_TIMEOUT_S`; el programa no tiene configuración propia), anotado en plan §2.4
      con los datos de los eventos. **En la demo la colocación y el cierre siguen apagados hasta T76**
      (`BM_DEMO_PLACEMENT_ENABLED = false`, con un test que lo exige y la nota en T76). La entrada
      `InpTesterNoProtection` (solo en el probador) envía sin stop ni objetivo y no los repone. Programa 1.05, 0 errores
      y 0 avisos. Probador del 2026-11-02, XAUUSD M1 del 28-10 al 29-10, orden 999000011 (compra 0.01 + 0.01, stop 4022,
      objetivos 4102 / 4162): (1) con la entrada apagada, a las 01:02 las dos mitades a 4061.75 con `sl=4022.00` y
      `tp=4102.00` / `4162.00`, igual en el registro del probador (`market buy 0.01 XAUUSD sl: 4022.00 tp: 4102.00`);
      cerradas por fin de la prueba a 4067.14 (saldo 10 010.78); (2) con la entrada encendida, las dos a 4061.75 con
      `sl=0.00 tp=0.00` y, a las 01:02:10, cerradas a 4061.66 con `protection_failed` por mitad (`no stop and target
      after 10 s`, resultado −0.09 cada una; saldo 9 999.82). SUITE: `2170 passed, 3 skipped, 511 warnings in 118.86s`;
      `.data/` no existe antes ni después.
- [x] T64. 🖐 Gestión de la mitad B: stop a la entrada o `breakeven_missed`. (RF-30)
      Hecho cuando: en el probador, un caso con el precio del lado bueno mueve el stop y uno con el precio pasado de la
      entrada cierra la mitad B.
      **Hecho 2026-11-02:** `BmManageHalfB` (`mt5/include/BlastMaster/Trade.mqh`): cada segundo, para cada mitad B
      propia cuya mitad A se cerró por su objetivo (la busca en el historial por la posición de su transacción de
      entrada, con motivo `DEAL_REASON_TP`): si el stop ya está en la entrada o mejor, nada; si el precio de salida de B
      está del lado bueno, mueve el stop a la entrada (`sl_to_entry`, con el nuevo `sl` y el precio); si no, cierra B a
      mercado (`breakeven_missed`, con el resultado). Un stop rechazado se reintenta cada segundo y B se cierra solo si
      el precio cruza la entrada. `BmCloseWithEvent` es ahora el cierre con evento de `protection_failed` y
      `breakeven_missed`. La entrada `InpTesterBreakevenDelayS` (solo en el probador) espera esos segundos desde el
      cierre de A, porque en el probador el precio nunca está pasado de la entrada en el segundo en que A se cierra.
      Datos de los eventos en plan §2.4. Programa 1.06, 0 errores y 0 avisos. Probador del 2026-11-02, XAUUSD M1 del
      28-10 al 29-10, orden 999000021 (compra 0.01 + 0.01 a 4061.75, stop 4022, objetivos 4062.10 / 4162): (1) sin
      espera, A cerró en 4062.10 a las 01:02:40 y en ese segundo el stop de B pasó a 4061.75 con el precio en 4062.19
      (`position modified ... sl: 4061.75`); B cerró en la entrada a las 01:03:40 (saldo 10 000.35); (2) con 180 s, B se
      cerró a las 01:05:40 en 4060.54 con `breakeven_missed` (`price 4060.54 already past the entry 4061.75`, −1.21;
      saldo 9 999.14). Lección: tras recompilar, la pestaña Inputs del probador no muestra una entrada nueva hasta
      volver a elegir el experto (la primera corrida con espera arrancó sin ella). SUITE: `2171 passed, 3 skipped, 511
      warnings in 154.67s`; `.data/` no existe antes ni después.
- [x] T65. 🖐 Mitad sola y reinicio: reconstrucción desde posiciones, transacciones y eventos; revisión de velas desde
      el último latido; sin cierre por fin de semana. (RF-34, RF-36, RF-39)
      Hecho cuando: en el probador, reiniciar el programa con una operación abierta no duplica nada y retoma la
      gestión.
      **Hecho 2026-11-03:** `BmManageHalfB` (`mt5/include/BlastMaster/Trade.mqh`) gestiona la mitad B también cuando la
      A nunca entró (`BmHalfAState`: nunca entró, abierta, cerrada por objetivo, cerrada de otro modo, desde el
      historial): al llegar el precio a una unidad de ganancia (`BmReachedOneUnit`: precio actual y velas de 1 minuto
      desde el minuto siguiente al llenado; en una venta, el mínimo más el spread de la vela) aplica RF-30.
      `sl_to_entry` lleva `trigger` (`first_target` o `one_unit` con la hora). El programa no guarda nada en memoria:
      cada vuelta lee posiciones e historial, y toda acción revisa antes el estado, así que un reinicio retoma sin
      repetir nada; por eso mirar las velas desde el llenado reemplaza a `last_alive_utc` (plan §3.7 anotado). La mitad
      A sola ya cierra en su objetivo (adjunto desde T63) y `incomplete` lo marca blast_master (T30). RF-39: ningún
      código cierra por fin de semana o cierre diario. Entradas del probador agrupadas en "Solo probador":
      `InpTesterOnlyHalfB` (A no se envía y queda `rejected`) y `InpTesterDownFrom` / `InpTesterDownMinutes` (el
      programa no hace nada en ese rato, ni estado ni gestión). Programa 1.07, 0 errores y 0 avisos. Probador del
      2026-11-03, XAUUSD M1 del 28-10 al 29-10, orden 999000031 (compra 0.01 + 0.01 a 4061.75, stop 4055.75, una unidad
      = 4067.75), con la mitad A sin enviar: (1) sin caída, a las 03:08:40 con el precio en 4068.35 el stop de B pasó a
      4061.75 (`one_unit`), y B cerró en la entrada a las 03:26:40; (2) caído de 03:00 a 03:20, al volver (`1 own
      positions, rebuilt from the account`) a las 03:20:00 movió el stop una sola vez, con el precio en 4063.70 y
      `trigger=one_unit at 2026-10-28T03:08:00` (la vela en que llegó mientras estaba caído); sin repetir la colocación
      (la orden quedó en `processing/`) ni ningún evento; B cerró en la entrada a las 03:26:40. Lección: un valor
      escrito en la pestaña Inputs se toma recién al salir de la celda (la primera corrida con caída arrancó con 0
      minutos). SUITE: `2172 passed, 3 skipped, 511 warnings in 116.90s`; `.data/` no existe antes ni después.
- [x] T66. 🖐 Eventos: deslizamiento, llenado parcial, rechazo, stop, objetivo final, intervención manual y cierre
      forzado por el broker. (RF-31, RF-32, RF-33, RF-37, RF-43)
      Hecho cuando:
      - en el probador, estos casos dejan su evento y la ingesta de T40 los lee: stop, objetivo final, primer
        objetivo con el stop de la mitad B movido a la entrada, `breakeven_missed`, y un rechazo forzado con un tamaño
        por encima del máximo del símbolo;
      - el deslizamiento, el llenado parcial, la intervención manual y el cierre forzado por falta de margen, que el
        probador no reproduce, quedan cubiertos por los tests con el programa simulado (T19) y, la intervención
        manual, por las pruebas a propósito de la Etapa 2 que lista el requisito 59.
      **Hecho 2026-11-03:** `mt5/include/BlastMaster/Trade.mqh` y `Events.mqh`: `BmReportCloses` anuncia cada segundo
      los cierres de posiciones propias que no hizo el programa, de los últimos 30 días del historial, una vez cada uno,
      con `uid=ea-deal-<transacción>` y la hora de la transacción: `stop` (DEAL_REASON_SL), `first_target` /
      `final_target` (TP de A / de B), `stop_out` (SO o VMARGIN) y `manual_intervention` con `action=close` (a mano u
      otro motivo); `BmReportManualChanges` deja `manual_intervention` con `action=modify` si el stop o el objetivo no
      son los que pone el programa (RF-43; nunca los deshace). Los uid fijos se releen de `events/` al arrancar
      (`BmLoggedUids`), y la ingesta descarta un uid repetido. Deslizamiento (RF-31): `filled` lleva `requested` y
      `risk`; si la A se llenó a otro precio, su objetivo se recalcula con el precio real (`tp_recalculated`); riesgo
      real sobre `risk_pct` del balance → `risk_warning`, sin cerrar. Llenado parcial (RF-32): se conserva, con
      `requested_volume`. Entrada del probador `InpTesterRejectPlan` (ese plan sale con el doble del volumen máximo).
      Datos de los eventos en plan §2.4. Programa 1.08, 0 errores y 0 avisos. Probador del 2026-11-03, XAUUSD M1 del
      28-10 al 29-10: (1) 999000041 `rejected` `TRADE_RETCODE_INVALID_VOLUME` en las dos mitades (200 lotes); 999000042
      `first_target` A (+0.35, 01:02:40), `sl_to_entry` y `stop` B en la entrada (0.00, 01:03:40); 999000043 (venta)
      `first_target` A (+0.36) y `final_target` B (+0.66) a las 01:02:20; 999000044 (venta) `stop` de las dos a las
      01:20:40 (−1.04 cada una); saldo 9 999.29; (2) con 180 s de espera, 999000042 `first_target` y `breakeven_missed`
      (−1.21). `tests/test_ea_tester_events.py` (4 tests) guarda esas líneas reales (órdenes de prueba, sin datos del
      diario) y prueba que la ingesta de T40 las lee todas (18 + 5, sin problemas; repetida, 0 nuevas), con la hora de
      la transacción, y que dan `not sent: broker_rejected`, `closed: breakeven`, `closed: target`, `closed: stop` y
      `breakeven missed: half B closed at market`, con el resultado correcto de cada mitad. Lo que el probador no
      reproduce: el deslizamiento (`test_buy_fills_at_the_ask_and_scripted_slippage`,
      `test_slippage_enters_through_the_real_prices`), el llenado parcial (nuevo
      `test_a_partial_fill_keeps_what_was_filled`: el programa simulado llena una parte, con `requested_volume`), el
      cierre forzado por falta de margen (`test_stop_out_closes_both_halves`) y la intervención manual
      (`test_manual_intervention_needs_a_reason` y la prueba de la Etapa 2 en T76). SUITE: `2178 passed, 3 skipped, 511
      warnings in 116.51s`; `.data/` no existe antes ni después.
- [x] T67. 🖐 Golden master: `tools/golden_master.py` arma el calendario histórico y compara el resultado del
      probador con la simulación. (RF-61)
      Hecho cuando: la diferencia por análisis es 0 en los análisis sin toques dentro del spread, cada caso restante
      queda listado con su explicación en `Common\Files\BlastMaster\tester\golden_comparison.csv`, y el resumen sin
      ids queda en `exploracion/golden_master_<fecha>.md`.
      **Hecho 2026-11-04:** `tools/golden_master.py`: `--schedule --symbol S --login L` lee en solo lectura los análisis
      de las cuentas reales (columnas explícitas, `mode=ro`) y el banco, y arma el plan de cada uno con
      `core/order_plan` y la entrada del banco al guardar; los que el sistema no opera quedan fuera con su motivo; las
      órdenes van a `tester/golden/<plan>.txt` (plan 998xxxxxx, con `send_at_server`). El programa (1.09), con la
      entrada `InpTesterGolden`, suelta cada orden a su hora a `instructions/` y la opera por el camino de siempre; al
      arrancar vacía `processing/`, `instructions/` y `events/` de la carpeta del probador, antes de releer lo ya
      anunciado, porque en el probador los números de transacción se repiten entre corridas (una corrida cortada del
      2026-11-03 hizo rechazar 12 órdenes como `already_processed` y saltear cierres: así se encontró). `--compare
      --symbol S --end E` simula cada análisis mitad por mitad recorriendo las velas de 1 minuto del banco con los
      mismos cuatro precios por vela que el probador en 1 minute OHLC (O, L, H, C si sube; O, H, L, C si baja; a los 0,
      20, 40 y 59 s), desde el llenado y con los niveles del servidor, y compara motivo y precio de cierre de cada
      mitad; explica los toques dentro del spread de una venta (`IN_SPREAD_MARGIN`) y las velas sin dirección; escribe
      `tester/golden_comparison.csv` y el resumen `exploracion/golden_master_2026-11-04.md` (conteos por activo y
      motivo, sin ids, fechas ni dirección). `--approve` deja `golden_master_passed` (no corrido todavía: escribe en el
      registro de control real). 13 tests en `tests/test_golden_master.py`. Probador del 2026-11-04, 1 minute OHLC,
      hasta 2026.11.04 00:00 del servidor: XAUUSD desde 2026.05.26, 41 `match` y 1 `not_placed`
      (`level_already_touched`, RF-6); BTCUSD desde 2026.07.02, 18 `match` y 1 `after_the_test` (guardado hoy); US500
      desde 2026.09.21, 16 `match` y 1 `after_the_test`; USTEC desde 2026.08.11, 8 `match`. **83 de 83 órdenes colocadas
      coinciden mitad por mitad, al centavo**, sin usar la tolerancia del spread ni ninguna explicación; veredicto:
      pasa. Las DBs reales no cambiaron (md5 antes y después). SUITE: `2191 passed, 3 skipped, 511 warnings in 121.31s`;
      `.data/` no existe antes ni después.

## M. Etapa 0 🖐

- [x] T68. 🖐 `windows_export/measure_spread.py` y `tools/spread_report.py`; medición con al menos 10 días de ticks.
      (RF-56)
      Hecho cuando: los resúmenes están en `MT5Exports\_spread\<corrida>\` y existe `exploracion/spread_<fecha>.md` con
      los percentiles 95 y 99 por activo y por hora.
      **Hecho 2026-11-04:** `windows_export/measure_spread.py` (Python de Windows, solo lectura: `copy_ticks_range`,
      `symbol_info`, `symbol_info_tick`) pide los ticks de cada activo de a un día del servidor, calcula compra − venta
      en cada tick con los dos precios y resume en Windows por hora de Guatemala (ticks, p50, p95, p99, máximo),
      contando los ticks por spread en points para que los percentiles salgan exactos (rango más cercano) sin guardar
      los ticks; la hora del servidor se pasa a Guatemala con las funciones de `export_p2_ohlc.py` (offset detectado del
      último tick, regla `us`, ticks de la hora del cambio descartados). `tools/spread_report.py` lee la última corrida
      de `MT5Exports/_spread/` y escribe `exploracion/spread_2026-11-04.md`; cuenta como días de mercado los de lunes a
      viernes con ticks, sin el primero ni el último del rango (una primera corrida de 14 días daba 13 "días con ticks"
      contando domingos y extremos, pero solo 9 completos: por eso se midieron 21). 7 tests en
      `tests/test_measure_spread.py` (MetaTrader falso). Corrida `20261104T154721` del 2026-11-04 (21 días, 43 s; 10.9 M
      ticks de XAUUSD, 27.4 M de BTCUSD, 1.5 M de US500, 4.6 M de USTEC), 14 días de mercado por activo: p95 / p99
      XAUUSD 0.12 / **0.14**, BTCUSD 7.5 / **22.5**, US500 0.5 / **0.5**, USTEC 1 / **1** (el p99 es el tope de D39 para
      el pre-registro, T71). En XAUUSD, de 14:00 a 15:59 GT (antes y en el cierre diario) el p95 y el p99 suben a 0.40:
      con el tope de 0.14, ahí no se enviaría. En BTCUSD se descartaron 11 755 ticks de la hora del cambio de horario
      del 1-11. SUITE: `2198 passed, 3 skipped, 511 warnings in 110.14s`; `.data/` no existe antes ni después.
- [x] T69. 🖐 Horarios de mercado desde las sesiones del estado, guardados en la configuración. (RF-57)
      Hecho cuando: `MARKET_HOURS` tiene los cuatro activos y el test de T22 pasa con esos valores.
      **Hecho 2026-11-04:** `python -m tools.execution_channel market-hours` (`market_hours_line`) escribe la línea
      `MARKET_HOURS` desde las sesiones que informa el programa en el estado (hora del servidor; `;` entre activos y `,`
      entre días). Con la aprobación del usuario se agregó al final del `.env` del checkout principal (2026-11-04, sin
      tocar el resto del archivo), con los horarios de la demo de ese día: XAUUSD lunes a jueves 01:02–23:59 y viernes
      hasta 23:57; BTCUSD todos los días 00:05–23:59 (viernes hasta 23:55, sábado desde 00:45); US500 01:00–23:59 y
      viernes hasta 23:55; USTEC 01:00–23:59. El programa trunca los segundos, así que el último minuto del día cuenta
      como cerrado (lado seguro). El test de T22 corre con esos valores
      (`test_the_configured_market_hours_of_the_four_symbols`, 11 casos: pausa diaria, apertura y cierre de la semana,
      sábado de BTCUSD), y el valor del `.env` es igual al del test (comprobado). Código en `ecd9647`. SUITE: `2210
      passed, 3 skipped, 511 warnings in 97.00s`; `.data/` no existe antes ni después.
- [x] T70. 🖐 Comisión por lote de la cuenta demo y si el broker acepta stop y objetivo adjuntos en una orden a
      mercado. (RF-10, RF-29)
      Hecho cuando: `COMMISSION_PER_LOT` está en el `.env` y la spec anota las dos respuestas con su fecha.
      **Hecho 2026-11-04:** Leído en solo lectura con el Python de Windows (`account_info`, `symbol_info`,
      `history_deals_get`; script en la carpeta temporal, sin funciones de órdenes). (1) **Stop y objetivo adjuntos:**
      los cuatro activos tienen `order_mode` 127 (todos los permisos, stop y objetivo incluidos), `trade_exemode` 2 (a
      mercado), `stops_level` 0 y `filling_mode` 2 (solo IOC, el que elige el programa); el probador las aceptó así en
      T63 a T67; la confirmación en el servidor es la primera orden de T76. (2) **Comisión:** las transacciones de la
      demo (BTCUSD 0.01 del 5-10, US500 2 × 0.1 del 21-10, y una de XAUUSD de 0.01 que el usuario abrió y cerró el
      2026-11-04 a las 17:58 UTC para medirla) tienen comisión 0, cargo 0 y swap 0: la demo no cobra comisión en ningún
      activo. **Decisión del usuario del 2026-11-04:** `COMMISSION_PER_LOT` por activo (`SÍMBOLO=valor; ...`, como
      `SPREAD_MAX_PRICE`); un número sin activo se rechaza; sin la del activo del análisis no se planea
      (`ExecutionConfigError`), y la Etapa 0 lista la que falte por activo. Con la aprobación del usuario se agregó al
      final del `.env` principal `COMMISSION_PER_LOT=BTCUSD=0;US500=0;USTEC=0;XAUUSD=0`. Las dos respuestas, con su
      fecha, en spec RF-10 y RF-29; plantilla en `.env.template`. SUITE: `2212 passed, 3 skipped, 511 warnings in
      107.65s`; `.data/` no existe antes ni después.
- [x] T71. 🖐 Pre-registro `docs/preregistro-ordenes-demo.md`, con los topes de spread medidos (D39), los criterios
      de D33 y la zona intermedia. (RF-55)
      Hecho cuando: aprobado por el usuario y comiteado antes de pasar a `suggest`.
      **Hecho 2026-11-04:** `docs/preregistro-ordenes-demo.md` v1.0, **aprobado por el usuario el 2026-11-04** y
      comiteado antes de la Etapa 1: alcance (demo, `REAL_ACCOUNTS`, activos verificados, sin Choppy ni retroactivos),
      reglas de ejecución (D16 a D22, D28), reglas de riesgo (1%, tolerancia 1.05%, 3 análisis, −3% / −6%, comisión 0
      por activo, spread ≤ el menor entre el 10% de la unidad y el p99 medido: XAUUSD 0.14, BTCUSD 22.5, US500 0.5,
      USTEC 1), y la fase de validación (solo Etapa 3; cuenta toda operación en la que entró al menos una mitad; las
      tres cifras de D33 definidas con `combined_result` y S4 estricto; cortes 60 / 100 / 150). **Decisiones del usuario
      del 2026-11-04:** a las 150, en el medio, no pasa; antes de los cortes se muestra todo y solo se decide en 60, 100
      y 150. SUITE: `2212 passed, 3 skipped, 511 warnings in 145.03s`; `.data/` no existe antes ni después.
- [x] T72. 🖐 Adenda en `docs/p0-reglas-opcion2.md` y `tools/p0_level_drift.py`. (RF-58)
      Hecho cuando: la adenda está aprobada y comiteada, y el reporte de deriva corre en solo lectura sobre las DBs
      reales.
      **Hecho 2026-11-04:** Adenda del 2026-11-04 en `docs/p0-reglas-opcion2.md` ("los niveles pasan a ser órdenes",
      RF-58), **aprobada por el usuario el 2026-11-04**, escrita antes de la Etapa 1: la verdad, el modelo, la
      población, los cortes, H1 a H3 y `tools/p0_prospectivo.py` no cambian; la Etapa 1 empieza con el primer
      `order_plan` de las cuentas reales y la Etapa 2 con el primer `sent`; en cada mirada ya fijada se informa además
      por período (ancla antes de la Etapa 1, Etapa 1, Etapa 2 en adelante) la cantidad y la distancia mediana a cada
      nivel. `tools/p0_level_drift.py` (solo lectura; reusa sin cambiarlos `p0_sistematico.load_analyses` y
      `p0_prospectivo.load_cases` / `hit`): por defecto solo cantidades y distancias, sin resultados; `--resultados`
      agrega O2-v1.0 en S4 estricto por período, solo para las miradas fijadas. 4 tests en
      `tests/test_p0_level_drift.py`. Corrió sobre las DBs reales en 7 s, sin cambiarlas (md5 antes y después): sin
      planes todavía, todo antes de la Etapa 1; línea de base de la distancia mediana al objetivo y al stop: XAUUSD
      0.97% / 0.93% (83 análisis), BTCUSD 1.82% / 1.68% (30), US500 0.43% / 0.54% (19), USTEC 1.06% / 1.02% (10). Con
      esto quedan el pre-registro y la adenda. **Corrección del 2026-11-04 (T73b):** la Etapa 0 todavía no está completa
      en la configuración: falta `SPREAD_MAX_PRICE` en el `.env` (los topes del pre-registro), y T32b la lista como
      faltante hasta que esté. SUITE: `2216 passed, 3 skipped, 511 warnings in 99.01s`; `.data/` no existe antes ni
      después.
- [x] T73. 🖐 Migración de las DBs reales con `python -m tools.migrate_execution_schema`, desde `WT`: ensayo sobre
      copias, backup y aprobación. (NFR-1)
      Hecho cuando: el programa tiene su test sobre DBs de prueba en `tmp_path` (SUITE en verde); el ensayo sobre
      copias de las reales sale bien; y, con tu aprobación, las cuatro DBs tienen las tablas y columnas nuevas,
      `PRAGMA integrity_check` da `ok` y el backup queda en `.data/archives/`.
      Desde R1, el programa es el único camino que agrega el esquema (`init_db(..., migrate_execution_schema=True)`);
      también migra las DBs de las sesiones de prueba de `flight_sessions.json`, que si no, no se pueden cargar.
      **Hecho 2026-11-04:** `tools/migrate_execution_schema.py` (código en `074e954`, 7 tests en
      `tests/test_migrate_execution_schema.py`): el único camino que agrega el esquema de la spec 003 a un diario que ya
      existe; migra las cuentas de `REAL_ACCOUNTS` y las DBs de `flight_sessions.json` (hoy, las mismas cuatro). Sin
      opciones lista lo pendiente; `--rehearse` migra copias consistentes (API de copia de SQLite desde solo lectura) en
      una carpeta temporal; `--apply` pide `APPLY`, respalda con `VACUUM INTO` en `.data/archives/`, migra y verifica
      (integridad, claves foráneas, tablas, triggers y columnas nuevas, filas viejas `manual`, cantidades sin cambio).
      **Ensayo del 2026-11-04** sobre copias de las cuatro DBs reales: ok en las cuatro, originales sin cambio (md5).
      Además, el código viejo del checkout principal (`feat/ctrl-j-p0-fib-bias-trades`) abrió una copia migrada y guardó
      una ejecución, que quedó `origin = manual`: `trading` sigue funcionando antes de T73b. **Migración real del
      2026-11-04 12:20, con aprobación del usuario y `trading` cerrado:** las cuatro DBs migradas y verificadas;
      comprobado aparte en solo lectura: `PRAGMA integrity_check` = ok, las tres tablas nuevas vacías, todas las
      ejecuciones `origin = manual`, y las mismas cantidades (análisis / ejecuciones / eficiencia: XAU 89 / 86 / 89,
      US500 24 / 21 / 24, BTC 32 / 30 / 32, US100 10 / 6 / 10). Respaldos:
      `.data/archives/flight_account_*.db.pre_spec003_20261104_122050`. Una segunda corrida dice `already migrated` en
      las cuatro. SUITE: `2223 passed, 3 skipped, 511 warnings in 126.14s`; `.data/` no existe antes ni después.
- [x] T73b. 🖐 Integrar la rama al checkout principal, solo después de T73 y con tu aprobación. (NFR-1)
      Hecho cuando: el checkout principal tiene la rama integrada y, al abrir `trading`, el esquema de las cuatro DBs
      no cambia (`PRAGMA table_info` igual antes y después), porque ya estaban migradas en T73.
      **Hecho 2026-11-04:** Con la aprobación del usuario, el checkout principal pasó de
      `feat/ctrl-j-p0-fib-bias-trades` (`50842e3`, contenida en `main`) a `main` (`6702ab7`). Tenía trabajo sin
      commitear de otras sesiones (14 archivos con seguimiento, 8 de ellos nuevos en el índice, y 36 sueltos); el único
      choque era `cli/ui_manager.py` (cambio local en el panel de inicio y la opción `o` de `main`, en partes
      distintas). Red de seguridad, a pedido del usuario: copia de las cuatro DBs y de `flight_sessions.json`, el
      esquema de cada DB, parches del índice y del resto, huellas de cada archivo, y un commit temporal local
      (`702363e`). Después del cambio de rama se aplicaron los dos parches sin conflictos y se comprobó: mismo `git
      status`, 13 de 14 archivos idénticos byte a byte, `cli/ui_manager.py` = `main` + el cambio local idéntico, los 36
      sueltos iguales, compila. El usuario abrió `trading` y salió: **el esquema de las cuatro DBs no cambió** (`PRAGMA
      table_info` de todas las tablas, igual antes y después), integridad ok, mismas cantidades, `order_plan` vacía, sin
      errores nuevos en `cli_errors.log`, export de velas normal. Luego, a pedido del usuario, se borró todo lo de estos
      pasos (la carpeta de seguridad y el commit temporal: `feat/ctrl-j-p0-fib-bias-trades` volvió a `50842e3`); quedan
      solo los respaldos de T73. Desde ahora `main` está abierta en el checkout principal: la rama ya no puede adelantar
      `main` con `git fetch . HEAD:main`.
- [x] T74. 🖐 Excepción de `CLAUDE.md` (§9 del documento, limitada a la cuenta demo). (RF-63)
      Hecho cuando: el usuario aprueba el texto y se comitea.
      **Hecho 2026-11-04:** **Aprobado por el usuario el 2026-11-04.** En `CLAUDE.md`: la sección "Acceso a APIs de
      broker" pasa a decir solo lectura con una única excepción nombrada, el módulo de ejecución de la spec 003, solo en
      la cuenta demo (cómo escribe blast_master al canal y quién coloca, la guarda de RF-62, las condiciones para
      enviar, la colocación apagada en la demo hasta T76, `MetaTrader5` fuera de `requirements.txt`, la cuenta real
      fuera); el párrafo del reloj de las velas sigue igual. El backup pasa a 7 artefactos (`execution.tar.gz`, T57), y
      la línea "Idea pendiente ... spec 003, sin empezar" se reemplaza por un puntero al estado de la spec.
- [x] T74b. 🖐 Demo en una sesión de prueba con el programa automático simulado: el plan calculado y mostrado sin
      envío, y la verificación de estado al abrir blast_master. (Criterios de finalización de la spec; NFR-3)
      Se puede hacer en cualquier momento antes de T75, en una copia descartable del repo con su propio `.data/`
      vacío (nunca en `WT` ni con las DBs reales), con la carpeta del canal en una carpeta temporal y el programa
      simulado de `tests/fakes/fake_ea.py` escribiendo el estado.
      Hecho cuando: el usuario vio en su terminal el panel del plan de un análisis guardado en `suggest`, con su
      motivo, y el estado al abrir con una orden simulada; lo que quiera cambiar queda anotado como tarea; la copia se
      borra.
      **Hecho 2026-11-05:** Demo con el usuario en una copia descartable del repo (`git archive` de HEAD en
      `~/blast_master_demo_t74b`), con su propio `.data/` vacío (solo el `status.json` del reloj de XAUUSD), su `.env`
      (`EXECUTION_MODE=suggest`, `AUTO_EXPORT=false`, canal, export y legacy dentro de la copia, cuenta demo ficticia
      1234544, y los valores reales de comisión, spread y horarios; sin claves de Notion ni secretos) y el programa
      simulado de `tests/fakes/fake_ea.py` escribiendo el estado de XAUUSD cada 2 s y respondiendo los pedidos. **Primer
      intento (2026-11-04):** el panel salió `no order: test_session` y el plan 1000002, porque en una instalación nueva
      `get_active_engine` crea la entrada "001" con la DB de oro, que `REAL_ACCOUNTS` tiene como "000"; y los precios
      salían con 8 decimales. **Las dos cosas, aprobadas por el usuario como cambios, quedaron arregladas en
      `4159df2`:** la clave de `active_account()` sale de `REAL_ACCOUNTS` por el archivo de la DB (sin cambios en la
      instalación del usuario; una sesión de prueba conserva su clave) y el panel muestra los valores sin los ceros de
      la DB (2 tests nuevos). **Segundo intento (2026-11-05), instalación desde cero de verdad** (sin
      `flight_sessions.json` ni activos; el usuario cargó XAUUSDT.P desde Configuration): el usuario vio el panel del
      plan con `Mode: suggest`, `no order: suggest_mode`, plan 1 de la cuenta 000, compra a 4124.27, stop 4090.00,
      objetivos 4158.54 / 4180.00, unidad 34.27, 0.02 lotes (0.01 por mitad); con `placed` y `filled` simulados, al
      volver a abrir vio antes del menú `000 XAUUSD 607b2c0a plan 1: order filled`. Simulador apagado y copia borrada.

## N. Validación

- [x] T75. Validación final: recorrido RF por RF, INV e NFR; incluye que el Efficiency Audit no cambió. (Todos;
      RF-48)
      Hecho cuando: `validation.md` da veredicto por cada RF citando su test o su evidencia, y SUITE en verde. Las
      pruebas de la Etapa 2 (RF-59) quedan pendientes de T76, así que el veredicto final de la spec se da en T76.
      **Hecho 2026-11-05:** `specs/003-ordenes-mt5/validation.md`: veredicto por cada uno de los 75 requisitos (63 RF, 8
      INV, 4 NFR) con su test o su evidencia. 74 cumplen; **RF-59 queda pendiente de T76** (las 10 pruebas de la Etapa
      2), así que el `verdict` del archivo es `pending` y el final lo da T76. Los tests se contaron solo entre los 35
      archivos de la spec 003, porque la spec 002 usa los mismos números de requisito; los sin cita se cubrieron por sus
      tareas y por contenido. **El Efficiency Audit no cambió** contra `870b640` (el commit anterior a T1):
      `cli/schemas/audit_efficiency.py`, `flow_pending_audits` y la clase `EfficiencyAudit` sin cambios; tampoco
      `core/math_engine.py`, `cli/schemas/audit_tactical.py`, `core/edge_analysis.py` ni `requirements.txt`; lo demás de
      los archivos compartidos solo agrega. SUITE: `2228 passed, 3 skipped, 511 warnings in 162.49s`; `.data/` no existe
      antes ni después.
- [x] T76a. 🖐 Ningún evento del programa se pierde (A1 de la auditoría externa del 2026-11-06). (RF-37, RF-24, RF-25)
      Un evento que no se pudo escribir se reintenta cada segundo (cola en memoria); las entradas y los cierres del
      programa llevan el identificador fijo `ea-deal-<transacción>` y la hora de su transacción, y el programa vuelve a
      anunciar los que falten, también los de motivo `expert`, después de un reinicio; `placed`, `rejected` y
      `sl_to_entry` llevan también un identificador fijo. Un `filled` cuya transacción todavía no está en el historial
      se espera, no sale sin precio.
      Hecho cuando: en el probador, con fallas de escritura simuladas, todos los eventos llegan una sola vez, y un
      evento anunciado dos veces entra una sola vez en blast_master.
      **Hecho 2026-11-27:** Código en `Events.mqh` y `Trade.mqh` (versión 1.11). Probador del 2026-11-27, XAUUSD, orden
      de T64, dos corridas. (1) Con "las primeras N escrituras fallan" = 6: los 6 eventos (`placed`, `filled` A y B,
      `sl_to_entry`, `first_target` de A, `stop` de B) llegaron una vez cada uno, sin uid repetido; los tres primeros
      fallaron, esperaron en la cola y salieron a los 2 s; `first_target` y `stop` salieron de la revisión del
      historial. Una corrida anterior con las fechas de otra prueba (se empezó el 26-05) ya había mostrado un evento
      esperando 6 s en la cola y saliendo una sola vez. (2) Con N = 6 y la cola descartada: se perdió solo `placed` (no
      sale de una transacción); `filled` A y B reaparecieron del historial con "announced again from the history", y
      `sl_to_entry`, `first_target` y `stop` llegaron: 5 líneas, sin repetidos. Un evento anunciado dos veces entra una
      sola vez en blast_master (`test_a_lost_event_comes_back_with_its_fixed_id_and_enters_once`). Saldo final 20,000.35
      en las dos. Límite: `placed`, `rejected` y `sl_to_entry` no tienen respaldo en el historial. SUITE: `2236 passed, 3 skipped, 511 warnings in 118.10s`; `.data/` no existe antes ni después.
- [x] T76b. 🖐 Sin velas no hay orden: `touch_unknown` (M1). (RF-6, RF-28)
      Si `CopyRates` falla, no devuelve velas o no llega hasta ahora, el programa no coloca y deja `not_placed` con
      `touch_unknown`, en lugar de revisar solo el precio actual.
      Hecho cuando: en el probador, con las velas anuladas a propósito, la orden queda `touch_unknown`.
      **Hecho 2026-11-27:** Código en `Checks.mqh` (`BmLevelTouched` con `unknown`). Probador del 2026-11-27, orden de
      T64 con "sin velas de 1 minuto" = true: `not_placed` con `touch_unknown` y el detalle `no 1-minute candles since
      the anchor (CopyRates returned -1, error 0)`; ninguna posición, saldo 20,000.00. La línea real está en
      `tests/test_ea_tester_events.py`. SUITE: `2236 passed, 3 skipped, 511 warnings in 118.10s`; `.data/` no existe antes ni después.
- [x] T76c. 🖐 Apagado de emergencia como parámetro del programa (M2). (RF-53)
      Entrada `InpKillSwitch` que `BmCheckOrder` revisa junto con el archivo bandera; se corrige la frase de RF-53 y la
      fila de `validation.md`.
      Hecho cuando: en el probador, con la entrada encendida y sin bandera, la orden queda `kill_switch`.
      **Hecho 2026-11-27:** Entrada `InpKillSwitch` en `BlastMasterExecutor.mq5`, leída por `BmCheckOrder`
      (`g_bm_kill_switch_param`). Probador del 2026-11-27, orden de T64 con la entrada en true y **sin archivo
      bandera**: el registro avisó al arrancar y la orden quedó `not_placed` con `kill_switch` (`the program's
      InpKillSwitch input is on`); ninguna posición, saldo 20,000.00. Corregidas la frase de RF-53 en `spec.md` y la
      fila de `validation.md`. SUITE: `2236 passed, 3 skipped, 511 warnings in 118.10s`; `.data/` no existe antes ni después.
- [x] T76d. 🖐 El programa revisa duplicados por análisis, no por plan (M3). (RF-27)
      Antes de colocar, mira las órdenes ya procesadas (`processing\`) con el mismo `trade_id` y aplica la comprobación
      de posiciones y transacciones a los números mágicos de todos sus planes.
      Hecho cuando: en el probador, dos planes del mismo análisis: el segundo queda `already_processed`.
      **Hecho 2026-11-27:** Código en `Checks.mqh` (`BmPlansOfTheAnalysis`, `BmPlanAlreadyTraded` con `dir`; `trade_id`
      en `BmOrder`; escenario `t76d`). Probador del 2026-11-27, planes 999000051 y 999000052 del mismo análisis: el 51
      se colocó (`placed`, `filled` A y B) y el 52 quedó `not_placed` con `already_processed` y el detalle `open
      position with magic 310290000511 (plan 999000051 of the same analysis)`; una sola operación de dos mitades (saldo
      final 20,010.78: estas órdenes tienen el objetivo de A lejos y se cierran al terminar la prueba, como en T63).
      SUITE: `2236 passed, 3 skipped, 511 warnings in 118.10s`; `.data/` no existe antes ni después.
- [x] T76e. Un plan sin orden guarda por qué: el detalle de la regla y los niveles que vio, y `orders plans` los muestra. (RF-1, RF-49, NFR-1)
      `order_plan` solo guardaba el código del motivo. Ahora guarda también `detail` (lo que midió la regla: "spread 0.2,
      limit 0.14", "entry 7377.1, validation 7440, invalidation 7294", "from anchor ... to ...: validation ...,
      invalidation ...", la edad del estado) y `validation_price` e `invalidation_price`, los niveles que el plan juzgó:
      el análisis se puede corregir después (en `58f2092b` el registro cambió 5 horas más tarde) y sin esto no se sabe
      qué vio el plan. Tres columnas aditivas, por el shim de `init_db` (los triggers de solo-inserción no se tocan);
      los planes anteriores las tienen nulas. `python cli/main.py orders plans [--last N] [--rejected]` los lista, solo
      lectura; `--rejected` deja fuera los `suggest_mode`, que son planes válidos.
      Hecho cuando: cada motivo con detalle (spread, niveles que se contradicen, nivel ya tocado, estado viejo) lo deja
      en la fila, los planes que salen y los Choppy guardan los niveles, y el `ALTER TABLE` real corre sobre una copia de
      una DB real sin perder filas ni los triggers.
      **Hecho 2026-11-29:** `tests/test_order_plan_rejection_detail.py` (7), `test_orders_commands.py` (2 nuevos).
      El `ALTER TABLE` se probó sobre una copia de `flight_account_000_us500.db` (10 filas, `integrity_check ok`, los dos
      triggers siguen, el UPDATE sigue bloqueado); las DBs reales no se tocaron: se migran cuando el CLI las abre.
- [x] T76f. El Mark Price de un análisis nuevo es el precio vivo de MetaTrader al guardar; ya no se tipea. (spec 002 RF-13c, RF-13d; RF-62)
      Antes el operador tipeaba el Mark Price a mitad del wizard. Desde ahora, al guardar un análisis que no es
      retroactivo, `capture_live_mark_price` lee el último estado del programa automático (solo lectura, el mismo
      canal) y toma el **precio de venta (bid)**, que es el de las velas del banco; `mark_price_time` es la hora de ese
      estado, no la de un tipeo. El estado tiene que ser reciente (`DATA_MAX_AGE_S`, 60 s): si no lo es, o no hay canal,
      programa, símbolo o precio, el análisis se guarda sin Mark Price (ya era opcional), se avisa por qué y se puede
      agregar después desde el menú de reparación. Un retroactivo, o un clon con hora tipeada, sigue tipeándolo: no hay
      precio vivo del pasado. El Mark Price no entra en ninguna regla del envío (el plan usa el precio vivo y los niveles
      del análisis): esto no cambia ninguna regla ni cifra del pre-registro.
      Hecho cuando: un análisis nuevo guarda el bid del estado con la hora del estado y no pregunta el Mark Price; con el
      estado viejo, sin canal o sin símbolo se guarda sin él y avisa; un retroactivo sigue tipeándolo; ningún test lee el
      canal real del `.env`.
      **Hecho 2026-11-29:** `read_live_mark_price` en `tools/execution_engine.py`, `capture_live_mark_price` en
      `cli/main.py`. `tests/test_live_mark_price.py` (11); `tests/test_analysis_times.py` y `test_auto_export.py`
      adaptados (un texto menos en el wizard); `tests/conftest.py` deja la cuenta del broker sin canal en todos los
      tests. SUITE: `2257 passed, 3 skipped`; `.data/` no existe antes ni después.
- [ ] T76. 🖐 Las 10 pruebas a propósito de la Etapa 2, en la cuenta demo y con el usuario presente (RF-59; criterios
      de finalización de la spec): apagado de emergencia, reinicio de MetaTrader con una operación abierta, orden
      duplicada, rechazo del broker, mitad sola, `breakeven_missed`, posición ajena en la cuenta, cambio de cuenta en
      MetaTrader, una segunda copia del programa y una intervención manual sobre una posición del programa. Es la única
      tarea con órdenes en la demo: se hace en la Etapa 2, con el sistema terminado (D3), en el modo `confirm`, y cada
      orden la confirma el usuario en ese momento (NFR-3). Es lo último antes de cerrar la spec. Antes de la primera
      prueba enciende la colocación en la demo: `BM_DEMO_PLACEMENT_ENABLED = true` en
      `mt5/include/BlastMaster/Trade.mqh` y el test `test_the_program_does_not_place_on_the_demo_before_t76`, que lo
      impide hasta entonces (T63).
      Hecho cuando: las 10 están anotadas con `orders record-test` (`orders stage` las muestra hechas), cada una con su
      evidencia en `validation.md`, y `validation.md` tiene su veredicto final.
      **Avance 2026-11-27 (T76 sigue abierta):** primer paso hecho en código: `BM_DEMO_PLACEMENT_ENABLED = true`, el test
      cambiado a `test_the_program_places_on_the_demo_since_t76`, versión del programa 1.12 (para distinguirla de la 1.11
      en el gráfico). SUITE: `2236 passed, 3 skipped, 511 warnings in 107.79s`; `.data/` no existe antes ni después.
      **Nada desplegado ni enviado:** falta `python -m tools.ea_deploy` y volver a arrastrar el programa (con el usuario),
      `EXECUTION_MODE=confirm` en el `.env` (lo cambia el usuario) y las órdenes, cada una confirmada por el usuario.
      Con `suggest` el programa 1.12 no coloca nada aunque la constante esté encendida (no recibe órdenes).
      **2026-11-30:** programa 1.12 en el gráfico de la demo y `EXECUTION_MODE=confirm`. Primera orden real: plan 1000012
      (US500, compra, 2×1.3 lotes, 0.96% de riesgo), enviada y llenada sin deslizamiento. **Prueba 1 de 10 hecha:
      `kill_switch`** (evidencia en `validation.md`, anotada con `orders record-test`). `orders stage`: órdenes
      conciliadas 0/30, pruebas 1/10. Faltan 9 pruebas y las 30 órdenes.
      **Las 10 pruebas a propósito quedaron hechas el 2026-12-04** (`breakeven_missed` por decisión explícita del
      usuario, sin reproducir el caso exacto en vivo tras 8 intentos — detalle y motivo en `validation.md`; las otras
      9, con su evidencia real). `orders stage` ya no tiene ninguna pendiente en esa lista. **Sigue faltando** el otro
      criterio de la Etapa 2: 30 órdenes conciliadas sin diferencias (hoy 2/30) — eso llega solo, con cada análisis
      real de los próximos días. Cuando llegue a 30, falta el veredicto final de `validation.md` para cerrar T76 y la
      spec.
      **Bug real encontrado y arreglado el 2026-12-04, al investigar por qué el conteo no subía de 2/30:** el plan
      2000012 (BTCUSD real) quedó `unreconciled` para siempre. Causa: su mitad B se cerró a mano en la terminal
      (2026-11-30); esa transacción de salida queda con `magic=0` (mismo hallazgo que `BmReportCloses` en
      `Trade.mqh`, T76, pero del lado de Python) — `core/execution_results.py:reconcile()` buscaba las transacciones
      de cada mitad solo por su número mágico, así que nunca encontraba la salida de esa mitad y la dejaba `missing`
      para siempre. Arreglado: ahora también cuenta una transacción que comparta la posición (`position_id`) de la
      entrada de esa mitad, aunque su propio magic sea otro. 4 tests nuevos en `tests/test_execution_results.py`
      (el caso real, uno que confirma que el magic 0 de otra posición no cuela, y compatibilidad sin `position_id`);
      `tests/test_execution_reconcile.py` ganó el campo en su `Deal` de prueba. Suite completa: `2265 passed,
      3 skipped, 161.83s`. Pendiente: correr `orders status` otra vez con MetaTrader abierto para confirmar que
      `2000012` concilia de verdad con el arreglo.
      **Confirmado el 2026-12-07:** con MetaTrader abierto, `orders status` conciliò `2000012` (fila `demo_auto`,
      +0.71R) y el conteo subió de 2/30 a 6/30 — liberó otras operaciones reales que estaban en la misma situación.
      **Plan de las 9 pruebas que faltan (propuesto 2026-11-30, orden y cómo se provoca cada una):**
      - *Sin código nuevo, con MetaTrader y el usuario:* (1) `second_program_copy`: arrastrar otra copia a otro gráfico;
        esperado `did not start: another copy is already running ... error 5004` y la copia original sigue (ya se vio sin
        querer el 2026-11-27 12:47). (2) `foreign_position`: abrir a mano una posición mínima (número mágico 0) y reiniciar el
        programa; esperado `N others left alone` en el arranque y ninguna acción sobre ella. (3) `account_change`: entrar en
        MetaTrader a OTRA cuenta demo (nunca una real) y volver; esperado: el programa se detiene o no actúa y blast_master
        no envía; al volver a 53056544 se vuelve a arrastrar. (4) `mt5_restart_with_open_trade`: con una operación propia
        abierta (hoy, plan 1000012 de US500), cerrar y reabrir MetaTrader; esperado: `own positions, rebuilt from the
        account`, sin eventos repetidos (mismos `ea-deal-*`) ni colocación nueva. (5) `manual_intervention`, después de
        la 4: cerrar a mano una mitad propia; esperado: evento de cierre manual y, al abrir blast_master, el motivo
        obligatorio (RF-43), sin bloquear nada.
      - *Necesitan órdenes escritas a mano en el canal de la demo (herramienta nueva, cada orden con confirmación del
        usuario; hay que ampliar `WRITERS` en `tests/test_broker_write_guard.py`, a la vista y con aprobación):*
        (6) `duplicate_order`: un segundo plan con el `trade_id` de una operación ya colocada; esperado `already_processed`.
        (7) `broker_rejection`: volumen que el broker rechace (como el `INVALID_VOLUME` del probador); esperado `rejected`
        en las dos mitades y `not sent: broker_rejected`. (8) `single_half`: una sola mitad entra (la otra rechazada o
        sin enviar); esperado `incomplete` y la mitad sola con su objetivo (RF-34). (9) `breakeven_missed`: XAUUSD 0.01 con
        el primer objetivo a ~0.10 de la entrada; la A cierra en su objetivo y el precio ya pasó la entrada: esperado la
        B cerrada a mercado y `breakeven_missed` (RF-30). Antes de escribir la herramienta se define con el usuario el
        método exacto de (7) y (8).
      **Diseño escrito el 2026-11-30 en `specs/003-ordenes-mt5/diseno-ordenes-t76.md`, aprobado por el usuario el
      2026-12-01.** Las entradas del probador (`InpTesterRejectPlan`, `InpTesterOnlyHalfB`, `InpTesterBreakevenDelayS`)
      no sirven en la demo: el programa las ignora fuera del probador. Módulo nuevo `tools/demo_t76_orders.py` (no se
      amplía `ea_scenarios.py`, que tiene el invariante de escribir solo en la carpeta del probador) y `WRITERS` de
      `tests/test_broker_write_guard.py` con un nombre más. `broker_rejection` y `single_half` con el stop o `tp_b`
      del lado equivocado (el programa no revisa los lados: lo rechaza el broker), que es la limitación honesta del
      método; `breakeven_missed` con el programa fuera del gráfico mientras el precio vuelve. **Refinado al escribir
      el código:** `duplicate_order` no reescribe el plan real tal cual (riesgo de choque con el archivo que ya está en
      `processing/`) — escribe un plan nuevo, reservado (998000001), con el mismo `trade_id` que el plan real ya
      colocado; es el mismo mecanismo que ya probó T76d en el probador (dos planes, un análisis), así que no es un
      método nuevo sin verificar. Pendiente de decisión del usuario: qué hacer con los avisos de `ingest_events` por
      los planes reservados `998……` (el comando `cleanup` del módulo los archiva con backup, o se puede convivir con
      el aviso en cada apertura).
      **Escrita 2026-12-01: `tools/demo_t76_orders.py` + `tests/test_demo_t76_orders.py` (20 tests) + `WRITERS` de
      `tests/test_broker_write_guard.py` con el nombre nuevo.** Cada escenario usa el volumen mínimo real del activo
      (`config/contract_specs.py`), toma el estado/config en vivo igual que `send_plan` (sin copiar la fórmula), y
      pasa por las guardas del diseño (cuenta demo, estado fresco ≤60s, mercado abierto, sin posición sintética ya
      abierta) antes de mostrar la orden; sin `--apply` solo la muestra, con `--apply` pide escribir `APPLY`.
      `duplicate_order` recibe `--trade-id`/`--symbol`/`--side` del plan real a duplicar, por la terminal (no
      hardcodeado). Subcomandos `status` y `cleanup` (archiva, con backup, las líneas 998…… del log de eventos de
      hoy). Suite completa: `2256 passed, 3 skipped, 511 warnings in 117.43s`; `.data/` no existe antes ni después.
      Aún sin usar contra la demo real: siguen las 4 pruebas.
      **Hallazgo del 2026-11-30 en la prueba `manual_intervention` (programa 1.12):** al cerrar a mano la mitad B de BTC
      (posición 2132583688, 17:42:30 UTC), el programa no anunció ningún evento. Causa: la transacción de cierre hecha en la
      terminal queda con `DEAL_MAGIC = 0` (se confirmó con el historial: `magic 0, reason client`), y `BmReportCloses`
      descartaba toda transacción cuyo número mágico no fuera propio; el probador no lo vio porque no cierra "a mano". Arreglo
      (versión 1.13): `BmReportCloses` toma el número mágico de la transacción de entrada de la misma posición. Compilado
      sin errores ni advertencias; suite `2236 passed, 3 skipped, 511 warnings in 128.00s`. Falta ponerla en el gráfico
      (con ella, el cierre de hoy se anuncia desde el historial, `ea-deal-1716121603`) y anotar la prueba.

## O. Pantallas de órdenes en la terminal (rediseño UX, 2026-12-13)

Pedido del usuario del 2026-12-13: el panel de apertura, la pregunta de intervención manual y el cuadro del plan se
leen desordenados y sin contexto. Las propuestas, con la explicación de cada pantalla de hoy, las alternativas y los
diagramas finales, están en `propuesta-ux-salidas-terminal.md` (en esta carpeta). El prompt para arrancar la
implementación en otra sesión, en `prompt-arranque-ux.md`. **Elegidas por el usuario:** 1A con el
encabezado de 1B (§6.1), 2A (§6.2) y 3B con el caso TP1 = TP2 (§6.3).

- **Solo presentación.** No cambian el cálculo del plan (`core/order_plan.py`), las reglas de envío, los estados de
  RF-40, el programa de MetaTrader (`mt5/`), el esquema de las DBs ni `core/math_engine.py`. **Sin cambio de
  `spec.md`:** RF-40 (una línea por plan), RF-41, RF-42 y RF-43 (motivo obligatorio que nunca bloquea) se cumplen tal
  como están. INV-4: ninguna pantalla muestra el P0 sistemático ni los registros en paralelo; el bias y el edge que se
  muestran son los del análisis (`market_bias`, `calc_edge`).
- **Requisito previo cumplido el 2026-12-13:** las ramas pendientes (`claude/spec-003-t76-continuation-fe1f7f` y
  `8147f73`), que tocan `cli/main.py` y esta zona, ya están en `main`. No espera a las 30 órdenes conciliadas de T76.
  No es criterio de finalización de la spec: la 003 puede cerrarse con T76 y esta sección seguir abierta.
- **IDs `U1` a `U9`**, aparte de la numeración `T`: así no se confunden con las tareas que cierran la spec (T76 es la
  última) ni con las que agreguen las ramas pendientes.
- **SUITE:** la misma de arriba, en el worktree donde se implemente (sin `.data/` ni `.env` reales). Ninguna tarea
  corre el CLI en el worktree; las pantallas se miran con `U7`.

- [x] U1. 🖐 Decisiones abiertas de la propuesta (§5), antes de escribir código.
      - **D1:** los 55 avisos de los planes `998…` de T76: archivarlos (`U8`) o convivir con ellos, resumidos a una
        línea por `U2`.
      - **D4:** el motivo de una intervención manual: texto (motivo elegido + nota en `reason`, sin esquema nuevo) o
        además una categoría consultable (campo aditivo del `payload`).
      - **D5:** idioma de las tres pantallas (inglés como el resto del CLI, o español).
      - **D7:** reintentar desde la pantalla un plan que sale con motivo al guardar en modo `confirm`. Es un cambio de
        comportamiento, no de presentación: si se aprueba, va con su propio RF en `spec.md` y su tarea, fuera de esta
        sección.
      Hecho cuando: las cuatro decisiones quedan escritas aquí, con su fecha.
      **Hecho 2026-12-13 (decisiones del usuario, con la herramienta de preguntas):**
      - **D1 = archivar.** `U8` se hace, con el candado del canal, respaldo previo en `.data/archives/` y la
        aprobación del usuario en ese momento. Mientras tanto, el panel de `U3` los resume a una línea.
        **Cambiado el 2026-12-13 a "convivir, ocultos en el panel"** (decisión del usuario, después del hallazgo de
        `U8`: archivarlos ahora no sirve, porque el programa los vuelve a anunciar al arrancar). Ver `U8`.
      - **D4 = texto:** el motivo elegido y la nota van en el `reason` del evento `manual_reason` de hoy
        (`"Took profit before TP1 — rechazo en 4088"`). Sin campo nuevo en el `payload` ni cambio de esquema.
      - **D5 = inglés**, como el resto del CLI.
      - **D7 = sí, aparte.** Reintentar desde la pantalla un plan que sale con motivo al guardar en modo `confirm`
        queda aprobado como cambio de comportamiento: va con su propio RF en `spec.md` y su tarea, fuera de esta
        sección, en otro cambio (todavía sin escribir). La variante 4 de `U7` sale sin "Retry".
- [x] U2. Datos de la pantalla de apertura. (RF-40, RF-41, RF-42)
      `OpeningReport` gana una fila estructurada por plan: cuenta, activo, dirección, short-id, número de plan, estado,
      entrada, stop, TP1, TP2, hora del guardado o del evento que la puso en ese estado, y el resultado de cada mitad
      cerrada (campo `profit` de su evento de cierre). Cada fila sabe si es urgente (§6.1, regla 2). Los `problems` se
      agrupan por causa con su total (por ejemplo, todos los `plan 998… is not in account 998`). `lines` se queda
      igual, para no romper a quien lo lee.
      Hecho cuando: tests de `opening_check` con una fila de cada sección (urgente, abierta, no enviada, cerrada sin
      conciliar), con el programa fuera de línea (las abiertas pasan a urgentes), y con `problems` de dos causas
      agrupados; SUITE en verde.
      **Hecho 2026-12-13:** `tools/execution_engine.py`: `PlanRow` (una fila por análisis, con `section`
      `needs_you`/`open`/`not_sent`/`closed`, `urgent`, `since_gt` — la intervención, el cierre, el último evento o el
      guardado —, niveles, `reason` y `detail` del `not sent`, mitades llenadas, `closed_profit` por mitad y las
      alertas de RF-41), armada en `opening_check` junto a cada línea (`_plan_row`, `_section_of`, `_attach_alerts`).
      `OpeningReport` gana `rows`, `section(name)` con el orden de la regla 4, el encabezado (`account_login`,
      `checked_at_gt`, `status_age_s`, `kill_switch`, `day_pct`/`week_pct` y sus topes), `urgent_count`,
      `offline_with_open` y `problem_groups` (`group_problems`: `plan 998… is not in account 998` con su total).
      `lines` queda igual. Urgentes: intervención sin motivo, `unreconciled`, `missing SL/TP` y toda fila con una
      alerta. **Fuera de línea con operaciones abiertas** es urgente como aviso (`offline_with_open`), y las filas
      siguen en OPEN como "últimos conocidos", como en el escenario A de §6.1 (que cuenta "3 need you" con 2 abiertas);
      el aviso no suma al contador. `awaiting confirmation`/`awaiting send` van en OPEN (la propuesta no los ubica).
      `tools/execution_store.py`: `read_accounts` lee también `detail`, como None si la DB todavía no tiene la columna
      (sin migrar). 9 tests nuevos en `tests/test_opening_rows.py`. SUITE: `2298 passed, 3 skipped`, sin `.data/`
      antes ni después.
- [x] U3. Panel de apertura: 1A con el encabezado de 1B. (RF-40, RF-41, RF-42; propuesta §6.1)
      `show_order_status_on_open`, `order_status_lines` y `orders_status_text` (`cli/main.py`) dibujan el encabezado
      (MetaTrader, frenos, contadores) y las secciones NEEDS YOU, OPEN, NOT SENT y CLOSED, en ese orden, sin dibujar
      las vacías. Los motivos de NOT SENT usan el texto de la tabla de §6.1, con la cifra del `detail`; los "por
      regla", en gris tenue al final. Lo técnico, en una línea al pie, y entero con `orders status --technical`.
      Escenario C (nada que mostrar): una línea, sin panel y sin Enter. Con operaciones que piden motivo, una sola
      pregunta "Answer now / Answer later" que lleva a `U5`.
      Hecho cuando: tests de los escenarios A, B y C de §6.1 (contenido y orden de las secciones, no el dibujo exacto),
      del texto de cada motivo de la tabla, de `--technical` y de que el menú aparece igual con la verificación
      vencida o fallida; actualizados `tests/test_orders_commands.py` y `tests/test_execution_engine_plan.py` donde
      comparan la línea de hoy; SUITE en verde.
      **Hecho 2026-12-13:** módulo nuevo `cli/order_screens.py`, solo presentación (recibe el `OpeningReport` y
      devuelve objetos de Rich, sin DB, canal ni configuración): `opening_screen` (título con la cuenta demo y la hora,
      encabezado de dos líneas con MetaTrader, frenos y topes y los contadores, en gris los que están en cero;
      secciones NEEDS YOU → OPEN, con "last known" fuera de línea → NOT SENT · last 24 h → CLOSED · reconciling, sin
      las vacías; lo técnico agrupado al pie), `not_sent_text` (la tabla de motivos de §6.1 con la cifra del `detail`:
      edad del estado, spread y tope, lotes que compra el riesgo contra 2 × el mínimo, % del tope; los "por regla" en
      gris al final), `technical_screen` y `render_text`. Escenario C: una línea, sin panel y sin Enter. Las columnas
      largas (WHAT, WHY, STATE, TP1 / TP2, RESULT) se parten en dos líneas si no caben; el análisis y los precios nunca
      se cortan. `cli/main.py`: `order_status_lines` se reemplazó por `order_status_screen`; `show_order_status_on_open`
      dibuja el panel y, con operaciones que piden motivo, una sola pregunta (`ask_answer_reasons_now`: "Answer now" /
      "Answer later", que no anota nada); `orders status --technical` agrega cada línea de RF-40 con su código y cada
      aviso sin agrupar. La línea de NEEDS YOU de una intervención dice por ahora "touched by hand → reason needed"
      (qué se tocó lo dice la tarjeta de `U5`). Tests: 34 nuevos en `tests/test_order_screens_opening.py` (escenarios
      A, B y C, los 26 motivos, frenos y alertas en NEEDS YOU, `--technical`, el menú con la verificación vencida o
      fallida); actualizados `tests/test_order_status_on_open.py` (+1, "Answer later") y `tests/test_orders_commands.py`
      (+1, `--technical`), que usan una consola ancha para comparar frases. `tests/test_execution_engine_plan.py` no
      cambió: compara `lines`, que sigue igual. SUITE: `2334 passed, 3 skipped`, sin `.data/` antes ni después.
- [x] U4. Datos de la tarjeta de intervención manual. (RF-43)
      Cada ítem de `needs_reason` trae, además de cuenta, análisis y plan: los eventos `manual_intervention` del plan
      (acción `close` o `modify`, mitad, precio, volumen, resultado, stop y objetivo nuevos, hora), los niveles del plan
      (entrada, stop, TP1, TP2) y del análisis `market_bias`, `calc_edge` y la hora del guardado.
      Hecho cuando: tests con un cierre de una mitad, una modificación del stop de las dos y un cierre de las dos;
      `record_manual_reason` sin cambios y sus tests en verde; SUITE en verde.
      **Hecho 2026-12-13:** `tools/execution_engine.py`: `ManualTouch` (acción, mitad, hora de Guatemala, precio,
      volumen, resultado, stop y objetivo nuevos; un stop u objetivo 0 de MetaTrader se lee como "sin"),
      `pending_touches` (las intervenciones posteriores al último `manual_reason` del plan) y `manual_card_facts`,
      que `opening_check` agrega a cada ítem de `needs_reason` junto a las claves de siempre: símbolo, dirección,
      entrada (la de llenado), stop, TP1, TP2, unidad de riesgo, lotes por mitad, tamaño del contrato, mitades
      llenadas y cerradas, si el stop de B ya está en la entrada, y del análisis `market_bias`, `calc_edge` (leídos en
      solo lectura de la DB de esa cuenta; vacíos si no se pueden leer, sin levantar) y la hora del guardado. Nada del
      P0 sistemático ni el Tier (INV-4). `record_manual_reason` sin cambios. 5 tests nuevos en
      `tests/test_manual_card_facts.py` (cierre de una mitad, stop movido en las dos, cierre de las dos, el motivo
      anotado reinicia las intervenciones, sin fila del análisis); `tests/test_order_status_on_open.py` compara ahora
      solo las claves de siempre del ítem. SUITE: `2339 passed, 3 skipped`, sin `.data/` antes ni después.
- [x] U5. Tarjeta de intervención manual (2A). (RF-43, INV-4; propuesta §6.2)
      `ask_manual_intervention_reasons` muestra una tarjeta por operación (`n of N`, la más vieja primero) con lo
      planeado contra lo hecho a mano, y la lista de motivos según la acción (cierre o modificación), con "Other (write
      it)" y "Answer later". La nota es opcional. Se guarda según la decisión D4.
      Hecho cuando: tests de las dos variantes de §6.2; "Answer later" no anota nada y la alerta sigue en la próxima
      apertura; un motivo elegido la quita; SUITE en verde.
      **Hecho 2026-12-13:** `cli/order_screens.py`: `manual_card` (título `Manual intervention · n of N`; el activo, la
      dirección, el análisis, la cuenta y, del análisis, bias, edge y hora del guardado; bajo WHAT CHANGED una fila por
      mitad con lo planeado → lo hecho a mano y la hora: un cierre con precio, lotes, resultado en USD y en R de la
      mitad; un cambio de stop con `risk ±x R` (lo que arriesga el stop nuevo menos el planeado, en R del plan, con
      signo según la dirección) y, si cambió, el objetivo; la mitad no tocada dice si sigue abierta y su stop; con las
      dos cerradas a mano, el total), `manual_reason_choices` (cierre: "Took profit before TP1", "Cut the loss before
      the stop", …; cambio: "Moved the stop to protect profit", "Widened the stop", "Moved the target", …; siempre
      "Other (write it)" y "Answer later"), `manual_reason_text` (decisión D4: `"<motivo> — <nota>"` en `reason`, sin
      esquema nuevo), `touch_summary` (la línea de NEEDS YOU del panel dice ahora "half A closed by hand" o "stop moved
      by hand", como el diagrama de §6.1) y `first_touch_gt`. `cli/main.py`: `ask_manual_intervention_reasons` muestra
      las tarjetas la más vieja primero; "Answer later", u "Other" vacío, no anota nada y la tarjeta vuelve en la
      próxima apertura (RF-43: obligatorio, nunca bloquea); la nota es opcional. `record_manual_reason` sin cambios.
      Tests: 11 nuevos en `tests/test_manual_card.py` (las dos variantes con los números de §6.2, las dos mitades
      cerradas, la lista por acción, el texto guardado, "Answer later" y un motivo elegido contra el mundo de prueba,
      "Other", el orden de las tarjetas y la línea de NEEDS YOU); `tests/test_order_status_on_open.py` actualizado a la
      lista de motivos. SUITE: `2350 passed, 3 skipped`, sin `.data/` antes ni después.
- [x] U6. Datos y escenarios del plan de orden. (RF-8, RF-9, RF-10, RF-15)
      `PlanOutcome` gana, como campos, la edad del estado de MetaTrader, el spread y su tope, los topes de exposición y
      de pérdida (hoy van en `caps` y en `detail`), y `market_bias` y `calc_edge`. Una función pura, de presentación,
      calcula los escenarios desde los campos que ya tiene: con dos objetivos, stop, solo TP1 (B en la entrada) y TP1 +
      TP2; con TP1 = TP2 (`tp_a == tp_b`, RF-9), stop y objetivo. Cada uno en USD, % del balance y R sobre el riesgo
      total. No toca `core/order_plan.py` ni `core/math_engine.py`.
      Hecho cuando: tests con los números de §3.2 y §6.3: compra de XAUUSD (−159.00 / +79.50 / +280.00), venta de
      BTCUSD con contrato 1 (−196.80 / +98.40 / +357.00), TP1 = TP2 a 0.71 R (+113.00) y a 1 R exacto (+1.00 R), y con
      comisión distinta de cero; SUITE en verde.
      **Hecho 2026-12-13:** `tools/execution_engine.py`: `PlanOutcome` gana, solo para mostrar, `market_bias`,
      `calc_edge`, `status_age_s`, `market_open`, `spread_max` (el tope que aplicó `spread_check`), `exposed` y
      `max_exposed`, `day_pct`/`week_pct` con `daily_cap_pct`/`weekly_cap_pct`, `kill_switch`, `risk_pct`,
      `contract_size` y `commission_per_lot`; se llenan en `compute_plan` donde cada valor ya se medía (las reglas y su
      orden no cambian). `SavedAnalysis` gana `calc_edge` (opcional, lo lee `load_saved_analysis`; el plan no lo usa).
      `cli/order_screens.py`: `Scenario` y `plan_scenarios` (con dos objetivos: stop, TP1 con B en la entrada y
      TP1 + TP2; con TP1 = TP2, que se deduce de `tp_a == tp_b` como en el programa: stop y objetivo), cada uno con lo
      que cierra ese nivel y el total, en USD, % del balance y R sobre el riesgo total de la orden con la comisión
      (RF-10), así el stop es siempre −1.00 R. La comisión de ida y vuelta la paga cada lote en todos los escenarios.
      No toca `core/order_plan.py` ni `core/math_engine.py`. Tests: 8 nuevos en `tests/test_plan_scenarios.py` (compra
      de XAUUSD −159.00 / +79.50 / +280.00, venta de BTCUSD −196.80 / +98.40 / +357.00, TP1 = TP2 a 0.71 R +113.00 y
      a 1 R exacto, comisión de 7 USD por lote, sin datos, y los campos que llena el motor con y sin estado);
      `test_load_saved_analysis` compara ahora con `calc_edge`. SUITE: `2358 passed, 3 skipped`, sin `.data/` antes ni
      después.
- [x] U7. Escalera de precios del plan (3B) y vista previa de las pantallas. (RF-14 a RF-18, INV-2, INV-4; propuesta
      §6.3)
      `render_order_plan` y `confirm_order_screen` dibujan la escalera: precios de mayor a menor, cada nivel con la
      mitad, los lotes y su resultado, espaciado aproximado de una fila cada 0.5 R (entre 1 y 6), la barra de estado del
      sistema y la hora de vencimiento fija. Con TP1 = TP2, una sola línea de objetivo y el aviso en amarillo (§6.3,
      variante 3). Con motivo, la versión NOT SENT (variante 4). Después de enviar, la línea "✓ Sent" con lo que cambió
      al recalcular (RF-15), incluido el paso de dos objetivos a uno o al revés. Un comando de solo lectura dibuja las
      tres pantallas con datos fijos, sin DB ni canal, para mirarlas sin abrir el CLI (por ejemplo
      `python -m tools.order_screens_preview`).
      Hecho cuando: tests de las cuatro variantes de §6.3 (niveles en el orden correcto en compra y en venta, una sola
      línea de objetivo con TP1 = TP2, el aviso, la línea "✓ Sent" con y sin cambios); la vista previa corre en el
      worktree sin crear `.data/`; actualizados `tests/test_order_plan_hook.py` y `tests/test_execution_shadow.py`;
      SUITE en verde.
      **Hecho 2026-12-13:** `cli/order_screens.py`: `plan_screen` (título `Order plan N · SÍMBOLO ▲ BUY · confirm mode`
      o `· NOT SENT`; el análisis, la cuenta, bias y edge; la escalera de mayor a menor —TP2, TP1 con "then B's stop
      moves to entry", ▶ ENTRY con "(re-priced when you confirm)", STOP— con la mitad, los lotes, lo que cierra el
      nivel y el total en USD, % y R; una fila vacía cada 0.5 R entre 1 y 6 (`gap_rows`); 1R y el riesgo contra el tope;
      la barra del sistema `system_bar` con MetaTrader, mercado, spread y tope, exposición, día, semana y apagado, en
      verde o rojo y `?` lo no medido; con TP1 = TP2 una sola línea "TP1 = TP2" y el aviso amarillo "Reward < risk" o
      "Reward = risk" a 1 R exacto; con motivo, la versión NOT SENT con el motivo en palabras, qué hacer si aplica y la
      línea gris "What it would have been", sin "Retry" (D7 va aparte); sin tamaño de contrato, la escalera sin
      montos), `expiry_line` (la hora fija del vencimiento) y `sent_line` (`✓ Sent · plan N · entry a → b · TP1 a → b ·
      lots x (unchanged)`, y `targets: 2 → 1 (TP1 = TP2 = …)` o `1 → 2`). `cli/main.py`: `render_order_plan(outcome,
      analysis, account)` dibuja la escalera; `order_plan_after_save` agrega "The analysis is saved. No order was
      sent." cuando el plan sale con motivo en `confirm`; `confirm_order_screen` muestra la hora fija en vez del reloj y
      la línea "✓ Sent" al enviar. Vista previa nueva, de solo lectura: `python -m tools.order_screens_preview
      [opening] [card] [plan] [--width N]` (`tools/order_screens_preview.py`) dibuja los escenarios A, B y C del panel
      (más uno con un freno y una alerta), las dos tarjetas y las cuatro variantes del plan con la línea "✓ Sent", con
      datos fijos y sin DB, canal ni CLI; corrida en este worktree, no creó `.data/`. Tests: 13 nuevos en
      `tests/test_order_screens_plan.py` (las cuatro variantes con el orden de los niveles en compra y en venta, el
      espaciado, TP1 = TP2 a 0.71 R y a 1 R, un plan por regla sin niveles, "✓ Sent" con y sin cambios y de 2 a 1
      objetivos y al revés, el vencimiento, y la vista previa en el proceso y como programa suelto, que no crea ni toca
      `.data/`); actualizados `tests/test_order_plan_hook.py` (la escalera en `suggest`, la versión NOT SENT, el
      vencimiento y "✓ Sent", los decimales) y `tests/test_execution_shadow.py` (INV-4 ahora con el panel dibujado
      entero y la versión NOT SENT del plan). SUITE: `2371 passed, 3 skipped`, sin `.data/` antes ni después.
- [x] U8. 🖐 Solo si D1 = archivar: ampliar `python -m tools.demo_t76_orders cleanup` (rama de continuación) para que
      acepte una fecha, y archivar con respaldo las líneas `998…` de los eventos del 2026-12-01 y del 2026-12-04 de la
      demo. Toca un archivo real de eventos: con el candado del canal, respaldo previo en `.data/archives/` y la
      aprobación del usuario en ese momento.
      Hecho cuando: test del `cleanup` con fecha; después de correrlo, `orders status --technical` ya no lista eventos
      `998…` y las demás líneas de esos archivos quedan iguales (comparadas contra el respaldo).
      **Código hecho 2026-12-13 (la corrida real, pendiente):** `cleanup --date AAAAMMDD` (repetible; sin fecha, hoy).
      El candado, elegido por el usuario: `cleanup` se niega a correr si el programa de MetaTrader está en marcha (su
      estado de hace menos de 60 s; lo escribe cada 10 s), porque mientras corre agrega líneas al archivo del día.
      6 tests nuevos en `tests/test_demo_t76_orders.py` (un día pasado sin tocar los otros, dos fechas con las demás
      líneas iguales al respaldo, la negativa con el programa vivo, la fecha mal escrita). SUITE: 2377 passed, 3 skipped.
      **Hallazgo:** al arrancar, el programa vuelve a cargar de `events\` los
      identificadores `ea-deal-…` ya anunciados (`BmLoadReported`, `Events.mqh:241`), y cada segundo anuncia las
      transacciones de los últimos 30 días que no estén en esa lista (`BmReportCloses`, `Trade.mqh:676`). De las 53
      líneas `998…` de esos dos archivos (31 del 01-12 y 22 del 04-12), 34 son `ea-deal-…`. Si se archivan antes de que
      esas transacciones salgan de la ventana de 30 días (alrededor del 2027-01-04), el próximo arranque del programa
      las vuelve a escribir en el archivo de ese día y los avisos vuelven.
      **Hecho 2026-12-13, por otro camino (decisión del usuario: no esperar al 2027-01-04, "estamos haciendo un ajuste
      de UI"):** D1 pasa a convivir. No se corre `cleanup` y no se toca ningún archivo real. El panel de apertura deja
      afuera los avisos de los planes de prueba (`RESERVED_TEST_PLAN_FIRST`…`LAST`, 998000001-998000099, ahora en
      `config/execution.py` y usados también por `tools/demo_t76_orders.py`): `OpeningReport.panel_problems` y
      `problem_groups` los excluyen; no cuentan ni en el pie ni en la línea del escenario C. `problems` sigue entero, y
      `orders status --technical` los lista todos. Tests nuevos: los avisos 998… fuera del panel y presentes para
      `--technical` (incluido el borde 998000100, que ya no es de prueba), el pie que sigue agrupando los demás avisos,
      y la línea del escenario C. Los tests de agrupar avisos pasaron a usar planes que no son de prueba. El
      `cleanup --date` de arriba queda disponible para después del 2027-01-04, si algún día se quiere limpiar el
      archivo. SUITE: 2380 passed, 3 skipped, sin `.data/`.
- [ ] U9. 🖐 Verificación del usuario en su uso real, en el checkout principal, después de integrar: las tres pantallas
      con sus datos (apertura con y sin urgencias, una intervención manual, un plan con dos objetivos y, cuando ocurra,
      uno con TP1 = TP2). Las diferencias que encuentre se anotan aquí y se corrigen antes de cerrar la sección.
      Hecho cuando: el usuario da su visto bueno a cada pantalla.

| RF / INV | Tareas de esta sección |
|---|---|
| RF-8, RF-9, RF-10 | U6 |
| RF-14 a RF-18 | U6, U7 |
| RF-40, RF-41, RF-42 | U2, U3 |
| RF-43 | U3, U4, U5 |
| INV-2, INV-4 | U3, U5, U7 |

## P. Reintento a mano en `confirm` (2026-12-14)

- [x] R1. Reintentar a mano, dentro de los 15 minutos, un plan que no salió por un motivo que se reintenta.
      (RF-19, RF-21, RF-33; D18, D21, D39)
      **Por qué:** en `confirm`, si el plan fallaba ya al guardar, el CLI solo decía "No order was sent" y no había
      forma de reintentar, aunque RF-19 y RF-21 lo permiten dentro de la ventana. El reintento solo existía si el plan
      salía bien al guardar y fallaba al confirmar (T42), y en `auto` lo hace el proceso de fondo. Caso real: análisis
      `049f5a57` de XAU, 2026-12-14 08:54, plan 24 con `stale_data` (`status age 677.9 s, clock skew -0.94 s`): el
      estado de MetaTrader tenía unos 11 minutos. El "clock skew" del detalle estaba bien.
      **Hecho:** en el motor, `manual_retry_refusal` (por qué no se puede reintentar, o `None`: solo en `confirm`,
      con plan, dentro de la ventana, con el último plan en `RETRY_ON` o con las dos mitades rechazadas por el broker),
      `replan_for_confirmation` (vuelve a calcular y guarda un plan `retry`; **no envía**, el envío sigue pasando por
      `confirm_plan`, que recalcula y revisa duplicados) y `retryable_analyses`. Ninguna está en la lista de funciones
      de envío de `tests/test_broker_write_guard.py`, porque ninguna envía. En el CLI, `retry_order_screen`, después del
      plan en `confirm`: "Retry now" / "Continue without order", con qué revisar y el vencimiento; un reintento fallido
      avisa y nunca frena el CLI (INV-2). Comando `python cli/main.py orders retry [ID]` (sin ID busca los análisis que
      se pueden reintentar; acepta los 8 caracteres de las listas) y la opción "[R]" del menú Orders.
      Tests: 20 nuevos en `tests/test_order_retry.py` (motor con el programa falso: datos viejos reintentados y
      confirmados, reintento todavía viejo, ventana cerrada, motivo final, plan esperando confirmación, sin plan y
      fuera de `confirm`, rechazo doble reintentado una vez, la lista; CLI: reintentar y confirmar, continuar sin
      orden, volver a preguntar, ventana cerrada, motivo final, reintento que falla, el gancho al guardar, `orders
      retry` sin nada, con el análisis, por ID corto fuera de la ventana, ID desconocido, y el menú).
      SUITE: 2453 passed, 3 skipped, sin `.data/`.
- [ ] R2. 🖐 Verificación del usuario en su uso real: con MetaTrader cerrado o el programa detenido, guardar un
      análisis en `confirm`, ver "Retry now", abrir MetaTrader y reintentar hasta la confirmación.

## Trazabilidad RF → Tarea

| RF | Tareas | RF | Tareas | RF | Tareas |
|---|---|---|---|---|---|
| RF-1 | T4, T34, T35, T41 | RF-22 | T3, T24, T59 | RF-43 | T40, T44, T66 |
| RF-2 | T29, T35 | RF-23 | T26, T34 | RF-44 | T33, T49 |
| RF-3 | T29, T35 | RF-24 | T27 | RF-45 | T33, T49 |
| RF-4 | T8 | RF-25 | T27, T39, T45 | RF-46 | T6, T49, T51, T52 |
| RF-5 | T8 | RF-26 | T27 | RF-47 | T48, T50 |
| RF-6 | T17, T20, T62 | RF-27 | T28, T62 | RF-48 | T75 |
| RF-7 | T15, T25 | RF-28 | T14, T62 | RF-49 | T4, T47 |
| RF-8 | T9 | RF-29 | T63, T70 | RF-50 | T5, T11, T53 |
| RF-9 | T9 | RF-30 | T64 | RF-51 | T54 |
| RF-10 | T10, T70 | RF-31 | T66 | RF-52 | T55 |
| RF-11 | T2, T10 | RF-32 | T66 | RF-53 | T18, T39, T45, T46, T62 |
| RF-12 | T24, T60 | RF-33 | T28, T37, T38, T66, R1 | RF-54 | T18, T39 |
| RF-13 | T12 | RF-34 | T65 | RF-55 | T71 |
| RF-14 | T2, T35 | RF-35 | T7, T59 | RF-56 | T68 |
| RF-15 | T36, T42 | RF-36 | T65 | RF-57 | T22, T60, T69 |
| RF-16 | T36 | RF-37 | T5, T16, T40, T66 | RF-58 | T72 |
| RF-17 | T41 | RF-38 | T15, T17, T60, T61 | RF-59 | T32, T32b, T45, T45b, T46, T76 |
| RF-18 | T36, T42 | RF-39 | T65 | RF-60 | T32, T32b |
| RF-19 | T21, T37, T38, R1 | RF-40 | T30, T43 | RF-61 | T37b, T58, T67 |
| RF-20 | T22 | RF-41 | T31, T43 | RF-62 | T3, T13, T56 |
| RF-21 | T23, T37, T38, R1 | RF-42 | T30, T43 | RF-63 | T74 |

Criterios de finalización de la spec sin un RF propio: la demo en una sesión de prueba (T74b) y las pruebas a
propósito de la Etapa 2 (T76, también en RF-59).
