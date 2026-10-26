# Simulación de las Reglas 1+2 (13 al 19-10-2026)

Código exploratorio que produjo la evidencia de la §1.1 de
`docs/prompts/2026-10-22-spec-003-ordenes-mt5.md`. En la spec 003 es la **referencia** (oráculo) contra la que se
comparan la calculadora de órdenes (§8.3) y el golden master del EA (§6). **No es código de producción:** nada del
repo lo importa, `pytest` no lo recolecta (`pytest.ini`: `testpaths = tests`) y tiene rutas fijas.

## Cómo se recuperó (2026-10-26)

Los scripts vivían en scratchpads de las sesiones del worktree `sad-grothendieck-8cac1f`, ya borrados. Se
reconstruyeron desde las transcripciones de esas sesiones (`7c934fd5`, `854e2b48`, `6c9493a1`, `c3810461`,
`352052d4`), repitiendo en orden de hora cada `Write`/`Edit` y cada `cat > x.py <<'EOF'` sobre un `.py` del
scratchpad, más los dos `sed -i` que modificaron scripts después de escritos:
- `validate.py` (2026-10-13 12:40): agrega `sys.path.insert` en la línea 1;
- `escalas.py` (2026-10-16 21:23): `take = rem if (k == len(steps)-1 and evp_mode != "final") else frac`.

Las copias entre scratchpads (`cp`) fueron copias simples, sin cambios. Ningún otro comando modificó estos archivos.

Hay dos versiones del motor, con la **misma lógica de Reglas 1+2** (la v2 solo reordena `mgmt()`: `b < t` y
`b == t` pasan a `b <= t`, que devuelven lo mismo) y distinta API:

| Carpeta | Motor | Lee | Scripts |
|---|---|---|---|
| `v1_2026-10-13/` | `sim_lib.py` del 13-10 (`SELECTORS`, `is_past`) | `dataset.pkl` (XAU + BTC, 97 análisis) | `build_dataset.py`, `run_all.py` (v1), `validate.py`, `gap.py`, `robust.py` |
| `v2_2026-10-16/` | `sim_lib.py` del 16-10 (`BASE_SELECTORS`, `HYP_SELECTORS`) | `dataset_all.pkl` (4 activos) | el resto |

## Verificación (2026-10-26)

Se volvieron a correr los scripts principales de la v2 sobre las DBs y el banco de velas actuales (`mode=ro`), con
dos cambios para que la comparación fuera justa y para no tocar la medición prospectiva del P0:
1. se descartan los análisis con ancla posterior a `POPULATION_START` (2026-10-09 17:00 GT) **antes** de calcular
   nada;
2. el camino de velas se corta en 2026-10-16 12:00 GT, la hora de la corrida original.

| Cifra de la §1.1 | Script | Resultado |
|---|---|---|
| Reglas 1+2 con el edge manual: 62 trades, +33.6R, PF 3.10, DD 4.3; 113 análisis | `run_all.py` | Idéntico en todas las columnas simuladas, incluidos los intervalos bootstrap |
| Mismos 39 análisis: real +4.46R contra simulación +11.90R; 40 trades reales +6.53R; demora mediana 75 min | `kpis.py` | Idéntico, al último decimal |
| Sin los 5 mejores: +21.4R | `tres.py` | Idéntico fuera de la columna de trades reales |
| Win rate cruzado 29/62 = 47%; 5 trades tocaron +1R y cerraron ≤ 0 | `cruzado.py` | Idéntico en la parte simulada |
| Reporte del 3-10 reproducido (65 / +18.25R y 77 / +27.56R) | `v1/validate.py` | Registrado en la transcripción del 13-10; no se volvió a correr |
| Stop real más ajustado que la invalidación: 26 de 39 | `v1/gap.py` | Registrado en la transcripción del 13-10; no se volvió a correr |

La única diferencia viene de datos nuevos: dos ejecuciones registradas el 2026-10-20 sobre análisis de septiembre
(BTC `c77654ac`, US500 `b7aa8926`, cada una −1R). Sin ellas, `kpis.py` coincide al último decimal. Con ellas, a
2026-10-26: 42 trades reales +4.5R; mismos 41 análisis, real +2.5R contra simulación +11.4R (brecha −8.9R, antes
−7.4R); tocaron +1R y cerraron ≤ 0: 6 (antes 5).

## Las Reglas 1+2 tal como se simularon

Precios normalizados a un long (`sim_lib.normalized`). `S` = cierre de la última vela cerrada en el **ancla del
análisis** (su inicio), `EVP` = objetivo, `SI` = stop, `E = (EVP + 2.2·SI) / 3.2`.

- Entrada: `min(S − 0.5·(S − E), S)`. Si `S > E`, orden límite en `(S + E) / 2`; si `S ≤ E`, a mercado en `S`.
- La orden límite se llena con la primera vela que toca la entrada. **Nunca vence.** Si la EVP se toca antes, o en
  la misma vela que la entrada, no hay trade. Si la vela del llenado también toca el stop, es −1R.
- Con `R = entrada − SI`: si el stop llega antes que `entrada + 1R`, o en la misma vela, es −1R. Si la EVP llega
  antes que `entrada + 1R`, o en la misma vela, las dos mitades cierran en la EVP. Si no, la mitad A cierra en +1R
  y, **desde la vela siguiente**, la mitad B tiene el stop en la entrada: si la EVP llega antes que la entrada, suma
  `0.5·(EVP − entrada)/R`; si llegan en la misma vela, o la entrada antes, suma 0.
- Sin costos en `sim_lib.py`. `kpis.py` tiene una segunda copia de la regla (`r12`) con horas, y descuenta un spread
  **supuesto, no medido** (`SPREAD`: XAUUSD 0.30, BTCUSD 15, US500 0.6, USTEC 1.8).
- El camino de velas (`build_dataset_all.py`) va desde el ancla hasta el primer toque de la EVP o del SI, con tope
  `MAX_HORIZON`, por la escalera de temporalidades del banco (`core.candle_resolution.forward_path`).

## Qué hace cada archivo

v2 (`v2_2026-10-16/`):
- `build_dataset_all.py`: arma `dataset_all.pkl` con los análisis medibles de los 4 activos: niveles, capas P0–P4,
  O2-v1.0 (solo con ancla ≤ 09-10 17:00), D600, verdad S4 estricto y S1, camino de velas y trades reales.
- `sim_lib.py`: el motor (`mgmt`), los selectores de dirección (tesis, edge manual, hipótesis H1–H3b) y la
  estadística (totales, PF, DD, bootstrap).
- `run_all.py`: compara cuatro formas de entrar (E puro, solo E, mercado al analizar, Reglas 1+2) por selector.
- `kpis.py`: Reglas 1+2 con horas para tres contextos (edge manual, edge mixto, O2 solo): llenados, cancelaciones,
  costos, resultado mensual, drawdown, trades simultáneos, comparación con los trades reales y demora análisis →
  entrada.
- `cruzado.py`: win rate cruzado (gana **y** la estructura confirma en 48 h); reusa el código de `kpis.py`.
- `tres.py`: los tres contextos lado a lado, sin los 5 mejores y por mitades.
- `p0p2.py`, `p0p2b.py`: dirección solo con P0 y P2 (manuales, sistemáticos o mezclados) y su resultado con las
  reglas; `p0p2b.py` separa los casos a favor y en contra de la tesis.
- `ext_paths.py` → `dataset_ext.pkl`: caminos extendidos hasta 3R, para `escalas.py`.
- `escalas.py`: la variante de escalones fijos (+2R, +2.5R), **descartada** el 2026-10-19 (§1.2 del documento).
- `build_lean.py` → `lean.pkl`, y `stop90.py`: qué pasa si el stop se acorta al 90% de la distancia al SI.

v1 (`v1_2026-10-13/`):
- `build_dataset.py` → `dataset.pkl`: XAU y BTC, 97 análisis.
- `validate.py`: reproduce el reporte `.data/reports/2026-10-03_entrada_estructural_expectancy.html`.
- `run_all.py`, `gap.py` (real contra simulado, stops), `robust.py` (sin los 5 mejores, por mitades).

## Cómo volver a correrlo sin riesgo

1. Copiar la carpeta de la versión a un directorio temporal **fuera del repo**: los scripts escriben `.pkl` con
   datos del diario junto a sí mismos (el `.gitignore` de esta carpeta los bloquea como segunda barrera).
2. Cambiar `WT` (apuntaba al worktree borrado) por un checkout del código y, si hace falta, `DATA`.
3. **Antes de correr**, en `build_dataset_all.py` filtrar la población prospectiva justo después de
   `ps.load_analyses(...)`:
   `items = [i for i in items if i.anchor <= CUTOFF]`. Sin ese filtro, la primera sección de `run_all.py` muestra
   resultados de análisis posteriores al 2026-10-09 17:00, que la medición del P0 (`docs/p0-reglas-opcion2.md` §9)
   prohíbe mirar. `kpis.py` ya filtra.
4. Para reproducir las cifras de una fecha, cortar el camino de velas: después de
   `end = horizon_end(...)`, `end = CAP if end is None or end > CAP else end`.

Las DBs se leen en `mode=ro`; importar `cli.main` no crea `.data/`.
