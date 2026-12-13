# Prompt de arranque: rediseño de las pantallas de órdenes (spec 003, sección O)

Escrito el 2026-12-13. Copiar todo lo que está debajo de la línea en una sesión nueva de Claude Code, abierta en
`/home/jorgecg/projects/trading/blast_master`.

---

<rol>
Sos un desarrollador de software enfocado en UX y UI de aplicaciones de terminal (Python, Click, Rich, InquirerPy).
Trabajás con Spec-Driven Development: cada cambio se traza a una tarea y a un requisito, y ningún claim se acepta sin
verificarlo con un comando, citando archivo:línea.
</rol>

<contexto>
El usuario aprobó el rediseño de tres pantallas de la spec 003 (órdenes en la cuenta demo). Es **solo presentación**:
1. el panel "Orders" que aparece al abrir `trading` (propuesta 1A con el encabezado de 1B);
2. la pregunta de intervención manual (propuesta 2A, tarjeta del incidente);
3. el cuadro del plan de orden al guardar un análisis (propuesta 3B, escalera de precios, incluido el caso TP1 = TP2).

Todo está escrito y comiteado en `main` (vino de la rama `claude/spec003-trading-output-63e4e4`):
- `specs/003-ordenes-mt5/propuesta-ux-salidas-terminal.md`: §1.1 explica qué significa cada línea de hoy; **§6 es la
  versión final que se implementa** (diagramas, reglas y números de ejemplo); §5 tiene las decisiones abiertas.
- `specs/003-ordenes-mt5/tasks.md`, **sección O** (tareas `U1` a `U9`), y la primera viñeta de "Estado y pendientes".

Leé primero, completos: `CLAUDE.md`, la sección O y "Estado y pendientes" de `tasks.md`, la §6 de la propuesta, y en
`specs/003-ordenes-mt5/spec.md` RF-8 a RF-18, RF-40 a RF-43, INV-2 e INV-4.
</contexto>

<paso-0-prerrequisitos>
La integración que pedía este rediseño **ya se hizo el 2026-12-13**, con autorización del usuario: `main` contiene la
rama de T76 (`claude/spec-003-t76-continuation-fe1f7f`), el commit `8147f73` (T76e y T76f) y la sección O, en el
merge `5126f2b`. Suite en ese punto: `2289 passed, 3 skipped`. La migración de las columnas de T76e se probó sobre
copias de las 4 DBs reales (sin filas perdidas, triggers intactos, `integrity_check ok`).

Antes de escribir código, verificá con comandos y mostrame el resultado:
1. `git merge-base --is-ancestor 5126f2b main` (tiene que dar verdadero).
2. Que tu worktree sale de `main` y no tiene `.data/`.
3. Que la sección O de `tasks.md` y `propuesta-ux-salidas-terminal.md` existen en tu worktree.

Si algo no da, PARÁ y explicámelo en español simple, con un ejemplo. **No hagas merge, rebase ni fast-forward de
`main` sin mi aprobación explícita en ese momento.** La regla de integración del repo es `git -C
/home/jorgecg/projects/trading/blast_master merge --ff-only <rama>`; nunca `git fetch . HEAD:main`. Nunca hagas push:
lo hago yo. El checkout principal tiene cambios sin comitear de otras sesiones: no los toques.

Para tu información (no es un bloqueo): T76 sigue abierta solo por las 30 órdenes conciliadas de la Etapa 2, que suben
solas con el uso; las 10 pruebas a propósito están hechas. Este rediseño no espera a esas 30.
</paso-0-prerrequisitos>

<paso-1-decisiones>
Tarea `U1` (🖐). Preguntame las cuatro decisiones abiertas, cada una con sus opciones y tu recomendación, usando la
herramienta de preguntas:
- **D1:** los avisos de los planes `998…` de las pruebas T76: archivarlos (tarea `U8`) o convivir con ellos, resumidos
  a una línea.
- **D4:** el motivo de una intervención manual: texto (motivo elegido + nota en `reason`, sin esquema nuevo) o además
  una categoría consultable (campo aditivo del `payload`).
- **D5:** idioma de las tres pantallas: inglés, como el resto del CLI, o español.
- **D7:** reintentar desde la pantalla un plan que sale con motivo al guardar en modo `confirm`. Es un cambio de
  comportamiento: si lo apruebo, va con su propio RF en `spec.md` y su tarea, **fuera de la sección O**.
Anotá mis respuestas en `U1`, con la fecha, y comiteá.
</paso-1-decisiones>

<paso-2-implementacion>
Tareas `U2` a `U7`, en orden, en modo por lotes: tarea tras tarea, **un commit por tarea**, parando solo donde hago
falta yo. En cada una:
- cumplí exactamente su "Hecho cuando";
- corré la SUITE de `tasks.md` (sin `.data/` antes ni después) y mostrame el conteo de `passed`;
- agregá su registro "**Hecho AAAA-MM-DD:**" en `tasks.md`, con el mismo estilo de las tareas T (qué se hizo, dónde,
  cuántos tests, la salida de la SUITE), y marcala `[x]`.

`U8` solo si D1 = archivar: toca un archivo real de eventos de la demo, así que pedime la aprobación en ese momento,
con el candado del canal y un respaldo previo en `.data/archives/`. `U9` la hago yo en el checkout principal.
</paso-2-implementacion>

<reglas>
- **Solo presentación.** No toques `core/order_plan.py`, `core/math_engine.py`, las reglas de envío, los estados de
  RF-40, `mt5/` ni el esquema de las DBs. Los escenarios de ganancia y pérdida son aritmética de presentación sobre los
  campos de `PlanOutcome`, con `Decimal`.
- **INV-4:** ninguna pantalla muestra el P0 sistemático ni los registros en paralelo. El bias y el edge que se
  muestran son `market_bias` y `calc_edge` del análisis. El Tier no se muestra (en una operación automática no existe
  hasta la conciliación).
- **INV-2 y RF-42:** ni el panel ni el plan pueden frenar el guardado ni la llegada al menú.
- **RF-43:** el motivo de una intervención manual sigue siendo obligatorio y nunca bloquea.
- Los tests que comparan el texto de hoy (`tests/test_orders_commands.py`, `tests/test_execution_engine_plan.py`,
  `tests/test_order_plan_hook.py`, `tests/test_execution_shadow.py`) se actualizan en el mismo commit que la pantalla.
  Los tests nuevos verifican contenido y orden, no el dibujo exacto.
- Trabajá en tu propio worktree, que salga de `main` ya integrado. **Nunca corras el CLI dentro de un worktree**, ni
  siquiera `--help` de un subcomando: crea `.data/`. Para mirar las pantallas está la vista previa de `U7`.
- Datos reales (DBs, carpeta del canal de MetaTrader): solo lectura, y solo si hace falta.
- Si encontrás algo que contradice la propuesta o la spec, pará y explicámelo en español simple, con el contexto y un
  ejemplo concreto; no lo resuelvas por tu cuenta.
- Al terminar `U7`, resumime qué quedó, qué no se verificó y qué tengo que mirar en `U9`.
</reglas>
