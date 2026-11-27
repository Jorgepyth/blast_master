# Spec 003 — Órdenes automáticas en la cuenta demo

- **Ruta:** Estándar (F2 a F8). La constitución (`docs/constitution.md`) ya existe; F0 y F1 no corren.
- **Fecha:** 2026-10-27. Versión 3 (2026-10-28): incorpora dos revisiones externas, verificadas contra el código (19
  hallazgos de la primera y 8 de la segunda), y las decisiones D27 a D39. Incluye lo verificado en MetaTrader el 2026-10-28. **Aprobada por el usuario el
  2026-10-28.** Ajustes aprobados el mismo día tras el chequeo de consistencia (F6): una prueba más en RF-59 y el
  motivo `unsupported_version`.
- **Base:** `b422261` (documento de entrada), `33d1d32` (simulación de referencia), `4d5a6fc` (exploración del tipo de
  orden).
- **Fuentes, en orden de prioridad:**
  1. las decisiones del usuario en la entrevista de esta spec, del 2026-10-26 al 2026-10-28 (D16 a D39);
  2. las decisiones del documento de entrada (D1 a D15), que no se reabren;
  3. el documento de entrada `docs/prompts/2026-10-22-spec-003-ordenes-mt5.md` (v1.0);
  4. la exploración `specs/003-ordenes-mt5/exploracion/al_guardar.md`;
  5. las revisiones externas de las versiones 1 y 2 de esta spec (2026-10-27).
- **Idioma:** la spec está en español. Todo lo que el sistema muestra o guarda va en inglés: mensajes del CLI,
  estados, códigos de motivo y claves de configuración (constitución, principio 6).
- **Palabras que se usan en toda la spec:**
  - *precio de validación*: el objetivo del análisis (`edge_validation_price`);
  - *precio de invalidación*: el stop del análisis (`structural_invalidation`);
  - *unidad de riesgo*: la distancia entre el precio de entrada y el stop. Los resultados de las reglas se miden en
    unidades del riesgo planeado completo (una mitad sola que cierra en su primer objetivo vale +0.5);
  - *cuentas del diario*: las Flight Sessions de la lista `REAL_ACCOUNTS`, cada una con su base de datos. Hoy son
    cuatro: XAUUSDT.P, US500, BTCUSDT.P y US100;
  - *sesión de prueba*: una Flight Session que no está en `REAL_ACCOUNTS`, como las descartables que se crean para
    probar el wizard;
  - *cuenta demo*: la cuenta demo de IC Markets en MetaTrader 5, la única donde esta spec coloca órdenes;
  - *programa automático*: el Expert Advisor `BlastMasterExecutor`, que corre dentro de MetaTrader 5;
  - *mitad A* y *mitad B*: las dos posiciones de 50% en que se divide cada operación. La A cierra en el primer
    objetivo y la B en el precio de validación;
  - *ancla*: el momento en que empezó el análisis;
  - RF = requisito funcional, INV = comportamiento actual que se preserva, NFR = requisito no funcional.

## Contexto y objetivo

Hoy el operador analiza, guarda el análisis y después decide a mano si opera, cuándo y a qué precio. La exploración
de esta spec midió qué habría pasado si cada análisis con dirección se hubiera operado con reglas fijas, mandando la
orden en el momento de guardarlo (`al_guardar.md` §5; 68 análisis con dirección del 2026-05-26 al 2026-10-08, sin los
retroactivos, que el sistema nunca opera):

- **"Siempre a mercado al guardar"** da +15.6 unidades en 68 operaciones (+0.23 por operación, 71% ganadoras). La
  orden límite a mitad de camino da +13.9 en 51. La diferencia (+1.7, rango probable −6.6 a +10.2) no se distingue
  del azar.
- **En los 26 análisis que el operador operó**, el sistema hace más o menos lo mismo que él (+3.1 contra +2.2). La
  diferencia está en los **42 que no operó**: ahí el sistema suma +12.5. Lo que gana la automatización es **tomar
  todas las señales**, no ejecutar mejor cada una.
- La cifra de la §1.1 del documento de entrada (+33.6, y "real +4.5 contra reglas +11.9") colocaba la orden en el
  ancla, antes de que existieran el objetivo y el stop, e incluía retroactivos: no es alcanzable. Con los
  retroactivos y la orden al guardar daba +22.0 en 74 (`al_guardar.md` §2).
- Todo es in-sample: son los mismos análisis con los que se diseñaron las reglas.

El feature:
- calcula un plan de orden para cada análisis nuevo de las cuentas del diario, y lo registra siempre;
- según el modo, lo muestra, pide confirmación o lo envía solo;
- el programa automático coloca la orden en la cuenta demo y la gestiona hasta el cierre;
- cada vez que se abre blast_master, verifica el estado de cada orden y lo muestra en la terminal;
- la conciliación llena la parte de ejecución del Tactical Audit, marcada con su origen;
- se registran en paralelo, sin operarlas, la orden límite a mitad de camino y las señales del edge mixto y de O2.

El objetivo es juntar en la cuenta demo, sin la intervención del operador, las cerca de 100 operaciones que dicen si
las reglas funcionan fuera de muestra. La cuenta real queda para una spec futura (D24).

## Actores

- **Operador:** guarda los análisis en el CLI, confirma las órdenes en el modo con confirmación, registra el motivo
  de cualquier intervención manual, levanta la pausa semanal y usa el apagado de emergencia.
- **Sistema:** blast_master en WSL. Decide todo: si hay orden, a qué precio, de qué tamaño, y calcula los topes.
  Verifica el estado de las órdenes al abrirse. Nunca escribe en el broker.
- **Programa automático:** dentro de MetaTrader 5, en la PC del operador. Verifica, coloca, gestiona y registra; no
  analiza ni recalcula. Es el único que escribe en el broker.
- **MetaTrader 5 y el broker:** una sola instalación (`C:\Program Files\MetaTrader 5`), conectada a la cuenta demo
  (servidor `ICMarketsSC-Demo`). También es la fuente del banco de velas.

## Historias de usuario

- H1: Como operador, quiero que cada análisis con dirección se opere con las mismas reglas, para medir las reglas y
  no mi disciplina.
- H2: Como operador, quiero confirmar cada orden al principio, para comprobar que el sistema calcula bien antes de
  dejarlo solo.
- H3: Como operador, quiero topes de riesgo y un apagado de emergencia que no dependan de mi atención.
- H4: Como operador, quiero que cada vez que abro blast_master me diga en qué estado está cada orden y si alguna no
  cumple las reglas.
- H5: Como analista, quiero que la parte de ejecución del Tactical Audit se llene sola, coincida con el historial del
  broker y se distinga de mis operaciones manuales.
- H6: Como analista, quiero saber qué habría hecho cada alternativa (orden límite, edge mixto, O2) sin que eso
  influya en la operación ni en la medición del P0 sistemático.

## Decisiones

### Del documento de entrada (no se reabren)

| # | Decisión |
|---|---|
| D1 | La cuenta de IC Markets es de cobertura (hedging): cada análisis abre 2 posiciones de 50% |
| D2 | El programa automático corre en la PC del operador |
| D3 | Nada arranca hasta que la spec esté totalmente construida. La Etapa 1 es el modo sugerencia del mismo sistema |
| D4 | Riesgo máximo por operación: 1% del balance. El valor por defecto es configurable dentro de ese tope |
| D5 | Activos: los que tengan reloj verificado (hoy XAUUSD, BTCUSD, US500, USTEC), revisado antes de cada orden |
| D6 | Lote mínimo de blast_master = 2 × el mínimo del broker, para que cada mitad cumpla el mínimo |
| D7 | Máximo 3 análisis con exposición a la vez |
| D8 | Vencimiento de la orden límite: 4 horas. Desde D16, aplica solo a la orden límite registrada en paralelo |
| D9 | El 1% se calcula sobre el balance, no sobre el equity |
| D10 | Pérdida máxima diaria −3 y semanal −6. Desde D30, en porcentaje del balance |
| D11 | Spread máximo al enviar. Los valores de la §5.4 del documento no estaban medidos; desde D39, el tope sale de medir |
| D12 | Se opera con el edge manual. Se registran en paralelo el edge mixto (P0 y P2 sistemáticos con P1, P3 y P4 manuales) y O2-v1.0 |
| D13 | Análisis Choppy: sin orden |
| D14 | Toda la lógica en el sistema; el programa automático solo ejecuta y gestiona, y rearma su estado tras un reinicio |
| D15 | La regla de "acceso al broker solo lectura" cambia solo con una excepción nombrada para este módulo |

### De la entrevista (2026-10-26 y 2026-10-27)

| # | Decisión | Evidencia |
|---|---|---|
| D16 | **Entrada siempre a mercado, al guardar el análisis.** Reemplaza la Regla 1 (límite a mitad de camino) y la tabla de tipo de orden de la §4.1 y §4.2 del documento. La orden límite a mitad de camino se registra en paralelo, sin operarla. La Regla 2 (gestión) no cambia | `al_guardar.md` §2 y §5 |
| D17 | En el modo con confirmación, el operador tiene **15 minutos** desde que guarda para confirmar. Después la orden vence sin enviarse y queda registrada. Al confirmar, la entrada es el precio de mercado de ese momento; el stop y el precio de validación no cambian; el tamaño y el primer objetivo se recalculan | `al_guardar.md` §4 y §5: hasta 30 min el resultado no cambia; a la hora cae a menos de la mitad |
| D18 | Los datos de balance y precio pueden tener como máximo **1 minuto**. Si son más viejos, la orden no sale en ese momento, el operador recibe un aviso y queda registrado; se puede reintentar dentro de los 15 minutos de D17 (el modo automático reintenta solo) | — |
| D19 | Los topes de D10 usan el **día calendario de Guatemala** (00:00 a 23:59) y la **semana de lunes a domingo** en hora de Guatemala, y suman el **resultado neto de las operaciones cerradas** en el período. Las abiertas no cuentan | En la simulación nunca se habrían activado |
| D20 | Si el mercado del activo está cerrado al guardar, no hay orden ni espera a la apertura. Las posiciones abiertas siguen abiertas el fin de semana; si el lunes el precio abre más allá del stop, se registra la pérdida real | 8 de 68 operaciones simuladas, sin retroactivos, quedaron abiertas un fin de semana: 5 ganaron, 3 perdieron, total +0.1 (`al_guardar.md` §5) |
| D21 | Deslizamiento: se acepta el precio real, el primer objetivo se recalcula y se registra el riesgo real; si pasara del 1%, aviso y registro, nunca cierre automático. Llenado parcial: se conserva. Rechazo del broker: se registra el motivo y se puede reintentar dentro de los 15 minutos, revisando antes que no exista ya una operación de ese análisis | — |
| D22 | Si una mitad entra y la otra no, **no se reintenta la que falta**. La mitad sola sigue con su rol y la operación queda marcada "incompleta" | — |
| D23 | Una sola instalación de MetaTrader 5, conectada a la cuenta demo. Carpeta compartida: `C:\Users\jcifu\AppData\Roaming\MetaQuotes\Terminal\Common\Files`. Compilador: `C:\Program Files\MetaTrader 5\MetaEditor64.exe` | Verificado el 2026-10-27 |
| D24 | **Solo la cuenta demo.** Las etapas con dinero real (Etapas 3 y 4 del documento), un segundo MetaTrader y un servidor remoto quedan fuera. La cuenta real será una spec futura, después de completar los registros de la medición del P0 y el P2 sistemáticos | — |
| D25 | En la cuenta demo hay dos modos de envío: **primero con confirmación**, después **automático** | — |
| D26 | La regla de acceso al broker (D15) se aplica a la cuenta demo: el sistema nunca opera una cuenta que no sea demo | Consecuencia de D24 |
| D27 | **Cada ejecución del Tactical Audit lleva su origen**: manual o demo automática. **Las de la demo cuentan en las estadísticas, el backtest, los reportes y Notion igual que las manuales: la cuenta demo se trata como una cuenta real** | Revisión externa, hallazgo 3: hoy el diario no distingue el origen (`tools/database.py:248`) |
| D28 | **Mover el stop de la mitad B a la entrada:** si el precio ya pasó la entrada (por debajo en una compra, por encima en una venta), la mitad B se cierra a mercado; si no, se mueve el stop a la entrada. **Cada vez que se abre blast_master, lo primero es verificar el estado de cada orden contra las reglas y mostrarlo en la terminal** | Revisión externa, hallazgo 11 |
| D29 | Levantar la pausa semanal vale hasta el lunes siguiente a las 00:00 (hora de Guatemala) y se registra con un motivo | Revisión externa, hallazgo 8 |
| D30 | **Los topes se cuentan en porcentaje del balance:** −3% del balance al empezar el día y −6% del balance al empezar la semana. Los resultados de las reglas se miden en unidades de riesgo | Revisión externa, hallazgo 14 |
| D31 | **El pre-registro se comitea antes de la Etapa 1.** Para la validación cuentan solo las operaciones de la Etapa 3, y el pre-registro define qué se hace si el resultado queda entre "seguir" y "parar" | Revisión externa, hallazgo 15 |
| D32 | Para salir de la Etapa 1 (`suggest`): 10 planes seguidos de las cuentas del diario, revisados por el operador contra un cálculo a mano, sin diferencias en precios, tamaño ni motivo | — |
| D33 | Criterios de la fase de validación, a fijar en el pre-registro: seguir si el resultado por operación después de costos es de +0.15 unidades o más, el porcentaje de operaciones que ganan **y** cuya estructura confirma en 48 horas es de 45% o más, y la peor caída es menor a 10% del balance. Parar si a las 60 operaciones el resultado por operación es 0 o menos, o ese porcentaje es menor a 40%. Si a las 100 operaciones el resultado queda entre los dos, seguir hasta 150 y decidir con las mismas reglas | Propuesta de la §6 del documento |
| D34 | El modo `auto` queda bloqueado hasta cumplir los criterios de la Etapa 2 | — |
| D35 | Los análisis retroactivos y los clones con hora tipeada nunca generan orden | Su momento de guardado no es el del análisis |
| D36 | Mandan órdenes solo las Flight Sessions de `REAL_ACCOUNTS` (hoy las cuatro). Una Flight Session nueva que se quiera operar se agrega a esa lista. Las sesiones descartables para probar el wizard nunca envían | Una prueba no debe dejar operaciones en la demo, que cuentan en las estadísticas (D27) |
| D37 | Todo total en dinero (resultado, costos) se muestra también separado por origen, y Notion recibe el origen como una propiedad más. Las cifras en unidades de riesgo se combinan sin separar | Las cuentas arriesgan montos distintos: la demo 1% por operación, la cuenta de Infinox 0.01 lotes |
| D38 | El 1% se aplica al cálculo de blast_master. Si el precio se mueve entre ese cálculo y la colocación, el programa automático acepta hasta 1.05% de riesgo; por encima, no coloca | — |
| D39 | El tope fijo del spread de cada activo es el **percentil 99 de los ticks** de la cuenta demo, medido con al menos 10 días de mercado (RF-56) y fijado en el pre-registro antes de la Etapa 1. Se aplica junto con la regla del 10% de la unidad de riesgo | Ticks del 2026-10-28: típico XAUUSD 0.09, BTCUSD 5, US500 0.5, USTEC 1.0. El percentil 95 de BTCUSD (6) frenaría diferencias normales |

## Comportamiento actual (a preservar)

- **INV-1:** EL SISTEMA seguirá pidiendo, en `flow_new_analysis` y en los wizards de Efficiency y de Tactical
  manual, los mismos campos en el mismo orden que hoy. La única excepción es RF-17: en los modos `confirm` y `auto`,
  la pregunta "¿Deseas alimentar un Tactical Audit ahora para este análisis?" (`cli/main.py:3667`) se reemplaza.
- **INV-2:** EL SISTEMA guardará un análisis aunque el cálculo del plan, el canal o MetaTrader fallen. El plan
  nunca bloquea el guardado.
- **INV-3:** EL SISTEMA no cambiará `calc_edge`, el bias, las probabilidades, el tier ni los gates G1 a G7 y C1 a C8.
  Los gates de Tier D/F, emocional y de Stop Deviation siguen igual en las ejecuciones manuales.
- **INV-4:** EL SISTEMA no usará el P0 sistemático (O2) para decidir una orden, y no lo mostrará en ninguna pantalla
  nueva (§10 del documento; `docs/p0-reglas-opcion2.md` §9 y sus adendas). Los registros en paralelo del edge
  mixto y de O2 tampoco se muestran.
- **INV-5:** EL SISTEMA mantendrá la suite en verde. Referencia: 1392 passed, 3 skipped (2026-10-27, `4d5a6fc`, en
  un worktree sin `.data/`).
  - Un test existente que cambie por un RF de esta spec se ajusta en la tarea de ese RF, citándolo.
- **INV-6:** EL SISTEMA no agregará `MetaTrader5` a `requirements.txt`.
- **INV-7:** EL SISTEMA dejará las ejecuciones manuales como hoy: `flow_add_tactical_execution` y la relación de
  varias ejecuciones por análisis siguen funcionando, y las filas que existen hoy se leen como de origen manual.
- **INV-8:** EL SISTEMA no modificará ningún valor existente en las DBs reales. Los cambios de esquema son solo
  aditivos (NFR-1).

## Comportamiento nuevo

### Qué análisis generan una orden

- **RF-1:** CUANDO el operador guarde un análisis nuevo en una cuenta del diario y el modo no sea `off`, EL SISTEMA
  calculará un plan de orden y lo registrará, haya orden o no, con la hora del ancla, la del guardado y el estado de
  los topes. Si no hay orden, el registro lleva el motivo (tabla "Motivos sin orden").
- **RF-2:** SI el análisis es de una sesión de prueba, ENTONCES EL SISTEMA calculará y mostrará el plan con el motivo
  `test_session`, y nunca lo enviará (D36).
- **RF-3:** SI el análisis es retroactivo o un clon con hora tipeada, ENTONCES EL SISTEMA registrará el plan con el
  motivo `backdated` y no enviará nada (D35).
- **RF-4:** EL SISTEMA tomará la dirección del edge manual: Bullish es compra y Bearish es venta. SI el análisis es
  Choppy, ENTONCES el motivo es `choppy` (D13).
- **RF-5:** SI falta el precio de validación o el de invalidación, ENTONCES el motivo es `no_levels`. SI el precio de
  validación no está del lado de la dirección y el de invalidación del lado contrario, ENTONCES el motivo es
  `levels_contradict_direction`. En los 68 análisis de la exploración este caso no ocurrió nunca (`al_guardar.md` §5).
- **RF-6:** SI el precio tocó o pasó el precio de validación o el de invalidación en algún momento entre el ancla y el
  envío, según las velas de 1 minuto que informa el programa automático para ese intervalo, ENTONCES el motivo es
  `level_already_touched`. SI el programa automático no puede cubrir el intervalo completo, ENTONCES el motivo es
  `touch_unknown`. No se usa el banco de velas para esta decisión.
- **RF-7:** SI el activo no tiene símbolo en MetaTrader, contrato `VERIFICADO` en `config/contract_specs.py` y reloj
  verificado en el banco de velas en el momento del cálculo, ENTONCES el motivo es `symbol_not_verified` o
  `clock_not_verified` (D5).

### El plan de orden

- **RF-8:** EL SISTEMA calculará el plan así:
  - entrada: el precio de mercado del momento de enviar, al precio de compra (ask) en una compra y al de venta (bid)
    en una venta (D16, D17);
  - stop: el precio de invalidación;
  - unidad de riesgo: la distancia entre la entrada y el stop. Como la entrada es el precio de compra o de venta que
    corresponde, el spread ya queda dentro de esa distancia;
  - primer objetivo (mitad A): la entrada más una unidad de riesgo en la dirección de la operación;
  - objetivo de la mitad B: el precio de validación.
- **RF-9:** SI el primer objetivo queda más allá del precio de validación, ENTONCES EL SISTEMA pondrá las dos mitades
  con objetivo en el precio de validación, sin cierre parcial.
- **RF-10:** EL SISTEMA calculará el tamaño para que `tamaño × (unidad de riesgo × tamaño del contrato + comisión por
  lote)` no supere `riesgo × balance`, redondeado hacia abajo a un múltiplo de 2 × el paso del broker con
  aritmética decimal exacta, y lo dividirá en dos mitades iguales. El riesgo por defecto es 1% (D4, D9). La comisión
  por lote es la de ida y vuelta (apertura más cierre), por activo (`COMMISSION_PER_LOT`, decisión del usuario del
  2026-11-04). El 1% se aplica a este cálculo; el programa automático solo lo verifica, con la tolerancia de RF-28
  (D38). **Verificado el 2026-11-04 (T70):** la cuenta demo no cobra comisión en ninguno de los cuatro activos
  (transacciones de BTCUSD y US500 de octubre, y una de XAUUSD de 0.01 lotes que abrió y cerró el usuario ese día:
  comisión 0 y cargo 0 en la apertura y en el cierre); el costo va en el spread.
- **RF-11:** SI el riesgo configurado supera 1%, ENTONCES EL SISTEMA no arrancará y mostrará el error. SI el tamaño
  calculado es menor que 2 × el mínimo del broker, ENTONCES el motivo es `lot_below_minimum`; el tamaño nunca se
  redondea hacia arriba (D6).
- **RF-12:** SI el tamaño de contrato, el valor del tick, el lote mínimo, el paso o la moneda que informa el programa
  automático para la cuenta demo difieren de `config/contract_specs.py`, o la moneda de la cuenta no es USD,
  ENTONCES EL SISTEMA no enviará y registrará `contract_mismatch`. El tamaño de contrato del oro (100) salió de la
  cuenta real de Infinox (`ReportHistory-87050257`); la cuenta demo de IC Markets informa el mismo valor, y los
  demás datos de los cuatro activos también coinciden con la configuración (verificado el 2026-10-28).
- **RF-13:** EL SISTEMA reproducirá la simulación: con el mismo precio de entrada de la exploración, el plan coincide
  con "siempre a mercado al guardar" de `al_guardar.py` en todos los análisis que la simulación opera y que esta spec
  no excluye, con 0 diferencias. Los excluidos por RF-3 a RF-5 se listan con su motivo. Se verifica con un script de
  solo lectura sobre las DBs reales y con tests sobre datos de prueba.

### Modos y confirmación

- **RF-14:** EL SISTEMA tendrá un modo de envío configurable:
  - `off`: no calcula nada;
  - `suggest`: calcula, muestra y registra; nunca envía;
  - `confirm`: muestra el plan y envía solo si el operador lo confirma;
  - `auto`: envía sin preguntar.
- **RF-15:** MIENTRAS el modo sea `confirm`, CUANDO el operador confirme, EL SISTEMA recalculará la entrada, la
  unidad de riesgo, el tamaño y el primer objetivo con el precio de ese momento, sin cambiar el stop ni el precio
  de validación, y enviará la orden (D17).
- **RF-16:** SI pasan más de 15 minutos desde el guardado sin confirmación, ENTONCES EL SISTEMA no enviará nada y
  registrará `confirmation_expired`. SI el operador rechaza el plan, ENTONCES registrará `declined_by_operator`.
- **RF-17:** DONDE el modo sea `confirm` o `auto`, EL SISTEMA reemplazará la pregunta "¿Deseas alimentar un Tactical
  Audit ahora para este análisis?" por la confirmación de la orden (`confirm`) o por un aviso de la orden enviada
  (`auto`). En `off` y `suggest` la pregunta queda como hoy.
- **RF-18:** CUANDO el operador confirme una orden, EL SISTEMA le pedirá su nivel de ansiedad (1 a 5); SI es 4 o más,
  ENTONCES le pedirá una justificación obligatoria, igual que el gate emocional de hoy, sin bloquear el envío. En
  `auto` no se pregunta.

### Condiciones al enviar

- **RF-19:** SI el balance o el precio que informa el programa automático tienen más de 60 segundos, ENTONCES EL
  SISTEMA no enviará en ese momento, avisará al operador que revise MetaTrader y registrará `stale_data`. La edad es
  la hora actual en UTC menos la hora informada en UTC; una edad negativa de más de 5 segundos, o una diferencia de
  más de 5 segundos entre los relojes de WSL y de Windows, también cuenta como `stale_data`. Esa diferencia se mide
  leyendo la hora UTC de Windows por separado, no desde el estado de cuenta, al abrir blast_master y antes de cada
  envío. Dentro de los 15
  minutos de RF-16 se puede reintentar; en `auto` el sistema reintenta solo (D18).
- **RF-20:** SI el mercado del activo está cerrado, ENTONCES EL SISTEMA no enviará ni esperará la apertura, y
  registrará `market_closed` (D20).
- **RF-21:** EL SISTEMA enviará solo si el spread es menor o igual que el menor de dos valores: el 10% de la unidad de
  riesgo de esa orden y el tope fijo del activo, los dos en unidades de precio (no en "points" de MetaTrader). SI no
  se cumple, ENTONCES no enviará en ese momento y registrará `spread_too_wide`; se puede reintentar dentro de los 15
  minutos (D39).
- **RF-22:** EL SISTEMA considerará demo una cuenta solo si su modo de cuenta es demo, su número es
  `DEMO_ACCOUNT_LOGIN` y su servidor es `ICMarketsSC-Demo`, comprobado en cada envío. SI no se cumple o falta un
  dato, ENTONCES no enviará y registrará `not_demo_account` (D26). Cada orden lleva el número de cuenta, y el
  programa automático rechaza la que no coincide.

### Topes de riesgo

- **RF-23:** SI ya hay 3 análisis con posiciones abiertas u órdenes enviadas sin resolver, ENTONCES EL SISTEMA no
  enviará y registrará `max_exposure` (D7).
- **RF-24:** SI el resultado neto de las operaciones cerradas en el día calendario de Guatemala llega a −3% del balance
  que había a las 00:00, ENTONCES EL SISTEMA no enviará órdenes nuevas hasta las 00:00 del día siguiente y
  registrará `daily_loss_cap` (D10, D19, D30). Una operación cuenta en el día en que cierra su última mitad. SI
  MetaTrader estaba cerrado a las 00:00, ENTONCES el balance de esa hora se reconstruye con el historial de la cuenta.
- **RF-25:** SI el resultado neto de las operaciones cerradas de lunes a domingo, en hora de Guatemala, llega a −6% del
  balance que había el lunes a las 00:00, ENTONCES EL SISTEMA pausará los envíos y registrará `weekly_loss_cap`.
  CUANDO el operador levante la pausa con un comando, EL SISTEMA pedirá un motivo, lo registrará y no volverá a
  pausar por el tope semanal hasta el lunes siguiente a las 00:00 (D29).
- **RF-26:** Los topes cortan los envíos nuevos, no la pérdida de lo que ya está abierto. Peor caso sin huecos de
  precio: casi −3% cerrado más 3 operaciones abiertas que pierden, unos −6% en un día y unos −9% en una semana. Con
  huecos, más. Después de levantar la pausa semanal (D29) solo queda el tope diario: hasta unos −6% por día.
- **RF-27:** EL SISTEMA generará como máximo una operación (dos posiciones) por análisis. Antes de colocar, el
  programa automático comprueba que no haya, para ese análisis, ninguna posición abierta, ninguna transacción en el
  historial de la cuenta y ningún evento de envío o llenado en su registro. La única excepción es un envío anterior en
  el que el broker rechazó las dos mitades, sin ninguna transacción ni posición de ese análisis (RF-33). Toda orden
  leída se marca procesada, de
  forma persistente, antes de enviarse. Corre una sola copia del programa por cuenta: una segunda copia no arranca.
  Cada posición lleva un identificador del análisis y de su mitad (A o B).

### El programa automático en MetaTrader

- **RF-28:** CUANDO el programa automático lea una orden, EL SISTEMA (en el programa automático) verificará, justo
  antes de colocar y con datos en vivo, que:
  - la orden no esté vencida: menos de 15 minutos desde el guardado y menos de 60 segundos desde que se escribió;
  - el apagado de emergencia no esté activo (lee el archivo bandera);
  - la orden no esté marcada como procesada;
  - la cuenta sea la demo de RF-22;
  - el mercado esté abierto y el spread cumpla RF-21;
  - la exposición en vivo cumpla RF-23;
  - haya margen libre suficiente y el tamaño no supere el máximo del símbolo;
  - los datos del contrato cumplan RF-12;
  - ningún nivel se haya tocado entre el ancla y ese momento, según sus propias velas de 1 minuto y el precio actual
    (la orden trae el ancla y los dos niveles); si no, `level_already_touched`;
  - el riesgo del tamaño que trae la orden no supere `riesgo × balance en vivo × (1 + RISK_CAP_TOLERANCE)` (D38).

  El programa automático no recalcula el tamaño ni los topes: coloca el tamaño de la orden, y el estado de los topes
  viene en la orden con su hora. SI algo falla, ENTONCES no coloca y registra el motivo (`instruction_expired`,
  `kill_switch`, `already_processed`, `insufficient_margin`, `volume_above_max` o el de la regla que falló).
- **RF-29:** CUANDO el programa automático coloque una operación, EL SISTEMA abrirá dos posiciones a mercado, cada una
  con su stop y su objetivo adjuntos. SI una posición no queda con stop y objetivo en el servidor en
  `PROTECTION_TIMEOUT_S`, ENTONCES la cerrará a mercado y registrará `protection_failed`. **Verificado el
  2026-11-04 (T70):** en la demo los cuatro activos admiten stop y objetivo en la orden (`order_mode` 127, todos los
  permisos), con ejecución a mercado (`trade_exemode` 2), sin distancia mínima (`stops_level` 0) y llenado IOC; el
  probador las aceptó así (T63 a T67). La primera orden en la demo (T76) lo confirma en el servidor.
- **RF-30:** CUANDO la mitad A cierre en su objetivo, EL SISTEMA moverá el stop de la mitad B a su precio de entrada.
  SI el precio ya pasó la entrada (el de venta está por debajo en una compra, o el de compra por encima en una
  venta), ENTONCES cerrará la mitad B a mercado y registrará `breakeven_missed` (D28). La acción revisa el estado
  antes de actuar: si el stop ya está en la entrada, no hace nada. Hoy el broker no exige una distancia mínima entre
  el precio y el stop en ninguno de los cuatro activos (verificado el 2026-10-28). SI algún día la exige y rechaza el
  stop en la entrada, ENTONCES el programa automático lo vuelve a intentar con cada cambio de precio, y cierra la
  mitad B a mercado solo si el precio cruza la entrada (D28).
- **RF-31:** SI una posición se llena a un precio distinto del enviado, ENTONCES EL SISTEMA aceptará el precio real,
  recalculará el primer objetivo con él y registrará el riesgo real. SI el riesgo real pasa del 1% del balance,
  ENTONCES avisará y lo registrará, sin cerrar la posición (D21).
- **RF-32:** SI el broker llena solo una parte de una posición, ENTONCES EL SISTEMA conservará lo llenado con el
  mismo stop y el mismo objetivo, y lo registrará (D21).
- **RF-33:** SI el broker rechaza las dos mitades, ENTONCES EL SISTEMA registrará `broker_rejected` con el motivo del
  broker; se puede reintentar dentro de los 15 minutos (en `auto`, solo), siempre con la comprobación de RF-27 (D21).
  El reintento es una orden nueva, con su propio identificador y el mismo análisis.
- **RF-34:** SI una mitad entra y la otra no, ENTONCES EL SISTEMA no reintentará la que falta, marcará la operación
  `incomplete` y seguirá con la mitad que entró (D22):
  - si es la mitad A, cierra en el primer objetivo;
  - si es la mitad B, va al precio de validación, y cuando el precio llega a una unidad de ganancia aplica RF-30.
- **RF-35:** EL SISTEMA (en el programa automático) solo actuará sobre posiciones y órdenes propias. Nunca toca las
  ajenas.
- **RF-36:** CUANDO el programa automático o MetaTrader se reinicien, EL SISTEMA rearmará el estado desde las
  posiciones abiertas, el historial de la cuenta y su registro de eventos, sin duplicar ninguna acción, y retomará
  la gestión pendiente, incluida RF-30. Para una mitad B sola (RF-34), revisa las velas de 1 minuto desde la última
  vez que estuvo activo, para saber si el precio llegó a una unidad de ganancia mientras estaba caído.
- **RF-37:** EL SISTEMA (en el programa automático) registrará cada evento, solo agregando y escribiendo cada línea
  completa: enviada, colocada, llenada, rechazada, primer objetivo, stop movido a la entrada, `breakeven_missed`,
  `protection_failed`, stop, objetivo final, cierre forzado por el broker, intervención manual detectada.
- **RF-38:** EL SISTEMA (en el programa automático) informará cada `ACCOUNT_STATUS_INTERVAL_S` segundos, mientras
  MetaTrader esté conectado: el balance, el precio de compra, el de venta y el spread de cada activo, y los datos del
  contrato de RF-12. Todas las horas van en UTC, con el reloj de Windows, más la hora del último tick aparte. El
  archivo se escribe completo y se reemplaza de una vez. Los cuatro activos tienen que estar en la lista de
  símbolos de MetaTrader. A pedido de blast_master, escribe también, con el mismo formato completo de NFR-4, las
  velas de 1 minuto de un símbolo entre dos horas dadas (RF-6) y las transacciones de la cuenta desde una hora dada
  (RF-44).
- **RF-39:** EL SISTEMA no cerrará posiciones por el fin de semana ni por el cierre diario del mercado (D20).

### Estado de las órdenes al abrir blast_master

- **RF-40:** CUANDO blast_master se abra, EL SISTEMA, antes de mostrar el menú, verificará cada plan y cada operación
  que no esté cerrada y conciliada, y mostrará en la terminal una línea por cada uno con su estado (D28):

  | Estado | Qué significa |
  |---|---|
  | `awaiting confirmation (N min left)` | El plan espera la confirmación del operador |
  | `order sent` | blast_master escribió la orden; el programa automático todavía no la colocó |
  | `order set` | El programa automático colocó la orden en el broker; todavía no se llenó |
  | `order filled` | Las dos mitades están abiertas, cada una con stop y objetivo en el servidor |
  | `1R reached & new SL set` | La mitad A cerró en su objetivo y el stop de la B ya está en la entrada |
  | `1R reached but SL not moved` | La mitad A cerró, pero el stop de la B todavía no está en la entrada |
  | `breakeven missed: half B closed at market` | El precio ya había pasado la entrada y la mitad B se cerró a mercado |
  | `incomplete: one half only` | Entró una sola mitad |
  | `missing SL/TP` | Una posición está sin stop u objetivo en el servidor |
  | `closed: target`, `closed: stop`, `closed: breakeven` | La operación terminó, con su resultado en unidades y en porcentaje del balance |
  | `not sent: <reason>` | El plan no se envió, con su motivo |
  | `manual intervention: reason needed` | El operador tocó una posición del programa y falta el motivo |
  | `stop out` | El broker cerró por falta de margen |
  | `unreconciled` | Cerrada, pero sin coincidencia con el historial de la cuenta después de 24 horas |
  | `program offline` | El programa automático no informa hace más de 60 segundos: no se puede verificar ni corregir nada hasta abrir MetaTrader |
  | `kill switch on`, `daily loss cap reached`, `weekly loss cap: paused` | Estado de los frenos |

- **RF-41:** CUANDO la verificación de RF-40 encuentre una operación que no cumple las reglas (sin stop u objetivo,
  stop de la mitad B fuera de la entrada después del primer objetivo, más de una operación por análisis, riesgo por
  encima del tope), EL SISTEMA la mostrará como alerta, con lo que el programa automático hizo o va a hacer (por
  ejemplo, mover el stop, o cerrar la mitad B según RF-30). SI el programa está `program offline`, ENTONCES lo dirá,
  y la corrección queda pendiente hasta que MetaTrader vuelva.
- **RF-42:** CUANDO blast_master se abra, EL SISTEMA cerrará con `confirmation_expired` todo plan que lleve más de 15
  minutos sin confirmarse ni enviarse, para que ningún plan quede pendiente si el CLI se cerró. Una orden en
  `order sent` sin evento de colocación después de `INSTRUCTION_MAX_AGE_S` + `ACCOUNT_STATUS_INTERVAL_S`, y sin
  posición ni transacción de ese análisis, pasa a `not sent: instruction_expired` y deja de contar para RF-23. La
  verificación de RF-40 nunca impide llegar al menú: si tarda más de `STATUS_CHECK_TIMEOUT_S` (por ejemplo, porque
  `/mnt/c` no está montado), muestra lo que tiene y sigue. También se puede pedir en cualquier momento con un comando.

### Intervención manual, conciliación y Tactical Audit

- **RF-43:** CUANDO el sistema detecte que una posición u orden del programa automático se cerró, se modificó o se
  canceló a mano, EL SISTEMA pedirá al operador el motivo, de forma obligatoria, y lo registrará. Nunca bloquea nada.
  Un cierre forzado por el broker por falta de margen se registra como `stop out`, sin pedir motivo.
- **RF-44:** EL SISTEMA conciliará cada operación del programa automático con el historial de la cuenta demo, que lee
  el programa automático: entrada, salida, tamaño, resultado, comisión y swap de cada mitad. Cada diferencia queda
  marcada y se le muestra al operador. SI una operación cerrada no tiene coincidencia en 24 horas, ENTONCES queda
  `unreconciled`.
- **RF-45:** CUANDO una operación del programa automático se cierre y se concilie, EL SISTEMA agregará una sola fila
  nueva al Tactical Audit de su análisis, con el origen `demo_auto` (D27): si se llenó, horas, precios, tamaño,
  resultado combinado de las dos mitades en unidades de riesgo y en porcentaje del balance, salida de cada mitad,
  deslizamiento y costos. Nunca modifica otra fila del análisis. El detalle por mitad queda disponible.
- **RF-46:** EL SISTEMA guardará el origen de cada ejecución del Tactical Audit: `manual` o `demo_auto`. Las filas que
  existen hoy se leen como `manual`. Las dos cuentan en las estadísticas, el backtest, los reportes y Notion como
  cualquier ejecución (D27). Todo total en dinero se muestra también separado por origen, y Notion recibe el origen
  como una propiedad más (D37).
- **RF-47:** EL SISTEMA dejará opcional la parte de juicio del Tactical Audit de una operación automática (lección,
  emociones), que se edita sobre su propia fila con un flujo propio, sin gates de entrada y sin crear filas nuevas.
  Los gates y las confirmaciones, si se cargan, se guardan solo como medición: el gate de Tier D/F no bloquea una
  orden automática. La reparación de Tactical Audit (`cli/main.py:6432`) no ofrece filas `demo_auto`: sus campos de
  ejecución solo los escribe la conciliación.
- **RF-48:** EL SISTEMA no cambiará el Efficiency Audit.
- **RF-49:** SI el operador intenta purgar un análisis que tiene un plan enviado, ENTONCES EL SISTEMA no lo permitirá
  y mostrará el motivo. Los planes y eventos no se borran en cascada con un análisis purgado: conservan su id.

### Registros en paralelo

- **RF-50:** EL SISTEMA registrará para cada plan qué habría hecho la orden límite a mitad de camino: entrada a mitad
  de camino entre el precio al guardar y la entrada estructural, con vencimiento a las 4 horas y sin vencimiento,
  cancelada si el precio toca el precio de validación antes de llenarse. Su resultado se calcula con las velas
  cuando se resuelve (D8, D16).
- **RF-51:** EL SISTEMA registrará qué habrían hecho el edge mixto y O2-v1.0 con las mismas reglas de entrada (D12).
  Usa los registros en segundo plano del P0 y el P2 sistemáticos, y solo en los análisis posteriores a la fecha de
  alta de cada modelo. Un test verifica que ninguna salida del CLI los muestra (INV-4).
- **RF-52:** EL SISTEMA guardará el resultado medido de cada plan, se haya enviado o no.

### Apagado de emergencia

- **RF-53:** CUANDO el operador active el apagado de emergencia, por un comando del CLI, un archivo bandera o un
  parámetro del programa automático, EL SISTEMA cancelará los planes que esperan confirmación, bloqueará los envíos
  nuevos y registrará la activación. El programa automático lee el archivo bandera y su parámetro `InpKillSwitch`
  antes de cada colocación (RF-28), así que una orden ya escrita no se coloca. El comando del CLI escribe el archivo
  bandera; el parámetro se enciende en las propiedades del programa en MetaTrader y sirve aunque el canal o blast_master
  no respondan (T76c, 2026-11-27). Las posiciones abiertas siguen con su stop y su objetivo.
- **RF-54:** EL SISTEMA solo volverá a enviar cuando el operador desactive el apagado de forma explícita.

### Etapa 0: prerrequisitos (sin ninguna orden)

- **RF-55:** EL SISTEMA tendrá, comiteado con fecha **antes de la Etapa 1**, un documento de pre-registro con las
  reglas de ejecución (D16 a D22, D28), las reglas de riesgo, los criterios de la fase de validación, qué se hace si
  el resultado queda entre "seguir" y "parar" (también a las 150 operaciones), y qué se muestra antes de la operación
  60. Para la validación cuentan
  solo las operaciones de la Etapa 3 (D31, D33).
- **RF-56:** EL SISTEMA medirá el spread con los ticks de MetaTrader (precio de compra menos precio de venta en cada
  tick), no con el spread que guardan las velas, que es el mínimo de cada minuto y no ve los picos (verificado el
  2026-10-28). Entregará un reporte por activo y por hora con los percentiles 95 y 99, medido con al menos 10 días
  de mercado que cubran todas las sesiones del día. MetaTrader guarda ese historial, así que se mide hacia atrás,
  sin esperar.
- **RF-57:** EL SISTEMA tendrá los horarios de mercado de cada activo confirmados con MetaTrader y guardados en la
  configuración, para decidir `market_closed`.
- **RF-58:** EL SISTEMA tendrá una adenda con fecha en `docs/p0-reglas-opcion2.md`, con aprobación del usuario, que
  diga que desde la Etapa 1 el precio de validación y el de invalidación de cada análisis también son el objetivo y
  el stop de una orden. La verdad se mide igual (el primer nivel tocado), pero puede cambiar la forma en que el
  operador fija los niveles. La medición informa por separado los análisis anteriores y posteriores al inicio de la
  Etapa 1 y de la Etapa 2, con la distancia mediana a los niveles antes y después.

### Etapas y criterios para avanzar

- **RF-59:** EL SISTEMA mostrará en qué etapa está y el estado de los criterios para pasar a la siguiente:

  | Etapa | Modo | Para pasar a la siguiente |
  |---|---|---|
  | 0 | — | RF-55 a RF-58 terminados |
  | 1 | `suggest` | 10 planes seguidos revisados por el operador contra un cálculo a mano, sin diferencias (D32) |
  | 2 | `confirm` (cuenta demo) | 30 órdenes conciliadas sin diferencias, y estas pruebas hechas a propósito con el usuario presente: apagado de emergencia, reinicio de MetaTrader con una operación abierta, orden duplicada, rechazo del broker, mitad sola, `breakeven_missed`, posición ajena en la cuenta, cambio de cuenta en MetaTrader, una segunda copia del programa y una intervención manual sobre una posición del programa |
  | 3 | `auto` (cuenta demo) | Fase de validación: cerca de 100 operaciones, con los criterios del pre-registro |

- **RF-60:** EL SISTEMA no permitirá el modo `auto` mientras no se cumplan los criterios de la Etapa 2 (D34).
- **Cómo se registra cada etapa (decisión del usuario del 2026-11-01):** la Etapa 0 se da por terminada sola, cuando
  la comisión, el tope de spread y el horario de cada activo están configurados y existen el pre-registro y la adenda
  de RF-58. Cada plan revisado a mano en la Etapa 1 se anota con un comando (`orders review-plan`). Las órdenes
  conciliadas y las pruebas de la Etapa 2 se cuentan solas, desde las DBs y el registro de control.
- **RF-61:** Antes de la primera orden en el modo `confirm`, el programa automático reproducirá en el probador de
  estrategias de MetaTrader el resultado de la simulación del sistema sobre los análisis históricos. Pasa si la
  diferencia por análisis es 0 en todos los análisis donde ningún toque de nivel cae dentro del spread; cada caso
  restante se lista con su explicación. Mientras no haya un golden master aprobado en el registro de control, los
  modos `confirm` y `auto` calculan y muestran el plan pero no envían: motivo `golden_master_pending` (decisión del
  usuario del 2026-11-01).

### Regla de acceso al broker

- **RF-62:** EL SISTEMA tendrá un test que falla si algún código fuera del módulo de esta spec escribe órdenes para el
  programa automático o llama a una función de envío de órdenes. `MT5_COMMON_FILES_DIR` no tiene valor por defecto en
  el código, y el módulo se niega a escribir bajo `/mnt/c` cuando corre dentro de los tests.
- **RF-63:** Al final de la spec, con aprobación del usuario y a mano, la sección "Acceso a APIs de broker" de
  `CLAUDE.md` se reemplaza por la excepción nombrada de la §9 del documento, limitada a la cuenta demo (D15, D26).

## Motivos sin orden

Todo plan sin orden guarda uno de estos motivos. Ninguno bloquea el guardado del análisis.

| Código | Cuándo |
|---|---|
| `choppy` | El edge manual es Choppy |
| `no_levels` | Falta el precio de validación o el de invalidación |
| `levels_contradict_direction` | Los niveles no están del lado que corresponde a la dirección |
| `level_already_touched` | El precio tocó un nivel entre el ancla y el envío |
| `touch_unknown` | No se pudo revisar el intervalo completo entre el ancla y el envío |
| `backdated` | Análisis retroactivo o clon con hora tipeada |
| `test_session` | Análisis de una sesión de prueba, fuera de `REAL_ACCOUNTS` (se calcula y se muestra, nunca se envía) |
| `symbol_not_verified` / `clock_not_verified` | Contrato o reloj del activo sin verificar |
| `contract_mismatch` | Los datos del contrato de la cuenta demo no coinciden con la configuración, o la moneda no es USD |
| `lot_below_minimum` | El 1% no alcanza para 2 × el lote mínimo |
| `stale_data` | Balance o precio con más de 60 segundos, o relojes desfasados |
| `market_closed` | Mercado del activo cerrado |
| `spread_too_wide` | Spread por encima del máximo |
| `not_demo_account` | La cuenta conectada no es la demo configurada |
| `max_exposure` | Ya hay 3 análisis con exposición |
| `daily_loss_cap` / `weekly_loss_cap` | Tope diario o semanal alcanzado |
| `kill_switch` | Apagado de emergencia activo |
| `confirmation_expired` / `declined_by_operator` | Sin confirmación en 15 minutos, o rechazado |
| `instruction_expired` / `already_processed` | El programa automático recibió una orden vencida o ya procesada |
| `unsupported_version` | El programa automático recibió una orden con una versión del formato que no conoce |
| `insufficient_margin` / `volume_above_max` | Sin margen libre o tamaño por encima del máximo del símbolo |
| `broker_rejected` | El broker rechazó las dos mitades (con su motivo) |
| `send_failed` | La orden no quedó escrita en el canal (falló la escritura del archivo): nunca salió (revisión del 2026-11-01, M1) |
| `suggest_mode` | Modo `suggest`: el plan nunca se envía |
| `golden_master_pending` | Todavía no hay un golden master aprobado (RF-61): `confirm` y `auto` no envían |

## Casos límite

- **Confirmación tardía con el nivel tocado:** si entre el ancla y la confirmación el precio tocó un nivel, no se
  envía (`level_already_touched`), aunque falten minutos de la ventana.
- **Dos análisis seguidos del mismo activo:** cada uno es una operación independiente; cuentan dos para el tope de 3
  (RF-23). La cuenta de cobertura permite las dos.
- **El 1% que no alcanza:** con un stop muy lejano, el tamaño puede quedar debajo de 2 × el mínimo:
  `lot_below_minimum`, nunca se sube el lote. Con el redondeo, una operación puede arriesgar bastante menos del 1%;
  por eso los topes se cuentan en porcentaje del balance (D30).
- **PC apagada cuando la mitad A llega a su objetivo:** al volver, el programa automático aplica RF-30: mueve el stop
  de la B a la entrada o, si el precio ya la pasó, la cierra a mercado. El estado aparece al abrir blast_master
  (RF-40).
- **Hueco del lunes:** la pérdida puede pasar de una unidad; se registra la real (D20).
- **Cambio de horario del broker:** este año cae entre el 26 de octubre y el 1 de noviembre (`BROKER_DST_RULE`, ver
  CLAUDE.md). Los vencimientos y los topes se calculan en UTC y en hora de Guatemala, que no tiene horario de verano,
  nunca con la hora del servidor.
- **MetaTrader cerrado al guardar:** `stale_data`; el export automático de velas puede abrir MetaTrader (N54 de la spec
  002), y el reintento de RF-19 lo aprovecha si ocurre dentro de los 15 minutos.
- **CLI cerrado mientras un plan espera:** el plan se cierra `confirmation_expired` la próxima vez que se abre
  blast_master (RF-42); el programa automático no coloca una orden vencida (RF-28).
- **Horas:** todo en hora de Guatemala sin horario de verano (UTC−6), como el resto del repo; el canal con el
  programa automático, en UTC.

## Configuración

| Clave | Valor |
|---|---|
| `EXECUTION_MODE` | `off`, `suggest`, `confirm` o `auto`. Por defecto `off` |
| `RISK_PCT` | 1.0 (máximo 1.0; D4) |
| `RISK_CAP_TOLERANCE` | 0.05: margen del programa automático al verificar que el tamaño recibido no pasa el 1% con el precio en vivo (RF-28; D38) |
| `MAX_EXPOSED_ANALYSES` | 3 (D7) |
| `DAILY_LOSS_CAP_PCT` / `WEEKLY_LOSS_CAP_PCT` | 3 / 6, en porcentaje del balance (D30) |
| `CONFIRM_WINDOW_MIN` | 15 (D17) |
| `INSTRUCTION_MAX_AGE_S` | 60 (RF-28) |
| `DATA_MAX_AGE_S` | 60 (D18) |
| `CLOCK_SKEW_MAX_S` | 5 (RF-19) |
| `ACCOUNT_STATUS_INTERVAL_S` | 10 (RF-38) |
| `STATUS_CHECK_TIMEOUT_S` | 10 (RF-42) |
| `PROTECTION_TIMEOUT_S` | 10 (RF-29) |
| `UNRECONCILED_AFTER_H` | 24 (RF-44) |
| `SPREAD_MAX_PCT_OF_RISK` | 10 (RF-21) |
| `SPREAD_MAX_PRICE` | Tope fijo por activo, en unidades de precio: el percentil 99 de los ticks, fijado en el pre-registro (D39) |
| `DEMO_ACCOUNT_LOGIN` / `DEMO_SERVER` | Número de la cuenta demo, en el `.env` (leído el 2026-10-28; termina en 544) / `ICMarketsSC-Demo` (RF-22) |
| `COMMISSION_PER_LOT` | Comisión de ida y vuelta de la cuenta demo por lote, por activo (`XAUUSD=0;BTCUSD=0;...`), confirmada en la Etapa 0 (RF-10, T70) |
| `SHADOW_LIMIT_EXPIRY_H` | 4 (D8, solo para la orden límite en paralelo) |
| `STRUCTURAL_TARGET_RR` | 2.2, ya existente; define la entrada estructural de la orden límite en paralelo |
| `MT5_COMMON_FILES_DIR` | Sin valor por defecto en el código; en el `.env`: `/mnt/c/Users/jcifu/AppData/Roaming/MetaQuotes/Terminal/Common/Files` (D23, RF-62) |
| `MT5_METAEDITOR_PATH` | `C:\Program Files\MetaTrader 5\MetaEditor64.exe` (D23) |
| `MARKET_HOURS` | Horario de cada activo, confirmado en la Etapa 0 (RF-57) |

## Dependencias

Lo verificado el 2026-10-28 se leyó de MetaTrader, conectado a la cuenta demo, con los scripts de solo lectura
`exploracion/mt5_probe.py` y `exploracion/mt5_spread_ticks.py` (sin ninguna función de órdenes). Lo
marcado `[A CONFIRMAR CON MT5]` se confirma en la Etapa 0.

- **Cuenta demo (verificado):** servidor `ICMarketsSC-Demo`, empresa Raw Trading Ltd, modo de cuenta demo, cuenta de
  cobertura (hedging, confirma D1), moneda USD, apalancamiento 1:500.
- **Activos (verificado):** tamaño de contrato, valor y tamaño del tick, lote mínimo y paso coinciden con
  `config/contract_specs.py` en los cuatro: XAUUSD 100 / 0.01 / 0.01, BTCUSD 1 / 0.01 / 0.01, US500 1 / 0.1 / 0.1,
  USTEC 1 / 0.1 / 0.1. Volumen máximo: 100, 10, 250 y 250. Ejecución a mercado, llenado inmediato o se cancela
  (IOC). Distancia mínima del stop y nivel de congelamiento: 0 en los cuatro.
- **Spread (verificado, últimas 24 horas con ticks):** típico / percentil 95 / percentil 99 / máximo: XAUUSD 0.09 /
  0.12 / 0.14 / 1.79; BTCUSD 5 / 6 / 15 / 94.9; US500 0.5 / 0.5 / 0.5 / 0.5; USTEC 1.0 / 1.0 / 1.0 / 2.5.
- **Pendiente:** comisión por lote; horario de cada activo; si el broker acepta stop y objetivo adjuntos en una orden
  a mercado; cuántos caracteres admite el comentario de una posición, para el identificador del análisis y de la
  mitad; si la carpeta `Common\Files` se comparte entre instalaciones `[A CONFIRMAR CON MT5]`.
- **`BROKER_DST_RULE`:** el export automático del 2026-10-26 fusionó BTCUSD y US500 dentro de la ventana de control,
  lo que apunta a la regla de EE.UU. Se anota en la spec 002 con aprobación del usuario. La ventana cierra el
  viernes 2026-10-30.
- **Compilación del programa automático desde WSL:** que `MetaEditor64.exe` compile por línea de comando lanzado con
  `powershell.exe`, como el export de velas `[A CONFIRMAR CON MT5]`.
- **Registros del P0 y el P2 sistemáticos** (`p0_model_log.jsonl`, `p2_model_log.jsonl`): RF-51 depende de ellos.

## Requisitos no funcionales

- **NFR-1 (DB):** los cambios de esquema son solo aditivos, vía `init_db`: las tablas nuevas de planes y eventos, que
  solo aceptan inserciones, y la columna de origen del Tactical Audit. La migración se prueba primero sobre copias
  de las DBs reales, con backup y aprobación, antes de correr el CLI nuevo en el checkout principal.
- **NFR-2 (tests):** sin MetaTrader, sin `/mnt/c`, sin `.data/` y sin red. El programa automático y el canal se
  simulan. Los tests se corren en un worktree sin `.data/` ni `.env` reales. La lógica del programa automático
  (verificaciones, gestión, reinicio) se prueba también en el probador de estrategias y en las pruebas a propósito
  de la Etapa 2 (RF-59, RF-61). El llenado parcial, el deslizamiento, `protection_failed`, el cierre forzado por el
  broker y la falta de margen se verifican solo con el programa automático simulado y, donde se pueda, en el probador
  de estrategias.
- **NFR-3 (manual):** las pruebas manuales del CLI se hacen en una sesión de prueba descartable, donde el plan nunca
  se envía (RF-2). Ninguna orden en la cuenta demo se coloca sin que el usuario lo pida en ese momento, hasta que
  arranque la Etapa 2.
- **NFR-4 (canal):** todo archivo del canal, en los dos sentidos, se escribe completo y se reemplaza de una vez; una
  orden escrita a medias nunca se ejecuta, y una línea de eventos incompleta se ignora hasta que esté completa.

## Fuera de alcance

- Operar con dinero real, un segundo MetaTrader y un servidor remoto (D24).
- Filtros de señal nuevos (activo, momentum, tier, O2): solo se registran en paralelo.
- Cambiar las reglas de ejecución durante la fase de validación.
- Operar análisis Choppy (D13).
- Cualquier lógica de análisis dentro del programa automático (D14).
- Un tope que cuente también el riesgo abierto, no solo lo cerrado (reabriría D19).
- Conciliar las operaciones manuales pasadas con un reporte de MetaTrader (el pendiente del 2026-10-20): se hicieron
  en Infinox, no en IC Markets.
- Mostrar el P0 sistemático o los registros en paralelo del edge mixto y de O2 (INV-4).
- Sincronizar a Notion las tablas nuevas de planes y eventos. Las ejecuciones `demo_auto` del Tactical Audit sí se
  sincronizan (D27).

## Criterios de finalización

- `validation.md` con veredicto por RF, INV y NFR, citando el test o la evidencia.
- La suite completa en verde, con la salida mostrada.
- El cálculo del plan reproduce la simulación con 0 diferencias en los análisis no excluidos (RF-13).
- El programa automático pasa el golden master del probador de estrategias (RF-61).
- Una demo en una sesión de prueba: plan calculado y mostrado, sin envío, y la verificación de estado al abrir
  blast_master con el programa automático simulado.
- Las pruebas a propósito de la Etapa 2 (RF-59), en la cuenta demo y con el usuario presente.

## Dudas abiertas

Ninguna. Los puntos a confirmar de las versiones 1 a 3 pasaron a decisiones (D27 a D39) y la spec se aprobó el
2026-10-28.
