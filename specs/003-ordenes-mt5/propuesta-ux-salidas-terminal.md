# Propuesta UX/UI: las tres salidas de la spec 003 en la terminal

Fecha: 2026-12-13. Estado: **propuesta, sin código cambiado. Elegidas 1A + encabezado de 1B, 2A y 3B: versión final en §6. Tareas: sección O de `tasks.md` (U1 a U9).** Rama `claude/spec003-trading-output-63e4e4` (sale de
`main` en `5121519`).

Este documento cubre los tres pedidos:

1. El panel **Orders (spec 003)** que aparece al correr `trading`: qué significa cada cosa y cómo ordenarlo.
2. La pregunta de **intervención manual** (`Why did you touch plan 20 (a9bee595) by hand?`).
3. El cuadro del **plan de orden** que aparece al guardar un análisis con bias Bullish o Bearish.

Para cada uno: explicación (cuando la pediste), el diagrama de hoy y tres propuestas con su diagrama, sus ventajas y
sus costos. Al final, la trazabilidad contra la spec (qué RF toca cada cambio, qué tests y qué archivos) y las
decisiones que te tocan a vos.

**Convenciones de los diagramas**
- Los textos de pantalla quedan en inglés, como todo el CLI hoy. Pasarlos a español es una decisión aparte (§5).
- Los números del punto 3 son **ilustrativos**, calculados con las reglas reales (RF-8 a RF-10) sobre un balance de
  21,700 USD. No son de un análisis tuyo.
- Los colores de Rich se indican entre corchetes: `[verde]`, `[amarillo]`, `[rojo]`, `[gris]`.

---

## 1. El panel "Orders (spec 003)" al abrir `trading`

### 1.1 Qué significa todo esto

Al abrir blast_master pasan dos cosas antes del menú:

1. `Candle export started in the background: ...` es la spec 002: el export de velas que corre solo, de fondo.
2. El panel **Orders (spec 003)** es la revisión de apertura (RF-40 a RF-42, `show_order_status_on_open()`,
   `cli/main.py:3344`). Revisa cada plan u operación que no esté cerrada y conciliada, de **todas** tus cuentas, y
   escribe una línea por cada uno. Si hay algo, espera un Enter antes del menú.

El panel mezcla hoy **cuatro tipos de línea**, sin separarlos:

| Tipo | Ejemplo | De dónde sale |
|---|---|---|
| Estado del programa | `program offline: nothing can be checked...` | `report.offline` |
| Estado de un plan (lo importante) | `000 XAUUSD a9bee595 plan 20: manual intervention...` | `report.lines` |
| Alertas de reglas incumplidas | (hoy no apareció ninguna) | `report.alerts` |
| Problemas técnicos de lectura | `ea-20261201T161709Z-...: plan 998000001 is not in account 998` | `report.problems` |

#### La línea de un plan: `000 XAUUSD a9bee595 plan 20: manual intervention: reason needed`

| Parte | Qué es |
|---|---|
| `000` | La **cuenta del diario** (la clave de la Flight Session): `000` XAUUSD, `001` US500, `002` BTCUSD, `003` US100. |
| `XAUUSD` | El **activo**, con el nombre de MetaTrader. |
| `a9bee595` | El **short-id del análisis**: los primeros 8 caracteres de `unified_department.id`. Es el mismo id que ves en el grid del diario y que usás con Ctrl+J. **Es el análisis, no la orden.** |
| `plan 20` | El **número de plan**: la orden calculada para ese análisis. Ver abajo. |
| `manual intervention: reason needed` | El **estado** del plan (tabla de RF-40). |

**Qué es un plan y cómo se lee su número.** Cada vez que el sistema calcula una orden para un análisis (al guardar, al
confirmar y en cada reintento) crea un *plan*, una fila en la tabla `order_plan` de esa cuenta. El número se arma así
(`config/execution.py:55`):

```
número de plan = cuenta × 1,000,000 + correlativo del plan en esa cuenta

        20  →  cuenta 000, plan #20
   1000023  →  cuenta 001, plan #23
   2000020  →  cuenta 002, plan #20
 998000004  →  "cuenta 998", plan #4   ← no es una cuenta del diario (ver abajo)
```

Por eso las cuentas 001 y 002 muestran números largos y la 000 uno corto: es la misma regla. Un análisis puede tener
varios planes (por ejemplo, uno al guardar y otro al confirmar); la línea muestra el que manda. El número de plan
también va dentro del **número mágico** de cada posición en MetaTrader: `300300000000 + plan × 10 + mitad` (A=1,
B=2). Así el programa automático reconoce sus posiciones y deja en paz las tuyas.

**Los cuatro estados que aparecieron en tu captura:**

| Estado | Qué significa | Qué hacer |
|---|---|---|
| `program offline` | El programa automático (`BlastMasterExecutor` en MetaTrader) no escribe su estado hace más de 60 s: MetaTrader está cerrado, o el programa no está en el gráfico. Mientras tanto **no se puede verificar, corregir ni conciliar nada**: los estados de abajo son los últimos conocidos, no los de este momento. | Abrir MetaTrader con el programa en el gráfico de XAUUSD. |
| `order filled` | Las dos mitades están abiertas, cada una con su stop y su objetivo en el servidor. | Nada: el programa la gestiona. |
| `manual intervention: reason needed` | Tocaste a mano una posición del programa (la cerraste o le moviste el stop o el objetivo) y falta anotar por qué (RF-43). | Contestar la pregunta (punto 2). |
| `unreconciled` | La operación cerró, pero en 24 h no se encontró su coincidencia en el historial de la cuenta demo. Con el programa offline la conciliación ni siquiera se intenta (`opening_check`, `tools/execution_engine.py:911`), así que va a seguir así hasta que MetaTrader vuelva. | Abrir MetaTrader; si sigue, revisar con `orders status`. |

#### Las 55 líneas `ea-...: plan 998000xxx is not in account 998`

Son **55 de las 61 líneas** del panel, y **no son un error de tus trades.**

- **El primer bloque (`ea-20261201T161709Z-15239171-1`) es el id del evento** que escribió el programa automático:
  `ea-<fecha y hora UTC>-<milisegundos del reloj de Windows>-<contador>`. Los `ea-deal-1718777093` son eventos que el
  programa reconstruyó desde el historial del broker: el número es el ticket de la transacción (`Events.mqh:118`,
  `Trade.mqh:697`).
- **Los planes `998000001` a `998000011` son las órdenes sintéticas de las 10 pruebas de la Etapa 2 (T76)**, hechas en
  la demo el 2026-12-01 y el 2026-12-04 con `tools/demo_t76_orders.py` (rama `claude/spec-003-t76-continuation-fe1f7f`):
  orden duplicada, rechazo del broker, una sola mitad y breakeven perdido. Se les dio a propósito un número de plan que
  **no existe en ninguna DB**, para que no entraran al diario ni contaran entre las 30 órdenes conciliadas.
- **"is not in account 998"** lo dice la ingesta de eventos (`tools/execution_reconcile.py:75`): el número de plan
  apunta a la cuenta 998, que no es una cuenta del diario, así que el evento no se puede guardar en ninguna DB. En vez de
  descartarlo en silencio, lo informa. Verificado en solo lectura: los eventos están en
  `Common\Files\BlastMaster\53056544\events\20261201.log` y `20261204.log` (filled, placed, stop, first_target,
  rejected, not_placed, etc.).
- **Por qué aparecen en cada apertura:** los archivos de eventos se releen enteros cada vez, sin marca de hasta dónde se
  leyó. Mientras esos dos archivos existan, el aviso vuelve. El diseño de T76 (§5 de `diseno-ordenes-t76.md`) ya lo
  anticipaba y propuso un `cleanup` que archiva esas líneas con respaldo. **Ojo:** ese comando está solo en la rama de
  continuación (no en `main`) y archiva solo el archivo de *hoy*: para el 01-12 y el 04-12 haría falta agregarle una
  fecha. Es una limpieza de datos, aparte del rediseño (decisión D1 en §5).

#### La pregunta del final

`Why did you touch plan 20 (a9bee595) by hand? (required; Enter to answer later)` es RF-43: el motivo es obligatorio
pero **nunca bloquea**. Si das Enter vacío, el aviso vuelve en la próxima apertura. Es el punto 2.

### 1.2 Diagrama de hoy

```
Candle export started in the background: XAUUSD, US500, BTCUSD, USTEC
╭──────────────────────────── Orders (spec 003) ────────────────────────────╮
│ program offline: nothing can be checked or fixed until MetaTrader is back │
│ 000 XAUUSD a9bee595 plan 20: manual intervention: reason needed           │
│ 000 XAUUSD ec3272e6 plan 23: order filled                                 │
│ 001 US500 b455bc82 plan 1000023: unreconciled                             │
│ 001 US500 b4dc5caf plan 1000018: manual intervention: reason needed       │
│ 002 BTCUSD c2d5d419 plan 2000020: order filled                            │
│ ea-20261201T161709Z-15239171-1: plan 998000001 is not in account 998      │
│ ea-20261201T162030Z-15440140-2: plan 998000002 is not in account 998      │
│ ... (53 líneas más iguales)                                               │
╰───────────────────────────────────────────────────────────────────────────╯
Why did you touch plan 20 (a9bee595) by hand? (required; Enter to answer later)
```

**Problemas de UX, en orden de gravedad:**

1. **Señal ahogada en ruido:** 5 líneas útiles y 55 técnicas, con el mismo peso visual (el gris de `problems` apenas
   se distingue). Lo importante queda fuera de la pantalla.
2. **Sin jerarquía:** "necesita tu acción", "está abierta y bien" y "ya cerró" se ven iguales.
3. **Sin contexto del trade:** no dice dirección, bias, entrada, stop, resultado flotante ni desde cuándo.
4. **Dos vocabularios para lo mismo:** `plan 20` y `plan 1000023` parecen cosas distintas, y el short-id y el plan
   compiten por ser "el id".
5. **El `program offline` no avisa su consecuencia sobre el resto:** los estados de abajo pueden estar viejos.
6. **Los "no enviados" (`not sent: <motivo>`) aparecen como cualquier otra línea**, con el código técnico del motivo
   (`spread_too_wide`) y sin la cifra que lo causó.

### 1.3 Propuesta 1A: tablero por secciones (recomendada)

El mismo panel, partido en secciones de prioridad fija y en tablas con columnas. Lo técnico se resume en una línea.

```
Candle export started in the background: XAUUSD, US500, BTCUSD, USTEC

╭─ Orders · demo 53056544 ───────────────────────────────────── 2026-12-13 07:02 GT ─╮
│ ● MetaTrader OFFLINE  last status 3 h 12 min ago                         [rojo]    │
│   States below are the last known ones. Nothing is verified, fixed or reconciled   │
│   until MetaTrader is open with the program on the chart.                          │
│ Brakes: kill switch off · day −0.4% of −3% · week −1.1% of −6% · open 2 of 3       │
├─ ⚠ NEEDS YOU (2) ──────────────────────────────────────────────────────[amarillo]──┤
│  ACC  ASSET   DIR    ID        PLAN     WHAT                         SINCE          │
│  000  XAUUSD  ▲ BUY  a9bee595  20       touched by hand, no reason   12-11 08:14    │
│  001  US500   ▼ SELL b4dc5caf  1000018  touched by hand, no reason   12-09 07:40    │
├─ ● OPEN (2) ───────────────────────────────────────────────────────────[verde]─────┤
│  ACC  ASSET   DIR    ID        PLAN     STATE         ENTRY     STOP     TP1 / TP2   │
│  000  XAUUSD  ▲ BUY  ec3272e6  23       both halves   4061.75   4022.00  4101 / 4162 │
│  002  BTCUSD  ▼ SELL c2d5d419  2000020  both halves   92,410    94,050   90,770/88,100│
├─ ✕ NOT SENT · last 24 h (1) ──────────────────────────────────────────[gris]───────┤
│  001  US500   ▲ BUY  5e1c0a77  1000024  spread too wide: 0.62 > cap 0.50 (retry ok) │
├─ ◌ CLOSED, NOT RECONCILED (1) ────────────────────────────────────────[amarillo]───┤
│  001  US500   ▼ SELL b455bc82  1000023  no match in account history after 24 h      │
│                                          (needs MetaTrader online to retry)         │
├─ Technical ────────────────────────────────────────────────────────────[gris]──────┤
│  55 events from test plans 998… (T76) ignored — they are not in any journal account │
│  Details: python cli/main.py orders status --technical                              │
╰─────────────────────────────────────────────────────────────────────────────────────╯
2 operations need a reason. Answer now? [Y/n]
```

*(Las filas de NOT SENT, los frenos y los precios son ilustrativos; en tu captura no había ningún "not sent" dentro de
las últimas 24 h.)*

- **Qué resuelve:** lo urgente queda arriba; cada sección tiene un color y un ícono; la dirección (▲/▼) y los niveles
  dan contexto sin abrir el diario; el "no enviado" dice su motivo en palabras y con la cifra que lo causó.
- **Los 998 y demás `problems`:** se agrupan por causa con un conteo ("55 events from test plans 998…") y el detalle
  queda en `orders status --technical`. Ningún problema se esconde: se resume.
- **Secciones vacías no se dibujan.** Si no hay nada que ver, una sola línea: `Orders: nothing open · MetaTrader online`.
- **Costo:** medio. `OpeningReport.lines` hoy son textos armados (`tools/execution_engine.py:943`); hace falta guardar
  también los datos de cada fila (cuenta, activo, dirección, short-id, plan, estado, niveles), como un campo nuevo, sin
  quitar `lines`. Ver §4.

### 1.4 Propuesta 1B: semáforo compacto y detalle a pedido

Una tarjeta corta con contadores, y solo lo que pide acción se despliega. El resto, con una tecla.

```
╭─ Orders · demo 53056544 ──────────────────────────────────────────╮
│  MetaTrader  ● OFFLINE (3 h)      Brakes  ● ok      Open  2 of 3  │
│                                                                    │
│   ⚠ 2 need you    ● 2 open    ✕ 1 not sent    ◌ 1 not reconciled   │
│                                                                    │
│  ⚠ 000 XAUUSD ▲ a9bee595 · plan 20 · touched by hand, no reason    │
│  ⚠ 001 US500  ▼ b4dc5caf · plan 1000018 · touched by hand          │
│                                                                    │
│  55 technical notices (test plans 998…) hidden                     │
╰────────────────────────────────────────────────────────────────────╯
[Enter] menu   [d] details   [r] answer reasons
```

- **Ventaja:** cabe siempre en pantalla, aunque haya 30 planes. Rápido de leer cada mañana.
- **Desventaja:** lo abierto y lo no enviado no se ven sin apretar `d`. RF-40 pide "una línea por cada plan" en la
  terminal: esta propuesta la cumple solo si `d` cuenta como "mostrar", y eso hay que decidirlo contra la spec (cambio de
  RF-40, decisión D3).
- **Costo:** medio-alto: una pantalla interactiva nueva antes del menú.

### 1.5 Propuesta 1C: tarjetas por activo

Una tarjeta por activo, con sus planes como una línea de tiempo. Pensada para cuando haya varias operaciones por
análisis (escalar o reintentar).

```
╭─ XAUUSD · account 000 ─────────────────────────────────────────────────╮
│ ⚠ a9bee595  ▲ BUY   plan 20   touched by hand · reason needed           │
│      saved 12-11 06:58 → filled 07:01 → half A closed by hand 08:14     │
│ ● ec3272e6  ▲ BUY   plan 23   open · both halves                        │
│      entry 4061.75 · stop 4022.00 · TP1 4101.50 · TP2 4162.00           │
╰─────────────────────────────────────────────────────────────────────────╯
╭─ US500 · account 001 ──────────────────────────────────────────────────╮
│ ⚠ b4dc5caf  ▼ SELL  plan 1000018  touched by hand · reason needed       │
│ ◌ b455bc82  ▼ SELL  plan 1000023  closed · not reconciled after 24 h    │
╰─────────────────────────────────────────────────────────────────────────╯
╭─ BTCUSD · account 002 ─────────────────────────────────────────────────╮
│ ● c2d5d419  ▼ SELL  plan 2000020  open · both halves                    │
╰─────────────────────────────────────────────────────────────────────────╯
 ● MetaTrader OFFLINE (3 h) · 55 technical notices hidden (test plans 998…)
```

- **Ventaja:** se lee por activo, como pensás el mercado; la línea de tiempo explica *cómo* llegó cada plan a su estado.
- **Desventaja:** la prioridad se pierde: un "needs you" del tercer activo queda abajo. Ocupa más alto que 1A con pocos
  planes por activo.
- **Costo:** alto: la línea de tiempo necesita leer los eventos de cada plan para la pantalla (ya están leídos en
  `opening_check`, pero hoy se pliegan a un solo estado).

### 1.6 Recomendación para el punto 1

**1A**, con la línea resumen de 1B como encabezado cuando no hay nada urgente. Es la que mejor responde a lo que
pediste (lo abierto y lo no enviado con su motivo, ordenados), cumple RF-40 tal como está y no cambia la lógica de
estados: solo la presentación. Aparte, y antes, limpiar los 998 (D1): aunque el rediseño los resume a una línea, siguen
siendo ruido que no corresponde a ningún trade.

---

## 2. La pregunta de intervención manual

### 2.1 Qué la dispara

El programa automático informa `manual_intervention` cuando una posición suya se cerró a mano en el terminal
(`action=close`, con precio, volumen y resultado) o cuando su stop u objetivo cambió sin que él lo hiciera
(`action=modify`, con el `sl` y `tp` nuevos), siempre con la mitad (A o B) y el ticket (`Trade.mqh:697-803`). Desde ahí
la operación queda en `manual intervention: reason needed` hasta que anotes el motivo (evento `manual_reason`,
`record_manual_reason()`, `tools/execution_engine.py:1003`).

### 2.2 Diagrama de hoy

```
Why did you touch plan 20 (a9bee595) by hand? (required; Enter to answer later)
```

**Problemas:** no dice el activo, la dirección ni el bias; no dice **qué** tocaste (¿cerraste la mitad A?, ¿moviste el
stop?), cuándo, ni a qué precio, aunque el evento lo trae. Para contestar tenés que ir a MetaTrader a recordar. Con
dos o más pendientes, las preguntas salen seguidas sin separación, y "Enter to answer later" se confunde con "Enter
para seguir".

### 2.3 Propuesta 2A: tarjeta del incidente (recomendada)

Antes de la pregunta, una tarjeta con lo que pasó, la comparación con el plan y lo que queda abierto. La pregunta usa
una lista de motivos frecuentes más una nota.

```
╭─ Manual intervention · 1 of 2 ──────────────────────────────────────────────╮
│  XAUUSD  ▲ BUY   a9bee595 · plan 20 · account 000                            │
│  Bias  Bullish · Edge 0.62 · Tier B · analysis saved 12-11 06:58 GT          │
├──────────────────────────────────────────────────────────────────────────────┤
│  WHAT CHANGED            planned          by hand            when (GT)       │
│  Half A  closed          TP1 4101.50      closed at 4088.20  12-11 08:14     │
│                                           +52.90 USD (+0.67 R of the half)   │
│  Half B  untouched       stop 4022.00 · TP2 4162.00 · still open             │
╰──────────────────────────────────────────────────────────────────────────────╯
Why did you do it?
 > Took profit before TP1
   Moved stop to protect
   News / event risk
   Thesis invalidated
   Execution error (wrong click)
   Other (write it)
   Answer later
Note (optional): _
```

- **Qué resuelve:** contestás sin salir del CLI; el motivo queda ligado a un hecho concreto (mitad, precio, resultado),
  útil después para el journaling.
- **"Answer later"** pasa a ser una opción explícita, no un Enter vacío ambiguo. Sigue sin bloquear (RF-43).
- **Bias, edge y tier** salen del análisis (`unified_department`), que es tu juicio manual: no muestra el P0
  sistemático (INV-4).
- **Lista de motivos:** se guarda en el mismo campo `reason` del evento, como texto (por ejemplo `Took profit before
  TP1 — vi rechazo en 4088`), así que no cambia el esquema. Si querés que el motivo sea una categoría consultable, es un
  campo aditivo del `payload` (decisión D4).
- **Costo:** medio. El `needs_reason` del reporte trae hoy solo cuenta, análisis y plan; habría que agregarle los
  eventos `manual_intervention` del plan y unos pocos campos del análisis.

### 2.4 Propuesta 2B: antes y después, mínima

Sin lista de motivos ni datos del análisis: solo el contexto del trade y la comparación, en una tabla corta, con la
misma pregunta de texto libre de hoy.

```
 ⚠ XAUUSD ▲ BUY · a9bee595 · plan 20
 ┌────────┬───────────────┬──────────────────┬─────────────┐
 │ Half   │ Plan          │ Now              │ When (GT)   │
 ├────────┼───────────────┼──────────────────┼─────────────┤
 │ A      │ TP1 4101.50   │ closed 4088.20   │ 12-11 08:14 │
 │ B      │ SL 4022.00    │ SL 4061.75 (moved)│ 12-11 08:15 │
 └────────┴───────────────┴──────────────────┴─────────────┘
 Why did you touch it? (required · leave empty to answer next time): _
```

- **Ventaja:** el cambio más chico que resuelve "no sé de qué me habla". Fácil de testear.
- **Desventaja:** sigue siendo texto libre (motivos difíciles de agrupar después) y no muestra el bias.
- **Costo:** bajo-medio.

### 2.5 Propuesta 2C: bandeja de pendientes

Si hay varios pendientes, primero una lista para elegir cuál contestar; cada uno abre la tarjeta de 2A.

```
╭─ 2 manual interventions without a reason ───────────────────────────────╮
│  > 000 XAUUSD ▲ a9bee595 plan 20       half A closed by hand · 12-11    │
│    001 US500  ▼ b4dc5caf plan 1000018  stop moved by hand   · 12-09     │
│    Answer all later                                                     │
╰──────────────────────────────────────────────────────────────────────────╯
```

- **Ventaja:** con muchos pendientes no te obliga a pasar por todos en orden; ves cuántos hay y de cuándo.
- **Desventaja:** un paso más cuando hay uno solo (se puede saltar la bandeja si hay uno).
- **Costo:** medio, sumado a 2A.

### 2.6 Recomendación para el punto 2

**2A**, y la bandeja de 2C solo cuando haya 2 o más pendientes. La tarjeta es la que responde a lo que pediste
(activo, bias, short-id y lo que pasó, de forma esquemática) y la opción "Answer later" quita la ambigüedad del Enter.

---

## 3. El cuadro del plan de orden al guardar un análisis

### 3.1 Qué muestra hoy y cómo se calcula

Con `EXECUTION_MODE=confirm` (tu `.env` de hoy), al guardar un análisis con dirección se calcula el plan
(`order_plan_after_save()`, `cli/main.py:3287`) y se muestra con `render_order_plan()` (`:3266`); después,
`confirm_order_screen()` (`:3386`) muestra el tiempo que queda y pregunta si se envía. Las reglas del cálculo (RF-8 a
RF-10):

- **Entrada:** el precio de mercado (ask en compra, bid en venta). **Se recalcula al confirmar** (RF-15), así que lo que
  ves es una vista previa del momento del guardado.
- **Stop:** tu invalidación. **Unidad de riesgo (1R):** la distancia entrada–stop.
- **Mitad A (TP1):** entrada ± 1R. **Mitad B (TP2):** tu validación. Si TP1 cae más allá de la validación, las dos
  mitades van a la validación (RF-9).
- **Tamaño:** el mayor que no arriesga más de 1% del balance, redondeado **hacia abajo** a 2 × el paso del broker, y
  partido en dos mitades iguales. Por eso el riesgo real suele quedar algo por debajo de 1%.
- **Después de TP1:** el programa mueve el stop de la mitad B a la entrada (RF-30).

### 3.2 Diagrama de hoy

```
╭──────────────────────── Order plan (spec 003) ────────────────────────╮
│ Mode: confirm   Plan: 24   ready                                       │
│ XAUUSD BUY  entry 4061.75  stop 4022.00                                │
│ Half A target 4101.50   Half B target 4162.00   risk unit 39.75        │
│ Size 0.04 lots (0.02 per half), balance 21700.00                       │
╰────────────────────────────────────────────────────────────────────────╯
Time left to confirm: 14 min 32 s
Send this order to MetaTrader?
> Confirm and send
  Decline
```

**Problemas:** todo en prosa corrida; no dice cuánto se gana o se pierde en dólares; no dice si MetaTrader está en
línea ni cómo están el spread y los topes (justo lo que puede hacer fallar el envío); "Half A / Half B target" no usa
tu vocabulario (TP1/TP2); el plan sale sin el short-id ni el bias del análisis que lo generó; y no avisa que la entrada
se recalcula al confirmar.

**Los números de todos los diagramas de abajo** (ilustrativos, reglas reales): XAUUSD, compra, balance 21,700.00,
riesgo 1% = 217.00; entrada 4061.75, stop 4022.00 → 1R = 39.75; TP1 = 4101.50; TP2 = 4162.00; tamaño
217 / (39.75 × 100) = 0.0546 → **0.04 lotes** (0.02 por mitad).

| Escenario | Cuenta | Resultado |
|---|---|---|
| Stop antes de TP1 (las dos mitades) | 0.04 × 39.75 × 100 | **−159.00 USD (−0.73%)** |
| TP1, y la mitad B sale en la entrada | 0.02 × 39.75 × 100 + 0 | **+79.50 USD (+0.37%)** |
| TP1 y TP2 | 79.50 + 0.02 × 100.25 × 100 | **+280.00 USD (+1.29%)** |

*(La demo no cobra comisión, T70; el spread ya va dentro de la entrada. Con comisión, se restaría en cada fila.)*

### 3.3 Propuesta 3A: ticket de orden por bloques (recomendada)

Un solo panel con cuatro bloques: quién, si se puede enviar, la orden por mitades y qué pasa si gana o pierde.

```
╭─ Order ticket · plan 24 ───────────────────────────────────── confirm mode ─╮
│  XAUUSD   ▲ BUY    a9bee595 · account 000 · Bias Bullish · Tier B            │
├─ READY TO SEND ─────────────────────────────────────────────────────────────┤
│  ● MetaTrader online (status 3 s ago)   ● Spread 0.19 / cap 0.24             │
│  ● Market open    ● Open 1 of 3    ● Day −0.4% of −3%    ● Week −1.1% of −6% │
├─ ORDER ─────────────────────────────────────────────────────────────────────┤
│              Lots    Entry      Stop       Target            Risk           │
│  Half A      0.02    4061.75    4022.00    TP1 4101.50 (1R)   79.50         │
│  Half B      0.02    4061.75    4022.00    TP2 4162.00 (2.5R) 79.50         │
│  Total       0.04                          1R = 39.75         159.00 (0.73%) │
│                                     balance 21,700.00 · cap 1% = 217.00      │
├─ OUTCOMES ──────────────────────────────────────────────────────────────────┤
│  ✕ Stop before TP1           −159.00 USD    −0.73%    −1.00 R               │
│  ◐ TP1, then B at entry       +79.50 USD    +0.37%    +0.50 R               │
│  ✓ TP1 and TP2               +280.00 USD    +1.29%    +1.76 R               │
├──────────────────────────────────────────────────────────────────────────────┤
│  Entry is re-priced at confirmation. Expires 07:14 GT (14 min 32 s left).    │
╰──────────────────────────────────────────────────────────────────────────────╯
Send this order to MetaTrader?
 > Confirm and send
   Decline
```

- **Qué resuelve:** todo lo que pediste: lotaje de cada mitad, TP1 y TP2, estado del sistema, P&L si gana y si pierde
  (en USD, % del balance y R), los montos de hoy (entrada, stop, 1R, balance), con diagramación por bloques.
- **El bloque READY TO SEND** usa los mismos datos que ya lee el cálculo (estado de cuenta del programa, spread,
  topes): no hace consultas nuevas. Si algo está en rojo, el plan ya habría salido como "no order", así que en la
  práctica el bloque explica *por qué* se puede enviar; en el caso de no enviar, ver el diagrama de abajo.
- **R de cada escenario:** sobre el riesgo total (159.00). "+0.50 R" en TP1 porque solo media posición gana 1R.
- **Hora de vencimiento** fija (`Expires 07:14 GT`) en vez de un contador que no se actualiza mientras esperás.
- **Costo:** medio. `PlanOutcome` ya trae casi todo; los escenarios son aritmética de presentación sobre sus campos
  (sin tocar `core/math_engine.py` ni el cálculo del plan). Faltan en `PlanOutcome` la edad del estado y los topes
  como datos sueltos (hoy van en `caps` y en `detail`).

**El mismo ticket cuando el plan no sale** (por ejemplo, `spread_too_wide`), para que el motivo sea específico:

```
╭─ Order ticket · plan 25 ──────────────────────────────────── confirm mode ─╮
│  XAUUSD   ▼ SELL   3f0b91c2 · account 000 · Bias Bearish · Tier A            │
├─ NOT SENT ──────────────────────────────────────────────────────── [rojo] ─┤
│  ✕ Spread too wide: 0.31 now, cap 0.24 (10% of 1R would be 3.10)            │
│    Retry allowed until 07:29 GT. Check MetaTrader and save again or retry.  │
├─ ORDER (would have been) ────────────────────────────────────────── [gris] ─┤
│  Half A 0.02 · Half B 0.02 · entry 4058.10 · stop 4089.10 · TP1 4027.10 ... │
╰──────────────────────────────────────────────────────────────────────────────╯
```

### 3.4 Propuesta 3B: escalera de precios

El plan como un dibujo vertical de precios, de TP2 arriba a stop abajo (o al revés en una venta), con lo que pasa en
cada nivel. Debajo, el estado del sistema en una línea.

```
╭─ XAUUSD ▲ BUY · a9bee595 · plan 24 · Bias Bullish ───────────────────────────╮
│                                                                               │
│   TP2  4162.00 ─────●  half B closes      +200.50   total +280.00 (+1.29%)    │
│                     │                                                         │
│                     │  TP2 = entry + 2.52 R                                   │
│   TP1  4101.50 ─────●  half A closes       +79.50   stop B → entry            │
│                     │  +1 R                                                   │
│ ENTRY  4061.75 ═════▶  0.04 lots = A 0.02 + B 0.02                            │
│                     │  −1 R = 39.75                                           │
│  STOP  4022.00 ─────✕  both halves        −159.00   (−0.73%)                  │
│                                                                               │
│  ● MT5 online 3 s · spread 0.19/0.24 · open 1/3 · day −0.4% · week −1.1%       │
│  Balance 21,700.00 · risk cap 1% = 217.00 · expires 07:14 GT                   │
╰───────────────────────────────────────────────────────────────────────────────╯
```

- **Ventaja:** se entiende de un vistazo la asimetría del trade (cuánto arriba, cuánto abajo) y la mecánica de las
  mitades (qué pasa en TP1). Es la más "visual".
- **Desventaja:** las distancias no están a escala (una escala real con 1R chico y TP2 lejano se rompe en una
  terminal). Menos espacio para el detalle de topes y motivos.
- **Costo:** medio.

### 3.5 Propuesta 3C: plan y chequeo previo, lado a lado

Dos columnas: a la izquierda la orden, a la derecha la lista de chequeo del envío (lo mismo que verifica el sistema),
y abajo los escenarios.

```
╭─ XAUUSD ▲ BUY · a9bee595 · plan 24 ───────────╮╭─ Pre-send checks ──────────────╮
│ Bias      Bullish · Tier B                     ││ ✓ MetaTrader online (3 s)      │
│ Entry     4061.75   (re-priced on confirm)     ││ ✓ Market open                  │
│ Stop      4022.00   1R = 39.75                 ││ ✓ Spread 0.19 ≤ 0.24           │
│ TP1       4101.50   half A · 0.02 lots         ││ ✓ Risk 0.73% ≤ 1%              │
│ TP2       4162.00   half B · 0.02 lots         ││ ✓ Open analyses 1 of 3         │
│ Size      0.04 lots · balance 21,700.00        ││ ✓ Day −0.4% / −3%              │
│                                                ││ ✓ Week −1.1% / −6%             │
│                                                ││ ✓ Kill switch off              │
╰────────────────────────────────────────────────╯╰────────────────────────────────╯
  If it loses  −159.00 (−0.73%)   ·   TP1 only  +79.50 (+0.37%)   ·   TP1+TP2  +280.00 (+1.29%)
  Expires 07:14 GT
```

- **Ventaja:** la lista de chequeo explica sola por qué un plan no sale (la línea que falla queda en rojo, con su
  cifra). Buena para la Etapa 2, cuando querés auditar cada envío.
- **Desventaja:** necesita ~110 columnas; en una terminal angosta Rich apila las columnas y se pierde el diseño.
- **Costo:** medio-alto: la lista completa requiere exponer el resultado de cada regla, no solo la primera que falla
  (hoy `PlanOutcome.fail()` guarda solo el primer motivo).

### 3.6 Recomendación para el punto 3

**3A.** Es la que cubre todo lo pedido sin depender del ancho de la terminal, y su variante "NOT SENT" responde
también al punto 1 (el motivo específico, con la cifra). La escalera de 3B puede sumarse después como vista opcional.

---

## 4. Trazabilidad contra la spec y lo que se tocaría

Ningún cambio de abajo toca el cálculo del plan, las reglas de envío, los estados ni el programa de MetaTrader: son
cambios de **presentación**, más algunos datos que hoy se calculan pero no llegan a la pantalla.

| Propuesta | RF / INV | Qué cambia en la spec | Archivos | Tests afectados |
|---|---|---|---|---|
| 1A | RF-40, RF-41, RF-42 | Nada: sigue siendo una línea por plan, agrupada. Conviene anotar en RF-40 que `problems` se resumen por causa. | `cli/main.py` (`order_status_lines`, `show_order_status_on_open`, `orders_status_text`); `tools/execution_engine.py` (`OpeningReport`: campo nuevo con los datos de cada fila, sin quitar `lines`) | `tests/test_orders_commands.py:44,127`, `tests/test_execution_engine_plan.py:728` (comparan el texto de la línea) |
| 1B | RF-40 | Sí: "mostrar" pasaría a ser "contar y mostrar a pedido" (D3) | ídem 1A + pantalla interactiva | ídem |
| 1C | RF-40 | Nada | ídem 1A + lectura de eventos por plan | ídem |
| 2A / 2B / 2C | RF-43, INV-4 | Nada (el motivo sigue obligatorio y sin bloquear). 2A con categoría consultable: campo aditivo del `payload` (D4) | `cli/main.py` (`ask_manual_intervention_reasons`); `tools/execution_engine.py` (`needs_reason` con los eventos y datos del análisis) | tests de T44 de `record_manual_reason` (el contrato no cambia) |
| 3A / 3B / 3C | RF-8 a RF-10, RF-14 a RF-18, INV-2, INV-4 | Nada. 3C: exponer el resultado de cada regla, no solo la primera | `cli/main.py` (`render_order_plan`, `confirm_order_screen`); `tools/execution_engine.py` (`PlanOutcome`: edad del estado y topes como campos) | `tests/test_order_plan_hook.py`, `tests/test_execution_shadow.py` |

**Restricciones que se respetan en las tres:**
- **INV-4:** ninguna pantalla muestra el P0 sistemático ni los registros en paralelo. El bias, el edge y el tier que
  aparecen son los de tu análisis.
- **INV-2 y RF-42:** el cuadro y la revisión de apertura nunca frenan el guardado ni el menú; si algo falla, se
  muestra lo que haya.
- **RF-15:** el ticket dice siempre que la entrada se recalcula al confirmar.
- Los textos que comparan los tests se actualizan junto con la pantalla, en el mismo commit.

**Riesgo de integración (importante).** Hay dos ramas de la spec 003 sin integrar a `main` que tocan esta zona:
`claude/spec-003-t76-continuation-fe1f7f` (T76 completa, el `cleanup` de los 998, cambios en
`core/execution_results.py`) y `8147f73` en `claude/blast-master-confidence-intervals-5d552a` (T76e: `order_plan`
guarda el `detail` del motivo, útil para el "NOT SENT" con su cifra; T76f: Mark Price en vivo, toca `cli/main.py`).
`tasks.md` ya pide reconciliarlas a propósito antes de integrar. **Implementar el rediseño después de esa
integración**, o los cambios de `cli/main.py` chocan.

---

## 5. Decisiones que te tocan

| # | Decisión | Opciones | Mi recomendación |
|---|---|---|---|
| D1 | Los 55 avisos de los planes 998 | (a) Archivarlos con el `cleanup` de T76, ampliado para aceptar una fecha (01-12 y 04-12), con respaldo; (b) convivir con ellos, ya resumidos a una línea por 1A | (a): no son de ningún trade y un aviso que siempre está se deja de leer |
| D2 | Elegir una propuesta por punto | 1A/1B/1C · 2A/2B/2C · 3A/3B/3C | **Decidida el 2026-12-13: 1A con el encabezado de 1B, 2A y 3B (con el caso TP1 = TP2). Ver §6.** |
| D3 | Solo si elegís 1B | Cambiar RF-40 ("una línea por plan" pasa a "a pedido") | No elegir 1B como pantalla única |
| D4 | Motivos de intervención manual | Texto libre (hoy) · lista + nota en el mismo texto · lista como categoría consultable (campo aditivo) | Lista + nota en el mismo texto; la categoría, solo si vas a analizarlas |
| D5 | Idioma de las pantallas | Inglés, como todo el CLI · español solo en estas tres · todo el CLI en español | Inglés por coherencia; cambiar el idioma es otro trabajo |
| D6 | Momento | Antes o después de integrar las ramas de T76 | Después (§4) |
| D7 | Reintentar un plan que sale con motivo al guardar, en modo `confirm` (§6.3, variante 4) | Dejarlo como hoy (sin reintento desde esa pantalla) · agregar "Retry" dentro de los 15 min para los motivos que se reintentan (`stale_data`, `spread_too_wide`, `broker_rejected`) | Agregarlo, pero como cambio de comportamiento aparte, con su RF y su test; no mezclarlo con el rediseño |

Con tus elecciones, el siguiente paso sería agregar el cambio a `tasks.md` de la spec 003 (o abrir una spec chica
propia, porque es UX y la 003 está por cerrarse con T76), y recién ahí tocar código.

---

## 6. Versión final de las propuestas elegidas (2026-12-13)

Elección del usuario: **1A con el encabezado de 1B**, **2A** y **3B**, esta última cubriendo también el caso en que
TP1 y TP2 caen en el mismo precio. Esta sección reemplaza a las recomendaciones de §1.6, §2.6 y §3.6; lo de arriba
queda como registro de las alternativas.

**Dos ajustes respecto de los borradores de arriba, verificados en el código:**
- **Se quita el Tier de todas las pantallas.** El tier sale del Tactical Audit (`tier_setup`), que en una operación
  automática se crea recién en la conciliación (T49). Al guardar o al confirmar todavía no existe. El encabezado usa lo
  que sí está en el análisis desde el guardado: `market_bias` y `calc_edge` (`unified_department`,
  `tools/database.py:104-105`). Las dos cosas son tu juicio manual: INV-4 se respeta.
- **No hay P&L flotante de las posiciones abiertas.** El estado que escribe el programa trae, de cada posición, ticket,
  lado, volumen, precio de apertura, stop y objetivo, pero no el resultado (`PositionStatus`,
  `tools/execution_channel.py:398`). Mostrarlo pediría un cambio en `mt5/`, fuera de este rediseño. Lo que sí hay es el
  resultado de cada mitad cerrada (campo `profit` del evento de cierre), y eso se muestra.

**Convenciones comunes a las tres pantallas** (las mismas en todas, para que se lean igual):

| Elemento | Forma | Color |
|---|---|---|
| Dirección | `▲ BUY` / `▼ SELL` | verde / rojo |
| Análisis | short-id de 8 caracteres, siempre antes del plan: `a9bee595 · plan 20` | normal |
| Necesita tu acción | `⚠` | amarillo |
| Abierta y en regla | `●` | verde |
| No enviada | `✕` | gris (rojo si la bloqueó el sistema y todavía se puede corregir) |
| Cerrada | `✓` | verde |
| Estado de MetaTrader | `● online 3 s` / `● OFFLINE 3 h 12 min` | verde / rojo |
| Horas | hora de Guatemala, `dd-mm HH:MM` | gris |

### 6.1 Panel de apertura: 1A con el encabezado de 1B

**Reglas del panel**

1. **El encabezado va siempre**, en dos líneas: el estado de MetaTrader y los frenos, y los contadores de cada sección
   (la línea de 1B). Un contador en cero va en gris.
2. **Qué es "NEEDS YOU"** (urgente):
   - una intervención manual sin motivo (RF-43);
   - una alerta de regla incumplida (RF-41): sin stop u objetivo, el stop de B fuera de la entrada después de TP1, más
     de una operación por análisis, riesgo sobre el tope;
   - `unreconciled` (cerrada sin coincidencia después de 24 h);
   - un freno activo: kill switch, tope diario o semanal (RF-24, RF-25, RF-53);
   - MetaTrader offline **con** operaciones abiertas o enviadas. Sin nada abierto, offline va solo en el encabezado, en
     amarillo, sin contar como urgencia.
3. **Orden de las secciones, fijo:** NEEDS YOU → OPEN → NOT SENT (últimas 24 h) → CLOSED (todavía sin conciliar). Una
   sección vacía no se dibuja.
4. **Orden dentro de cada sección:** NEEDS YOU, el más viejo primero (lleva más tiempo esperando); OPEN, por cuenta;
   NOT SENT y CLOSED, el más nuevo primero.
5. **Lo técnico** (`report.problems`: los 998 de T76, líneas ilegibles, `symbols.txt` no escrito) va en una línea gris
   al pie, agrupado por causa y con el total. El detalle completo, con `python cli/main.py orders status --technical`.
6. **El Enter antes del menú:** se pide solo si se dibujó el panel. Sin nada que mostrar, una sola línea y directo al
   menú (escenario C).
7. **El comando `orders status`** muestra el mismo panel, sin preguntas.

**Escenario A: hay algo urgente.** Es tu captura de hoy reordenada. Los cinco planes son los reales; la dirección, los
niveles y las horas son ilustrativos.

```
Candle export started in the background: XAUUSD, US500, BTCUSD, USTEC

╭─ Orders · demo 53056544 ────────────────────────────────────── Sun 13-12 07:02 GT ─╮
│ MT5 ● OFFLINE 3 h 12 min    Brakes ● off    Day −0.4% of −3%    Week −1.1% of −6%   │
│ ⚠ 3 need you    ● 2 open    ✕ 0 not sent    ✓ 0 closed                              │
├─ ⚠ NEEDS YOU ───────────────────────────────────────────────────────────────────────┤
│ ! MetaTrader is offline with 2 open operations. The states below are the last known │
│   ones: nothing is checked, fixed or reconciled until MetaTrader is back.           │
│                                                                                     │
│   ACC  ASSET   DIR     ANALYSIS · PLAN        WHAT                     SINCE         │
│   001  US500   ▼ SELL  b4dc5caf · 1000018     stop moved by hand       09-12 07:40   │
│                                               → reason needed                       │
│   001  US500   ▼ SELL  b455bc82 · 1000023     closed, no match in      10-12 13:05   │
│                                               account history (24 h)                │
│   000  XAUUSD  ▲ BUY   a9bee595 · 20          half A closed by hand    11-12 08:14   │
│                                               → reason needed                       │
├─ ● OPEN · last known ───────────────────────────────────────────────────────────────┤
│   ACC  ASSET   DIR     ANALYSIS · PLAN        STATE         ENTRY     STOP      TP1 / TP2         │
│   000  XAUUSD  ▲ BUY   ec3272e6 · 23          both halves   4061.75   4022.00   4101.50 / 4162.00 │
│   002  BTCUSD  ▼ SELL  c2d5d419 · 2000020     both halves   92,410    94,050    90,770 / 88,100   │
├─────────────────────────────────────────────────────────────────────────────────────┤
│ 55 technical notices: events of test plans 998… (T76), not in any journal account.  │
│ Details: python cli/main.py orders status --technical                     [gris]    │
╰─────────────────────────────────────────────────────────────────────────────────────╯
2 operations need a reason.
 > Answer now
   Answer later (they will ask again next time)
```

- La pregunta del final reemplaza la serie de preguntas de hoy: si elegís "Answer now", se abre la tarjeta 2A de cada
  una, en el orden de la sección.
- "last known" en el título de OPEN aparece solo si MetaTrader está offline.
- Si una tabla no cabe en el ancho de la terminal, Rich parte la columna más larga (WHAT o TP1 / TP2) en dos líneas,
  como en el diagrama; nunca corta la columna del análisis.

**Escenario B: nada urgente, con operaciones y planes recientes.** Todo ilustrativo.

```
╭─ Orders · demo 53056544 ────────────────────────────────────── Sun 13-12 07:02 GT ─╮
│ MT5 ● online 3 s    Brakes ● off    Day −0.4% of −3%    Week −1.1% of −6%          │
│ ⚠ 0 need you    ● 2 open    ✕ 3 not sent    ✓ 1 closed                             │
├─ ● OPEN ────────────────────────────────────────────────────────────────────────────┤
│   ACC  ASSET   DIR     ANALYSIS · PLAN     STATE                  ENTRY     STOP      TP1 / TP2         │
│   000  XAUUSD  ▲ BUY   ec3272e6 · 23       both halves            4061.75   4022.00   4101.50 / 4162.00 │
│   002  BTCUSD  ▼ SELL  c2d5d419 · 2000020  TP1 hit · B at entry   92,410    92,410    — / 88,100        │
├─ ✕ NOT SENT · last 24 h ───────────────────────────────────────────────────────────┤
│   ACC  ASSET   DIR     ANALYSIS · PLAN     SAVED   WHY                                  │
│   001  US500   ▲ BUY   5e1c0a77 · 1000024  07:05   Spread too wide: 0.62, cap 0.50      │
│   000  XAUUSD  ▼ SELL  3f0b91c2 · 26       06:58   Lot below minimum: 1% buys 0.018 lots,│
│                                                    needs 0.02 (2 × 0.01)                │
│   003  USTEC   ·       77aa21b0 · 3000031  06:40   Choppy: no direction, no order  [gris]│
├─ ✓ CLOSED · reconciling ────────────────────────────────────────────────────────────┤
│   000  XAUUSD  ▲ BUY   1b2c3d4e · 22       closed: target   A +79.50 · B +200.50 = +280.00 USD │
╰─────────────────────────────────────────────────────────────────────────────────────╯
Press Enter to open the menu...
```

**Escenario C: nada que mostrar.** Sin panel y sin Enter: una línea y el menú.

```
Orders: nothing open or pending · MT5 ● online 3 s · brakes off
```

**Texto de los motivos de "NOT SENT".** Hoy la línea dice el código (`not sent: spread_too_wide`). La propuesta es un
texto corto con la cifra que lo causó, sacado del `detail` que el cálculo ya arma. El código sigue disponible en
`orders status --technical`.

| Código | Texto en pantalla | Tipo |
|---|---|---|
| `stale_data` | MetaTrader data too old: `<edad>` s (limit 60 s) | bloqueo del sistema, se puede reintentar |
| `spread_too_wide` | Spread too wide: `<spread>`, cap `<tope>` | bloqueo del sistema, se puede reintentar |
| `broker_rejected` | Rejected by the broker: `<código del broker>` | bloqueo del sistema, se puede reintentar |
| `market_closed` | Market closed | final |
| `lot_below_minimum` | Lot below minimum: 1% buys `<x>` lots, needs `<mín>` | final |
| `max_exposure` | Already 3 analyses open | final |
| `daily_loss_cap` / `weekly_loss_cap` | Daily / weekly loss cap reached: `<x>%` | final (freno) |
| `kill_switch` | Kill switch on | final (freno) |
| `level_already_touched` | Target or stop already touched since the analysis | final |
| `touch_unknown` | No 1-minute candles to check the levels | final |
| `instruction_expired` | MetaTrader never picked up the order | final |
| `send_failed` | The order could not be written to the channel | final |
| `already_processed` | Another plan of this analysis is already open | final |
| `confirmation_expired` | Not confirmed within 15 min | tu decisión (por tiempo) |
| `declined_by_operator` | Declined by you | tu decisión |
| `contract_mismatch`, `symbol_not_verified`, `clock_not_verified`, `not_demo_account` | Asset or account not verified: `<detalle>` | configuración |
| `choppy`, `no_levels`, `levels_contradict_direction`, `backdated`, `test_session`, `suggest_mode` | No order by rule: `<motivo>` | por regla, en gris tenue |

Los planes "por regla" (un análisis Choppy, por ejemplo) se listan en gris tenue al final de la sección: no son
fallas, pero RF-40 pide una línea por plan.

### 6.2 Intervención manual: 2A

**Reglas**

1. Una tarjeta por operación pendiente, con `n of N` en el título, en el orden de NEEDS YOU (la más vieja primero).
2. La tarjeta se arma con los eventos `manual_intervention` de ese plan (acción, mitad, precio, volumen, resultado,
   stop y objetivo nuevos, hora) y con tres datos del análisis (`market_bias`, `calc_edge`, hora del guardado).
3. La lista de motivos cambia según lo que se tocó: un **cierre** o una **modificación** del stop u objetivo.
4. **"Answer later"** es una opción explícita: no deja nada anotado y la tarjeta vuelve en la próxima apertura (RF-43:
   obligatorio pero nunca bloquea). Ya no hay "Enter vacío".
5. **Qué se guarda:** el mismo evento `manual_reason` de hoy, con el motivo elegido y la nota en el texto de `reason`
   (`"Took profit before TP1 — rechazo en 4088"`). Sin cambio de esquema. Guardarlo además como categoría consultable es
   la decisión D4.
6. Después de contestar, una línea de confirmación y la tarjeta siguiente.

**Variante 1: cerraste una mitad a mano** (ilustrativo: la mitad A de `a9bee595`)

```
╭─ Manual intervention · 1 of 2 ─────────────────────────────────────────────────╮
│  XAUUSD  ▲ BUY    a9bee595 · plan 20 · account 000                              │
│  Bias Bullish · Edge +0.62 · analysis saved 11-12 06:58 GT                      │
├─ WHAT CHANGED ─────────────────────────────────────────────────────────────────┤
│           PLANNED            BY HAND                        WHEN (GT)           │
│  Half A   TP1  4101.50   →   closed at 4088.20               11-12 08:14         │
│                              0.02 lots · +52.90 USD (+0.67 R of the half)       │
│  Half B   TP2  4162.00       untouched · still open · stop 4022.00              │
╰─────────────────────────────────────────────────────────────────────────────────╯
Why did you close it?
 > Took profit before TP1
   Cut the loss before the stop
   News or event risk
   Thesis invalidated
   Execution error (wrong click)
   Other (write it)
   Answer later
Note (optional, Enter to skip): rechazo en 4088 en 5M
✓ Reason recorded for plan 20.
```

**Variante 2: moviste el stop o el objetivo** (ilustrativo: `b4dc5caf`)

```
╭─ Manual intervention · 2 of 2 ─────────────────────────────────────────────────╮
│  US500   ▼ SELL   b4dc5caf · plan 1000018 · account 001                         │
│  Bias Bearish · Edge −0.48 · analysis saved 09-12 06:52 GT                      │
├─ WHAT CHANGED ─────────────────────────────────────────────────────────────────┤
│           PLANNED            BY HAND                        WHEN (GT)           │
│  Half A   stop 6052.40   →   stop 6041.00  (risk −0.38 R)    09-12 07:40         │
│  Half B   stop 6052.40   →   stop 6041.00  (risk −0.38 R)    09-12 07:40         │
│           targets unchanged: TP1 5992.40 · TP2 5978.00                          │
╰─────────────────────────────────────────────────────────────────────────────────╯
Why did you move it?
 > Moved the stop to protect profit
   Widened the stop
   Moved the target
   News or event risk
   Execution error (wrong click)
   Other (write it)
   Answer later
```

- `(risk −0.38 R)` es cuánto se achicó (o, con signo positivo, se agrandó) la distancia al stop, en unidades del plan.
  Ayuda a ver de un golpe si el cambio protegió o expuso más.
- Si se cerraron las dos mitades a mano, las dos filas dicen "closed at …" y se suma una línea con el total.

### 6.3 Plan de orden: 3B, escalera de precios

**Reglas**

1. **Los precios van de mayor a menor, de arriba hacia abajo, como en el gráfico.** En una compra, TP2 queda arriba y
   el stop abajo; en una venta, al revés. Así la escalera se lee igual que MetaTrader.
2. **Cada nivel dice quién cierra ahí y qué pasa:** la mitad, los lotes, el resultado de ese tramo y el total
   acumulado, en USD, % del balance y R (R sobre el riesgo total de la orden).
3. **El espaciado es proporcional, aproximado:** una fila vacía cada 0.5 R de distancia, entre 1 y 6 filas. No es a
   escala exacta (no cabe en una terminal), pero se nota la asimetría.
4. **Debajo de la escalera:** 1R, el riesgo contra el tope de 1%, y una barra de estado del sistema (MetaTrader,
   mercado, spread, exposición, frenos). Cada punto en verde o rojo.
5. **La entrada se marca como recalculada al confirmar** (RF-15). Después de enviar, una línea dice qué cambió.
6. **TP1 = TP2 (RF-9):** una sola línea de objetivo, sin el paso intermedio (ver variante 3).

**Variante 1: compra con dos objetivos** (XAUUSD; los números de §3.2)

```
╭─ Order plan 24 · XAUUSD ▲ BUY ─────────────────────────────────── confirm mode ─╮
│  a9bee595 · account 000 · Bias Bullish · Edge +0.62                              │
│                                                                                  │
│   TP2    4162.00 ──●  B 0.02 closes   +200.50   total +280.00  +1.29%  +1.76 R   │
│                    │                                                             │
│                    │                                                             │
│                    │                                                             │
│   TP1    4101.50 ──●  A 0.02 closes    +79.50   total  +79.50  +0.37%  +0.50 R   │
│                    │                  then B's stop moves to entry: B risks 0    │
│                    │                                                             │
│ ▶ ENTRY  4061.75 ══╡  0.04 lots = A 0.02 + B 0.02   (re-priced when you confirm)  │
│                    │                                                             │
│                    │                                                             │
│   STOP   4022.00 ──✕  A+B 0.04 close  −159.00   total −159.00  −0.73%  −1.00 R   │
│                                                                                  │
│  1R = 39.75 · risk 159.00 of the 217.00 cap (1% of 21,700.00)                    │
├──────────────────────────────────────────────────────────────────────────────────┤
│  ● MT5 online 3 s  ● market open  ● spread 0.19 ≤ 0.24  ● open 1 of 3             │
│  ● day −0.4% of −3%  ● week −1.1% of −6%  ● kill switch off                       │
╰──────────────────────────────────────────────────────────────────────────────────╯
Expires 07:14 GT (14 min left)
Send this order to MetaTrader?
 > Confirm and send
   Decline
```

Después de confirmar (RF-15 recalcula entrada, 1R, tamaño y TP1 al precio de ese momento):

```
✓ Sent · plan 24 · entry 4061.75 → 4062.05 · TP1 4101.50 → 4102.10 · lots 0.04 (unchanged)
```

**Variante 2: venta con dos objetivos** (BTCUSD, ilustrativo: balance 21,700.00, contrato 1, paso 0.01; entrada
92,410.00, stop 94,050.00 → 1R = 1,640.00; tamaño 217 / 1,640 = 0.132 → 0.12 lotes)

```
╭─ Order plan 2000031 · BTCUSD ▼ SELL ───────────────────────────── confirm mode ─╮
│  c2d5d419 · account 002 · Bias Bearish · Edge −0.55                              │
│                                                                                  │
│   STOP  94,050.00 ──✕  A+B 0.12 close  −196.80   total −196.80  −0.91%  −1.00 R  │
│                     │                                                            │
│                     │                                                            │
│ ▶ ENTRY 92,410.00 ══╡  0.12 lots = A 0.06 + B 0.06   (re-priced when you confirm) │
│                     │                                                            │
│                     │                                                            │
│   TP1   90,770.00 ──●  A 0.06 closes    +98.40   total  +98.40  +0.45%  +0.50 R  │
│                     │                  then B's stop moves to entry: B risks 0   │
│                     │                                                            │
│                     │                                                            │
│                     │                                                            │
│                     │                                                            │
│   TP2   88,100.00 ──●  B 0.06 closes   +258.60   total +357.00  +1.65%  +1.81 R  │
│                                                                                  │
│  1R = 1,640.00 · risk 196.80 of the 217.00 cap (1% of 21,700.00)                 │
├──────────────────────────────────────────────────────────────────────────────────┤
│  ● MT5 online 2 s  ● market open  ● spread 12.0 ≤ 30.0  ● open 2 of 3             │
│  ● day −0.4% of −3%  ● week −1.1% of −6%  ● kill switch off                       │
╰──────────────────────────────────────────────────────────────────────────────────╯
```

**Variante 3: TP1 y TP2 en el mismo precio (RF-9).**

*Cuándo pasa.* El cálculo pone TP1 a 1R de la entrada. Si tu validación está **a 1R o más cerca**, TP1 quedaría en
la validación o más allá. Entonces las dos mitades van a la validación, sin cierre parcial
(`core/order_plan.py:119-121`: `partial` es falso cuando TP1 no queda antes de la validación). El programa hace lo
mismo con el precio real del llenado (`BmFirstTarget`, `mt5/include/BlastMaster/Trade.mqh:205`). Consecuencias para
la pantalla:
- hay **un solo objetivo** y **solo dos resultados posibles**: el stop o el objetivo;
- **no hay paso a breakeven**: las dos mitades cierran juntas, así que no hay stop de B que mover (RF-30 no aplica);
- **el objetivo está a 1R o menos**: la ganancia posible es igual o menor que el riesgo. La pantalla lo dice en
  amarillo, sin bloquear nada (la spec no lo prohíbe).

`PlanOutcome` no trae el indicador `partial`; la pantalla lo deduce de `tp_a == tp_b`, la misma comparación que usa el
programa.

Ejemplo (ilustrativo): XAUUSD, compra; entrada 4061.75, stop 4022.00 (1R = 39.75); validación 4090.00, a 28.25 = 0.71 R.
Tamaño 0.04. Si gana: 0.04 × 28.25 × 100 = +113.00 USD (+0.52%, +0.71 R).

```
╭─ Order plan 27 · XAUUSD ▲ BUY ─────────────────────────────────── confirm mode ─╮
│  5d7e2a10 · account 000 · Bias Bullish · Edge +0.41                              │
│                                                                                  │
│   TP1 = TP2  4090.00 ──●  A+B 0.04 close together  +113.00  +0.52%  +0.71 R      │
│                        │                                                         │
│ ▶ ENTRY      4061.75 ══╡  0.04 lots = A 0.02 + B 0.02   (re-priced when you confirm)│
│                        │                                                         │
│                        │                                                         │
│   STOP       4022.00 ──✕  A+B 0.04 close           −159.00  −0.73%  −1.00 R      │
│                                                                                  │
│  ⚠ Single target: your validation is 0.71 R away (closer than 1 R), so both      │
│    halves close there. No partial close and no stop move. Reward < risk.          │
│                                                                                  │
│  1R = 39.75 · risk 159.00 of the 217.00 cap (1% of 21,700.00)                    │
├──────────────────────────────────────────────────────────────────────────────────┤
│  ● MT5 online 3 s  ● market open  ● spread 0.19 ≤ 0.24  ● open 1 of 3             │
│  ● day −0.4% of −3%  ● week −1.1% of −6%  ● kill switch off                       │
╰──────────────────────────────────────────────────────────────────────────────────╯
```

- Si la validación cae **exactamente** a 1R, la pantalla es la misma, con `+1.00 R` y el aviso "Reward = risk" en vez
  de "Reward < risk".
- Al confirmar, la entrada se recalcula (RF-15) y la distancia a la validación puede cambiar: un plan con dos
  objetivos al guardar puede pasar a uno solo al confirmar, o al revés. La línea "✓ Sent" lo dice
  (`targets: 2 → 1 (TP1 = TP2 = 4090.00)`).

**Variante 4: no se envía** (ilustrativo: MetaTrader cerrado al guardar → `stale_data`)

```
╭─ Order plan 28 · XAUUSD ▼ SELL ──────────────────────────────────────── NOT SENT ─╮
│  3f0b91c2 · account 000 · Bias Bearish · Edge −0.48                               │
│                                                                                   │
│  ✕ MetaTrader data too old: last status 3 h 12 min ago (limit 60 s)      [rojo]   │
│    Open MetaTrader with the program on the XAUUSD chart.                          │
│                                                                                   │
│   What it would have been:                                             [gris]     │
│   STOP   4089.10 ──✕  −0.86%      ENTRY 4058.10      TP1 4027.10 · TP2 3990.00    │
├───────────────────────────────────────────────────────────────────────────────────┤
│  ● MT5 OFFLINE  ● market open  ? spread  ● open 1 of 3  ● day −0.4%  ● week −1.1%  │
╰───────────────────────────────────────────────────────────────────────────────────╯
The analysis is saved. No order was sent.
```

- Con el plan rechazado, la escalera se reduce a una línea gris ("would have been"): lo importante es el motivo y qué
  hacer.
- **Ojo, comportamiento de hoy:** en modo `confirm`, si el plan sale con motivo **al guardar**, la pantalla de
  confirmación no se abre y no hay forma de reintentar desde ahí; solo se reintenta si el envío falla **después** de
  confirmar (`order_plan_after_save()`, `cli/main.py:3314-3317`). Por eso este diagrama no ofrece "Retry". Agregarlo
  cambia el comportamiento, no solo la presentación: es la decisión D7.

### 6.4 Lo que se toca para implementar esta versión

| Pantalla | Funciones | Datos nuevos para la pantalla | Tests a actualizar |
|---|---|---|---|
| 6.1 | `show_order_status_on_open`, `order_status_lines`, `orders_status_text` (`cli/main.py`) | `OpeningReport`: una fila estructurada por plan (cuenta, activo, dirección, short-id, plan, estado, niveles, hora, resultado por mitad si cerró) y los `problems` agrupados por causa. `lines` se queda. | `tests/test_orders_commands.py:44,127`, `tests/test_execution_engine_plan.py:728` |
| 6.2 | `ask_manual_intervention_reasons` | `needs_reason`: los eventos `manual_intervention` del plan, el plan (niveles) y `market_bias`, `calc_edge`, `saved_at` del análisis | tests nuevos de la tarjeta; `record_manual_reason` no cambia |
| 6.3 | `render_order_plan`, `confirm_order_screen` | `PlanOutcome`: edad del estado de MetaTrader, spread y su tope, topes como campos, `market_bias`/`calc_edge`. Escenarios: aritmética de presentación sobre los campos que ya tiene (sin tocar `core/order_plan.py` ni `core/math_engine.py`) | `tests/test_order_plan_hook.py`, `tests/test_execution_shadow.py`, y casos nuevos: compra, venta, TP1 = TP2 a 0.71 R y a 1 R exacto, no enviado |

Lo que **no** cambia: el cálculo del plan, las reglas de envío, los estados de RF-40, el programa de MetaTrader, el
esquema de las DBs y los textos que comparan las pruebas del pre-registro.
