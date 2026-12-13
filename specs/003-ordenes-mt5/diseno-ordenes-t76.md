# Diseño: órdenes a mano en la demo para las 4 pruebas que faltan de T76

- **Fecha:** 2026-11-30. **Estado: aprobado por el usuario el 2026-12-01 y escrito** en `tools/demo_t76_orders.py` +
  `tests/test_demo_t76_orders.py` (20 tests, suite completa `2256 passed, 3 skipped`). Un detalle de `duplicate_order`
  se refinó al escribir el código — ver la nota en §3(1). Aún no se usó contra la demo real.
- **Para qué:** las 4 pruebas de la Etapa 2 que faltan (`duplicate_order`, `broker_rejection`, `single_half`,
  `breakeven_missed`) necesitan situaciones que los análisis de cada mañana no producen. En el probador se forzaron con
  entradas del programa (`InpTesterRejectPlan`, `InpTesterOnlyHalfB`, `InpTesterBreakevenDelayS`), y esas entradas
  **solo funcionan en el probador**: el programa las ignora en una cuenta real (`MQLInfoInteger(MQL_TESTER)`,
  `BlastMasterExecutor.mq5:115-124`, `Trade.mqh:182`). En la demo hay que escribir la orden a mano en el canal.
- **Las 6 pruebas ya hechas no necesitaron nada de esto** (apagado de emergencia, segunda copia, posición ajena, cambio
  de cuenta, reinicio de MetaTrader, intervención manual): salieron con MetaTrader y los análisis reales.

## 1. Lo que hay que aprobar

1. **Un módulo nuevo que escribe órdenes en el canal de la cuenta demo:** `tools/demo_t76_orders.py`.
2. **Ampliar la guarda de RF-62:** agregar ese archivo a `WRITERS` en `tests/test_broker_write_guard.py`. Hoy solo
   `tools/execution_channel.py`, `tools/execution_engine.py` y `tools/ea_scenarios.py` pueden escribir órdenes, y el
   test falla si aparece otro. El cambio queda a la vista en el diff, en una lista de 3 a 4 nombres.
3. **El método de cada prueba** (§3), incluida una limitación honesta: dos de las cuatro órdenes llevan a propósito
   valores que blast_master nunca escribiría (§4).
4. **Qué se hace después con los eventos de estas pruebas** (§5): o se archivan, o blast_master avisa de ellos en cada
   apertura, para siempre.

## 2. Por qué un módulo nuevo y no `tools/ea_scenarios.py`

`ea_scenarios.py` ya puede escribir órdenes, pero su invariante es que escribe **solo** en
`Common/Files/BlastMaster/tester/`, nunca en la carpeta de una cuenta; está escrito en su docstring y lo comprueba
`tests/test_ea_scenarios.py`. Ampliarlo para que también escriba en una cuenta rompería la única garantía de que una
orden de prueba no puede llegar a la demo. Un módulo aparte deja ese invariante intacto y concentra en un solo archivo
—con su propio test— todas las guardas de abajo.

## 3. Las 4 pruebas, una por una

Las cuatro usan **el volumen mínimo del activo** (`volume_min` del estado: 0.01 en XAUUSD y BTCUSD). En oro, 0.01 lotes
son 1 USD por cada dólar de oro: las pérdidas o ganancias de estas pruebas son de unos pocos dólares sobre 21,700.

### (1) `duplicate_order` — orden duplicada (RF-27)

- **Cómo (refinado al escribir el código, 2026-12-01):** no se reescribe el plan real tal cual — eso arriesgaba chocar
  con el archivo que ya está en `processing/`. En su lugar, un plan **nuevo, reservado** (998000001) con el **mismo
  `trade_id`** que un plan real ya colocado (lo elige el operador, por `--trade-id`/`--symbol`/`--side`). El programa
  busca en `processing/` los planes del mismo análisis por `trade_id` (`BmPlansOfTheAnalysis`), encuentra el plan real
  con una posición abierta, y rechaza el nuevo. Es exactamente el mecanismo que T76d ya probó en el probador (dos
  planes de un mismo análisis, el segundo `already_processed`), así que no es un camino nuevo sin verificar.
- **Esperado:** `not_placed` con `already_processed`, con el detalle de la posición abierta con el número mágico del
  plan real. No se coloca nada, no se abre ninguna posición.
- **Ventaja:** es la prueba más limpia de las cuatro. No crea ninguna posición, y el único evento que deja
  (`not_placed`) es de un plan reservado, no de uno real.

### (2) `broker_rejection` — el broker rechaza las dos mitades (RF-33)

- **El problema:** el programa revisa el volumen contra `SYMBOL_VOLUME_MAX` y exige que `volume_min`/`volume_step` del
  archivo coincidan con los de MetaTrader (`Checks.mqh:345`, `:361`). Un volumen inválido, entonces, no llega nunca al
  broker: queda `volume_above_max` o `contract_mismatch`, que es un `not_placed` del programa, no un rechazo del
  broker. **La vía del volumen está cerrada por diseño, y está bien que lo esté.**
- **Cómo:** una orden de XAUUSD de 0.01 por mitad con el **stop del lado equivocado** (en una compra, el stop por
  encima del precio de compra: `ask + 5`). El programa no revisa de qué lado quedan el stop y los objetivos, así que la
  manda; el broker la rechaza con `TRADE_RETCODE_INVALID_STOPS`. Las dos mitades comparten el stop, así que las dos se
  rechazan.
- **Esperado:** dos eventos `rejected` (mitad A y mitad B) con el motivo del broker, y la operación como
  `not sent: broker_rejected`. Ninguna posición abierta, riesgo cero.

### (3) `single_half` — una mitad entra y la otra no (RF-34)

- **Cómo:** una orden de XAUUSD de 0.01 por mitad, con el stop y `tp_a` válidos y **`tp_b` del lado equivocado** (en
  una compra, por debajo del precio). La mitad A entra; la B la rechaza el broker.
- **Esperado:** `filled` de la mitad A, `rejected` de la B, la operación `incomplete`, y la mitad A cerrando en su
  primer objetivo (se pone cerca, para que cierre en minutos). El programa no reintenta la mitad que falta.
- **Qué cubre:** la rama "entró la A" de RF-34. El probador cubrió la otra (`InpTesterOnlyHalfB`: entró solo la B,
  T65). Entre las dos quedan las dos ramas.

### (4) `breakeven_missed` — el precio ya pasó la entrada (RF-30)

- **El problema:** esta no se puede forzar con los precios de la orden. Para que salte, en el momento en que la mitad A
  cierra en su objetivo el precio tiene que estar ya del otro lado de la entrada de la B, y eso no pasa si el programa
  mira cada segundo: movería el stop a la entrada (`sl_to_entry`) antes de que el precio vuelva.
- **Cómo (sin valores falsos):** se aprovecha el caso real que la regla cubre, con el programa ausente.
  1. Orden de XAUUSD, compra, 0.01 por mitad, `tp_a` a 0.30 de la entrada, stop lejos (6 dólares), `tp_b` a 3.
  2. En cuanto entren las dos mitades, se quita el programa del gráfico.
  3. Se espera a que el precio suba los 0.30 (la A cierra en su objetivo, la cierra el broker) y después baje por
     debajo de la entrada de la B. En oro, con el programa afuera, son minutos. Te digo el precio exacto a mirar.
  4. Se vuelve a poner el programa: reconstruye desde la cuenta (RF-36), ve la A cerrada en su objetivo y el precio ya
     pasado, cierra la B a mercado y registra `breakeven_missed`.
- **Esperado:** eventos `first_target` (A) y `breakeven_missed` (B), con la B cerrada a mercado y una pérdida de unos
  pocos dólares.
- **Si al volver el precio está del lado bueno:** el programa hace `sl_to_entry` y la prueba no sirve; se repite otro
  día. No hay forma de garantizarla al primer intento.

## 4. Limitación honesta de (2) y (3)

Esas dos órdenes llevan un stop o un objetivo del lado equivocado, algo que **blast_master nunca escribe**: su cálculo
los pone siempre del lado correcto. Además, para que el programa no las frene antes, `level_validation` y
`level_invalidation` van lejos del precio (si fueran iguales al stop invertido, la revisión de niveles tocados daría
`level_already_touched` y no se enviaría nada).

Es decir: estas dos pruebas verifican **cómo responde el broker y cómo lo registra el programa**, no el cálculo del
plan. Eso es exactamente lo que piden RF-33 y RF-34, y queda escrito así en `validation.md`. El que escribe esos
valores imposibles es la herramienta de prueba, a mano y con tu confirmación; ninguna ruta de blast_master puede
producirlos.

## 5. Qué pasa con los eventos después (hay que decidir)

Los planes de (2), (3) y (4) son nuevos y **no existen en la DB** a propósito, para que estas operaciones sintéticas no
entren al diario ni cuenten entre las 30 órdenes conciliadas. Consecuencia: `ingest_events`
(`tools/execution_reconcile.py:74-76`) deja un aviso por cada evento, del tipo `plan 998000001 is not in account 998`.
Y como los eventos se leen enteros en cada apertura, sin marcador de hasta dónde se leyó, **ese aviso reaparece cada vez
que abrís blast_master**, mientras el archivo de eventos de ese día exista (unos 8 a 10 avisos).

Dos opciones:

- **(a) Recomendada: la herramienta archiva sus propias líneas al terminar.** Un subcomando `cleanup` que, con el
  candado del canal tomado y un respaldo previo en `.data/archives/`, saca del archivo de eventos solo las líneas de los
  planes reservados (`998……`) y las guarda aparte. Es una excepción acotada y auditable al "solo se agrega" del
  registro, igual que la corrección de las 8 velas de BTCUSD del 2026-10-13. Después, ni un aviso.
- **(b) No tocar nada y convivir con los avisos.** Cuesta cero código y deja el registro intacto, pero ensucia cada
  apertura, y un aviso que siempre está es un aviso que se deja de leer.

## 6. Guardas del módulo (todas, antes de escribir una sola orden)

1. **Solo la cuenta demo:** el número tiene que ser el de `DEMO_ACCOUNT_LOGIN`, y el estado del programa tiene que
   decir `account_trade_mode=demo` y `account_server=ICMarketsSC-Demo`. Si no, no escribe.
2. **Estado fresco:** si el estado del programa tiene más de 60 s, no escribe (MetaTrader no está informando).
3. **Volumen:** siempre el `volume_min` del activo que informa el estado. Un volumen mayor se rechaza dentro del propio
   módulo, no hay opción para subirlo.
4. **Números de plan reservados:** solo `998000001` a `998000099`, salvo `duplicate_order`, que usa a propósito el plan
   real que duplica. Así ninguna de estas órdenes puede pisar un plan del diario (las cuentas reales usan 000 a 003, y
   el probador 999).
5. **Una orden por corrida, y confirmada:** muestra la orden completa y el resultado esperado, y pide escribir una
   palabra (como `APPLY` en el backfill). Sin eso, no escribe.
6. **Mercado abierto** para ese activo, según el estado.
7. **Sin posiciones sintéticas abiertas:** si ya hay una posición de un plan `998……`, no escribe otra.
8. **No toca ninguna DB** y no abre el CLI.
9. Hereda del canal la negativa a escribir bajo `/mnt/c` dentro de los tests.

## 7. Tests del módulo (`tests/test_demo_t76_orders.py`)

Con el canal en una carpeta temporal y un estado simulado, sin MetaTrader ni `/mnt/c`:
- se niega con una cuenta que no es la demo, con un estado viejo, con el mercado cerrado, con un volumen por encima del
  mínimo y con un número de plan fuera del rango reservado;
- sin la confirmación escrita, no escribe nada;
- cada escenario produce los campos esperados (lados del stop y de los objetivos incluidos);
- `cleanup` saca solo las líneas de los planes reservados y deja el resto igual, con su respaldo.

## 8. Lo que cuentan estas operaciones aunque no entren al diario

Las posiciones de (3) y (4) son posiciones propias reales en la demo, así que mientras estén abiertas **ocupan un lugar
de los 3 análisis expuestos** y sus pérdidas o ganancias entran en los topes diario y semanal (−3% / −6%), que se
calculan desde el historial de la cuenta. Con 0.01 lotes son unos pocos dólares (0.02% del balance), pero es una razón
más para cerrarlas en el día y no dejarlas abiertas.

## 9. Orden propuesto de ejecución

1. `duplicate_order` (no abre nada, riesgo cero).
2. `broker_rejection` (no abre nada, riesgo cero).
3. `single_half` (abre la mitad A, cierra en su objetivo en minutos).
4. `breakeven_missed` (la más larga, con el programa afuera un rato; puede necesitar un segundo intento).

Después: `orders record-test` de cada una, la evidencia en `validation.md`, el `cleanup` si se aprueba la opción (a) de
la §5, y el veredicto final de la spec.
