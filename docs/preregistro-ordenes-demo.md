# Pre-registro de las órdenes automáticas en la cuenta demo

- **Versión 1.2 — 2026-11-27** (aclara dos casos en la sección 3; no cambia ninguna regla; ver "Historial").
  **Versión 1.1 — 2026-11-27** (cambia solo el tope de spread del oro, sección 3; ver "Historial").
  **Versión 1.0 — 2026-11-04.** Spec 003 (`specs/003-ordenes-mt5/`), RF-55, decisiones D31, D33 y D39.
- **Se comitea antes de la Etapa 1** (`suggest`) y no se cambia después de ver una operación de la Etapa 3. Un cambio es
  una versión nueva, con fecha y motivo, comiteada antes de los datos a los que se aplica; nunca un arreglo.
- **Qué fija:** las reglas con que el sistema opera la cuenta demo, las de riesgo, los criterios de la fase de
  validación (Etapa 3) y qué se hace en cada caso, incluido el resultado del medio.

## 1. Alcance

- Solo la cuenta demo `ICMarketsSC-Demo` (D24, D26). El sistema nunca opera una cuenta que no sea demo.
- Solo los análisis de las cuentas del diario de `REAL_ACCOUNTS` (D36). Las sesiones de prueba nunca envían.
- Solo los activos con reloj y contrato verificados: hoy XAUUSD, BTCUSD, US500 y USTEC (D5).
- Sin orden: los análisis Choppy (D13), los retroactivos y los clones con hora tipeada (D35), los que no tienen los dos
  niveles o los tienen contra la dirección (RF-4, RF-5).
- Se opera con el edge manual (D12). El P0 sistemático no se usa ni se muestra (INV-5).

## 2. Reglas de ejecución

- **Entrada a mercado al guardar el análisis (D16).** En `confirm`, el operador tiene 15 minutos para confirmar
  (D17); después la orden vence y queda registrada. Datos de precio y balance de 1 minuto como máximo (D18).
- **Dos mitades iguales**, con stop y objetivo adjuntos al envío. La mitad A va al primer objetivo (entrada ± una
  unidad de riesgo) o al precio de validación si queda antes; la mitad B, al precio de validación (RF-8, RF-9). Si una
  mitad no queda protegida en 10 s, se cierra (RF-29, `protection_failed`).
- **Stop de la mitad B a la entrada (D28):** cuando la mitad A se cierra en su objetivo, o, con la mitad B sola,
  cuando el precio llega a una unidad de ganancia. Si el precio ya pasó la entrada, la mitad B se cierra a mercado
  (`breakeven_missed`).
- **Mercado cerrado al guardar:** no hay orden ni espera a la apertura. Las posiciones abiertas siguen el fin de
  semana (D20).
- **Deslizamiento:** se acepta el precio real, el primer objetivo se recalcula y se registra el riesgo real; nunca un
  cierre automático por eso (D21). **Llenado parcial:** se conserva (D21). **Rechazo del broker:** se registra el
  motivo y se puede reintentar dentro de los 15 minutos (D21). **Una mitad sola:** no se reintenta la otra (D22).
- Lo verificado antes de este pre-registro: el programa reproduce la simulación del sistema en el probador de
  estrategias, 83 de 83 órdenes históricas, mitad por mitad (golden master del 2026-11-04,
  `specs/003-ordenes-mt5/exploracion/golden_master_2026-11-04.md`).

## 3. Reglas de riesgo

- **Riesgo por operación: 1% del balance** (D4). Tamaño: `tamaño × (unidad de riesgo × tamaño del contrato + comisión
  por lote) ≤ 1% del balance`, redondeado hacia abajo (RF-10). El programa coloca hasta 1.05% si el precio se movió
  entre el cálculo y la colocación; por encima, no coloca (D38).
- **Comisión por lote, por activo:** 0 en los cuatro. La demo no cobra comisión: el costo va en el spread (verificado
  el 2026-11-04 con sus transacciones, spec RF-10).
- **Exposición:** como máximo 3 análisis con posiciones a la vez (D7).
- **Análisis contrarios del mismo activo (versión 1.2).** Un análisis cuya dirección es contraria a la de un análisis
  anterior del mismo activo que sigue abierto es una operación independiente. La cuenta es de cobertura: las
  posiciones no se compensan ni se cierran entre sí, y cada una lleva su propio número mágico. Las dos cuentan para
  el tope de 3 análisis (D7), arriesgan cada una su 1% (D4), pagan cada una su spread, y entran por separado en el
  criterio de la fase de validación y en los topes de pérdida. El sistema no las une, no las cancela ni pide una
  confirmación extra.
- **El plan es el del guardado (versión 1.2).** El plan de un análisis es el que se calculó al guardarlo. Corregir un
  nivel después no genera ni cambia una orden.
- **Topes de pérdida:** −3% del balance al empezar el día y −6% del balance al empezar la semana, con el día y la
  semana de lunes a domingo en hora de Guatemala, sumando el resultado neto de las operaciones cerradas (D10, D19,
  D30). La pausa semanal se levanta solo a mano, con motivo, hasta el lunes siguiente (D29).
- **Spread al enviar:** como máximo el menor entre el 10% de la unidad de riesgo y el tope fijo del activo (RF-21). El
  tope fijo es el **percentil 99 de los ticks** de la demo (D39), medido del 15-10 al 3-11 (14 días de mercado por
  activo; `specs/003-ordenes-mt5/exploracion/spread_2026-11-04.md`):

  | Activo | Tope fijo (p99) |
  |---|---|
  | XAUUSD | 0.24 (versión 1.1; la 1.0 decía 0.14) |
  | BTCUSD | 22.5 |
  | US500 | 0.5 |
  | USTEC | 1 |

  **Corrección de la versión 1.1 (solo XAUUSD).** El 0.14 salió del historial de ticks (`copy_ticks_range`), pero la
  orden se valida contra la cotización del terminal (`SymbolInfoTick`, la misma del estado `status.txt` y del
  programa de MetaTrader), y en el oro esa cotización es más ancha que el historial: el bid queda unos 0.05 más abajo
  y el ask unos 0.05 más arriba, +0.10 de spread. Medido el 2026-11-27 de 06:58 a 07:35 de Guatemala, con una
  muestra por segundo (2,213 muestras): el spread del sistema fue de 0.15 como mínimo (mediana 0.20, p95 0.22, p99
  0.23, máximo 0.27), contra una mediana de 0.10 y un p99 de 0.14 en el historial de ticks de la misma ventana; la
  diferencia media fue de 0.100 y solo 1 de 206 cotizaciones del estado existía en la historia. Con el tope de 0.14,
  ninguna orden de oro podía enviarse nunca: en la Etapa 1, los 7 planes de oro con dirección quedaron por encima.
  El tope sigue la misma regla de D39 (percentil 99 de lo que ve el sistema): 0.14 del historial + 0.10 de la
  diferencia medida = **0.24**. Se vuelve a medir con otra muestra (la causa de los 0.10 no se conoce) y, si el p99
  del estado cambia de forma clara, es una versión nueva. US500, BTCUSD y USTEC no cambian: no se vio la diferencia
  en los planes de la Etapa 1 de US500 y BTCUSD, y USTEC no se midió con este método.

  En XAUUSD, de 14:00 a 15:59 de Guatemala (antes del cierre diario) el p99 del historial sube a 0.40 (unos 0.50 en la
  cotización del terminal): con el tope de 0.24, un análisis guardado en ese rato en general no se envía
  (`spread_too_wide`).
- **Apagado de emergencia:** el operador lo enciende en cualquier momento; mientras está encendido no se envía nada, y
  solo se vuelve a enviar cuando el operador lo apaga (RF-53, RF-54).

## 4. Fase de validación (Etapa 3)

**Qué cuenta (D31):** solo las operaciones de la Etapa 3, en el modo `auto` de la cuenta demo. Las de las Etapas 1 y 2
no cuentan. Cuenta toda operación en la que entró al menos una mitad, sin excepciones, también las incompletas, las
cerradas por `protection_failed` o a mano: todas tienen un resultado real. Se ordenan por la hora del primer llenado.

**Las tres cifras** (D33), sobre las primeras N operaciones, cuando las N están cerradas y conciliadas (RF-44):

1. **Resultado por operación, después de costos:** el promedio del resultado combinado de cada operación en unidades
   de riesgo (`core/execution_results.combined_result`, RF-45: lo que se movió el precio en las dos mitades, sobre la
   unidad y el tamaño del plan; con comisión 0, los costos son el spread, ya dentro de los precios).
2. **Porcentaje que gana y confirma la estructura en 48 h:** las operaciones con resultado combinado mayor que 0 **y**
   cuyo análisis gana por **S4 estricto** (`docs/criterios-de-acierto.md`: tocó primero el precio de validación dentro
   de las 48 h desde el ancla; `core/outcome_metrics.py`), sobre todas las operaciones.
3. **Peor caída:** la mayor baja del balance de la demo desde un máximo anterior, con las operaciones cerradas en
   orden de cierre desde el inicio de la Etapa 3, en porcentaje de ese máximo.

**Cortes y decisiones.** Solo se decide en estos tres cortes:

| Corte | Pasa (seguir) | Para | En el medio |
|---|---|---|---|
| 60 operaciones | — | resultado por operación ≤ 0, **o** porcentaje < 40% | sigue hasta 100 |
| 100 operaciones | resultado ≥ +0.15 **y** porcentaje ≥ 45% **y** peor caída < 10% | resultado ≤ 0, **o** porcentaje < 40% | sigue hasta 150 |
| 150 operaciones | las mismas tres condiciones | cualquier otro caso | **no pasa** (decisión del usuario del 2026-11-04) |

- **"No pasa"** quiere decir que la validación termina sin demostrar que el sistema funciona. La demo puede seguir
  operando para juntar datos, pero no hay conclusión ni paso a una cuenta real a partir de esta validación. Repetir la
  prueba pide un pre-registro nuevo.
- **"Para"** en el corte 60 o 100: la validación termina como fallida.
- **"Pasa"**: el sistema cumplió los criterios de esta fase. La cuenta real es otra spec (D24).

**Qué se muestra antes de los cortes (decisión del usuario del 2026-11-04):** todo, como hoy. Las operaciones de la
demo aparecen en los reportes y en Notion igual que las manuales (D27), con su resultado y el acumulado. La regla es
que **solo se decide en los cortes de 60, 100 y 150**: nada se aprueba ni se detiene antes por cómo viene el
resultado. Lo único que frena antes son los topes de pérdida (§3) y el apagado de emergencia, que no deciden la
validación.

## 5. Lo que estos criterios no son

- No son una prueba estadística. Por ejemplo, si el resultado de cada operación variara en 1 unidad (un supuesto, no
  medido), con 100 operaciones el error del promedio sería de 0.1 unidades: un +0.15 sería compatible con un sistema
  que en realidad gana poco. Son la regla práctica fijada antes de ver los datos para decidir si seguir, y se informan
  con su intervalo de confianza (`core/stats_tests.py`).
- Referencia, no meta: la simulación de la spec (`specs/003-ordenes-mt5/exploracion/al_guardar.md`, §5) dio +0.23
  unidades por operación y 71% de operaciones ganadoras en 68 análisis, con los mismos análisis con que se diseñaron
  las reglas (optimista), sin topes y con costos supuestos. El porcentaje de D33 (gana **y** confirma en 48 h) no se
  calculó ahí.

## 6. Relación con la medición del P0 sistemático

Desde la Etapa 1, el precio de validación y el de invalidación de cada análisis son también el objetivo y el stop de
una orden. La medición prospectiva del P0 (`docs/p0-reglas-opcion2.md` §9) se mide igual, pero informa por separado los
análisis de antes y de después de cada etapa (adenda de RF-58, T72). Ni la ejecución ni ninguna pantalla usan el P0
sistemático.

## Historial

| Versión | Fecha | Cambio |
|---|---|---|
| 1.0 | 2026-11-04 | Primera versión, antes de la Etapa 1 |
| 1.1 | 2026-11-27 | Tope de spread de XAUUSD de 0.14 a 0.24: el 0.14 se midió en el historial de ticks y el sistema valida contra la cotización del terminal, que en el oro es 0.10 más ancha. Antes de la Etapa 3 y de cualquier operación; no cambia ninguna otra regla ni activo |
| 1.2 | 2026-11-27 | Aclara dos casos, ninguno cambia una regla: los análisis contrarios del mismo activo son operaciones independientes (cuenta de cobertura), y el plan es el del guardado. Antes de la Etapa 3 y de cualquier operación |
