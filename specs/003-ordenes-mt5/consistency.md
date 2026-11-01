---
verdict: APPROVED
---
# Consistencia — Spec 003 (F6)

- **Fecha:** 2026-10-28. **Primera pasada:** `BLOCKED` (K1 a K5). **Segunda pasada, el mismo día:** `APPROVED`
  (ver "Resolución" y "Segunda pasada" al final).
- **Revisado:** `spec.md` (`1bf527c`), `plan.md` (`3808271`), `tasks.md` (`3818813`), `docs/constitution.md`
  (`3808271`), `specs/INDEX.md` y la spec 002.
- **Método:** solo lectura. C1, C2 y C3 con un script que expande los grupos de RF ("RF-23 a RF-26"); C4 a C9 leyendo
  tarea por tarea.

## Resultado por comprobación

| # | Comprobación | Resultado | Detalle |
|---|---|---|---|
| C1 | Cobertura RF → plan | OK | Los 63 RF aparecen en `plan.md` §8 |
| C2 | Cobertura RF → tareas | OK | Los 63 RF tienen al menos una tarea; la tabla de trazabilidad coincide con las etiquetas de cada tarea |
| C3 | Tareas huérfanas | OK | T1 es andamiaje; T19, T57 y T73 citan NFR; T70 cita "Dependencias" (ver O1) |
| C4 | Orden de dependencia | **FALLO** | K1, K3 |
| C5 | "Hecho cuando" ejecutable | **FALLO** | K2, K4 |
| C6 | Constitución | **FALLO** | K3 (principio 5) |
| C7 | Duplicación de requisitos | OK | Los pares parecidos (RF-19 y RF-28, RF-6 y RF-28, RF-53 y RF-28) son el mismo control en blast_master y en el programa automático, a propósito |
| C8 | Datos sin ubicación | **FALLO** | K5 |
| C9 | Colisión entre specs | OK, con una observación | O4 |

## Hallazgos críticos

### K1 — T15 depende de una regla que llega en T25 (C4; origen: tareas)

T15 dice: "escribe `symbols.txt` con los activos verificados". La regla que decide qué activo está verificado
(contrato `VERIFICADO` y reloj verificado) es T25, que va después. Como está escrita, T15 no se puede terminar sin
adelantar T25.

### K2 — T58 y T60 se comprueban con comandos del CLI, que no se pueden correr en el worktree (C5; origen: tareas)

T58 ("`orders deploy-ea` muestra la compilación con 0 errores") y T60 ("`orders status` lee el estado…") usan el CLI.
CLAUDE.md prohíbe correr el CLI dentro de un worktree, incluso con un subcomando: el callback del grupo llama a
`get_active_engine()` y crea `.data/` en la carpeta actual (`cli/main.py:1138-1140`). Eso rompe la regla de correr
los tests sin `.data/`. Ninguna tarea dice cuándo llega el código al checkout principal, el único lugar donde el CLI
se puede correr.

### K3 — No está fijado que la migración con las tres puertas (T73) ocurra antes de que el código llegue al checkout principal (C4, C6; origen: tareas y plan §7)

NFR-1 y el principio 5 exigen que toda escritura en una DB real pase por una copia de prueba, un backup y una
aprobación. `init_db` migra cada DB al abrirla. Si la rama se integra al checkout principal y el operador abre
`trading` antes de T73, el shim agrega las tablas y columnas nuevas a las cuatro DBs reales sin ninguna de las tres
puertas. Las tareas no tienen un paso de integración, ni una regla de orden entre ese paso y T73. La spec 002 tuvo el
mismo riesgo y lo resolvió con N41.

### K4 — El criterio de T66 no define qué casos se prueban (C5; origen: tareas)

T66 dice: "cada caso que el probador permita deja su evento". No dice cuáles de los siete casos (deslizamiento,
llenado parcial, rechazo, stop, objetivo final, intervención manual, cierre forzado) se pueden reproducir en el
probador. Sin esa lista, no se puede decidir si la tarea está hecha.

### K5 — Tres datos sin ubicación en el modelo de datos (C8; origen: plan §2)

- el calendario histórico de órdenes que `tools/golden_master.py` arma para el probador (T67);
- el archivo con el resultado del probador que se compara contra la simulación (T67);
- los CSV por activo que escribe `windows_export/measure_spread.py` (plan §3.10, T68).

El plan dice qué contienen, pero no dónde viven. La carpeta compartida de MetaTrader y `.data/` son dos opciones con
reglas distintas: la primera la ven todas las instalaciones de MetaTrader, la segunda entra en el backup.

## Observaciones (no críticas)

- **O1 (C3):** T70 no cita un RF; cubre dos dependencias declaradas de la spec: la comisión por lote, que entra en
  RF-10, y el stop y el objetivo adjuntos en una orden a mercado, de RF-29 (T24 del plan).
- **O2 (C4):** T26 (exposición) y T32 (criterios de etapa) se pueden hacer como funciones puras sobre datos de
  prueba. La lectura de las DBs llega en T34 y la conciliación en T49. Como están escritas ("en las cuentas de
  `REAL_ACCOUNTS`", "30 órdenes conciliadas") admiten las dos lecturas.
- **O3 (C4):** el plan (§4.1) tiene los subcomandos `orders deploy-ea` y `orders spread-report`. T45 crea cinco
  subcomandos y no los incluye, y ninguna otra tarea dice que los crea.
- **O4 (C9):** INV-7 de la spec 002 ("los mismos campos en el mismo orden en `flow_new_analysis`") queda reemplazado
  en los modos `confirm` y `auto` por RF-17 de esta spec, que lo declara (INV-1). El texto de la spec 002 no lo
  anota.
- **O5:** el plan agrega el motivo `unsupported_version` (§2.4, §4.2), que no está en la tabla "Motivos sin orden" de
  la spec, y esa tabla dice que todo plan sin orden guarda uno de sus motivos.
- **O6:** INV-3 (no cambiar `calc_edge`, bias, tier ni gates) e INV-6 (`MetaTrader5` fuera de `requirements.txt`) no
  tienen una tarea propia; solo los cubre la validación final (T75).
- **O7 (herramienta):** `sdd_state.py` considera cerrada una spec solo con `verdict: SPEC_CUMPLIDA`, y la spec 002
  usa `verdict: pass`. Por eso informa la 002 como activa. **Actualización 2026-10-28:** sí afectó: la compuerta de
  F7 no dejaba empezar esta spec. Con la aprobación del usuario se parcheó `sdd_state.py` (fuera del repo) para
  aceptar también `pass`.

## Veredicto

`BLOCKED` por cinco fallos críticos (K1 a K5). Vuelven a su fase de origen: K1, K2 y K4 a las tareas; K3 a las tareas
y al plan (§7); K5 al plan (§2). Las correcciones las decide el usuario.

## Resolución (2026-10-28), aprobada por el usuario

- **K1:** T15 escribe `symbols.txt` con la lista que recibe; T25 decide qué activo está verificado y arma la lista.
- **K2:** T58 y T60 se comprueban con programas sueltos (`python -m tools.ea_deploy`,
  `python -m tools.execution_channel status`), que no abren blast_master. Regla nueva en las convenciones de
  `tasks.md`: ninguna tarea corre el CLI en `WT`. T15 crea el programa suelto de estado.
- **K3:** T73 migra las cuatro DBs reales con un programa suelto (`tools/migrate_execution_schema.py`, con su propio
  test) y las tres puertas; tarea nueva **T73b 🖐**: integrar la rama al checkout principal solo después de T73. Regla
  nueva en las convenciones de `tasks.md`, decisión T30 y paso 6 de §7 en el plan.
- **K4:** T66 lista los casos del probador (stop, objetivo final, primer objetivo con el stop movido,
  `breakeven_missed`, rechazo por tamaño) y los que quedan para el programa simulado; la intervención manual se suma a
  las pruebas a propósito de la Etapa 2 (**cambio en la spec, RF-59**, aprobado).
- **K5:** plan §2.6 y §3.10: el golden master vive en `Common\Files\BlastMaster\tester\` (con un resumen sin ids
  en `exploracion/`); los resúmenes del spread en `MT5Exports\_spread\<corrida>\` y el reporte en
  `exploracion/spread_<fecha>.md`. T67 y T68 citan esas ubicaciones.
- **O1:** T70 cita RF-10 y RF-29. **O2:** T26 y T32 aclaran que son funciones puras sobre lo que reciben. **O3:** el
  plan saca los subcomandos `orders deploy-ea` y `orders spread-report` y lista los programas sueltos en §4.1.
  **O4:** nota en INV-7 de la spec 002. **O5:** motivo `unsupported_version` en la tabla de la spec (**cambio en la
  spec**, aprobado). **O6:** T41 exige que los tests de los gates y del edge pasen sin cambios (INV-3) y T56 verifica
  que `MetaTrader5` no está en `requirements.txt` (INV-6). **O7:** sin cambios; es de la herramienta, no del repo.

## Segunda pasada (2026-10-28)

| # | Comprobación | Resultado | Detalle |
|---|---|---|---|
| C1 | Cobertura RF → plan | OK | 63 de 63 (script) |
| C2 | Cobertura RF → tareas | OK | 63 de 63; la tabla de trazabilidad coincide con las etiquetas (script) |
| C3 | Tareas huérfanas | OK | 76 tareas; todas citan RF, INV o NFR, o son andamiaje (T1) o la validación (T75) |
| C4 | Orden de dependencia | OK | T15 antes de T25; T73 antes de T73b; los programas sueltos los crea la tarea que los usa o una anterior |
| C5 | "Hecho cuando" ejecutable | OK | Ninguna comprobación corre el CLI en `WT`; T66 tiene su lista de casos |
| C6 | Constitución | OK | Principio 5: migración con las tres puertas antes de la integración (T73, T73b) |
| C7 | Duplicación de requisitos | OK | Sin cambios respecto de la primera pasada |
| C8 | Datos sin ubicación | OK | Golden master y spread con ubicación en el plan §2.6 |
| C9 | Colisión entre specs | OK | INV-7 de la spec 002 anotado |

Veredicto: `APPROVED`. Se puede pasar a F7, una tarea por turno, empezando por T1.
