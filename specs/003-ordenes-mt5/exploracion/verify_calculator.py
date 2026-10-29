"""
Spec 003, T12 (RF-13): el plan de `core/order_plan` contra "siempre a mercado al guardar" de `al_guardar.py`, con el
mismo precio de entrada (el precio al guardar de la exploración, `S1`), en los análisis de la exploración.

Por cada análisis que la simulación opera y que la spec no excluye compara la dirección, la entrada, el stop, la unidad
de riesgo, los objetivos de las dos mitades, si hay cierre parcial y la entrada de la orden límite en paralelo (contra
la propuesta A al guardar, sin redondear al tick). Los precios se comparan con tolerancia de 1e-6: la simulación usa
float y el plan `Decimal`. El tamaño no se compara: la simulación mide en unidades de riesgo.

- Dirección del plan: el `market_bias` guardado del análisis (RF-4, lo que recibe el plan al guardar). Dirección de la
  simulación: el edge recalculado de las capas (`sim_lib.edge_dir`). Si no coinciden, es una diferencia.
- Excluidos por la spec (RF-3 a RF-5): retroactivos (`backdated`), Choppy, sin niveles o niveles contra la dirección.
  Se listan con su motivo.
- Los que la simulación no opera por un toque antes de enviar o por falta de dato se listan aparte: el toque (RF-6) lo
  decide `core/execution_rules.py` con las velas de 1 minuto del programa automático, no este cálculo.

Solo lectura: imprime el resultado y no escribe nada. Lee el dataset de `build_dataset_opcion_b.py` y el
`market_bias` de las DBs de `DATA_DIR` (mode=ro), las dos cosas armadas sobre una copia de los datos. Sale con 1 si
hay alguna diferencia.

Uso, desde una carpeta temporal (no la raíz del repo) con el entorno conda `blast_master`; nunca el CLI. `$T/data`
tiene la copia de las DBs (`flight_account_*.db`) y de `candle_bank/`:
    DATA_DIR=$T/data ACCOUNTS_DATA_DIR=$T/data OUT_DIR=$T PYTHONPATH=$WT python \
        $WT/specs/003-ordenes-mt5/exploracion/build_dataset_opcion_b.py
    DATASET=$T/dataset_opcion_b.pkl ACCOUNTS_DATA_DIR=$T/data PYTHONPATH=$WT python \
        $WT/specs/003-ordenes-mt5/simulacion/v2_2026-10-16/run_all.py > $T/run_all_out.txt
    DATASET=$T/dataset_opcion_b.pkl RUN_ALL_OUT=$T/run_all_out.txt DATA_DIR=$T/data ACCOUNTS_DATA_DIR=$T/data \
        PYTHONPATH=$WT python $WT/specs/003-ordenes-mt5/exploracion/verify_calculator.py
"""
import collections
import glob
import os
import sqlite3
import sys
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
WT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REAL_DATA = "/home/jorgecg/projects/trading/blast_master/.data"
DATA_DIR = os.environ["DATA_DIR"]
assert os.path.realpath(DATA_DIR) != os.path.realpath(REAL_DATA), "DATA_DIR tiene que ser una copia, no el .data real"
sys.path.insert(0, WT)
sys.path.insert(0, HERE)

# core/ antes que sim_lib, que agrega al path un worktree viejo: así el plan y la simulación usan este checkout
import core.order_plan
from core.order_plan import check_direction_and_levels, compute_targets, direction_for, shadow_limit_entry

assert core.order_plan.__file__ == os.path.join(WT, "core", "order_plan.py"), core.order_plan.__file__

import al_guardar as ag                                    # importa opcion_b (compuerta a) y sim_lib (el dataset)
import opcion_b as ob
import sim_lib

TOL = Decimal("1e-6")
NO_TICK = Decimal("1e-9")                                  # la entrada límite sin redondear al tick del broker
TRADED = ("llenada", "abierta")
SIGN = {"buy": 1, "sell": -1, None: 0}
FIELDS = ("entry", "stop", "unit", "tp_a", "tp_b", "shadow_limit_entry")


def stored_bias():
    out = {}
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "flight_account_*.db"))):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        out.update(con.execute("select id, market_bias from unified_department").fetchall())
        con.close()
    return out


def simulated(c, d):
    """Los niveles de "siempre a mercado al guardar", leídos de la propia simulación y devueltos sin normalizar."""
    r = ag.run("C", c, d)
    if r.get("status") not in TRADED:
        return r, None
    cs = ag.at_save(c)
    o = sim_lib.normalized(cs, d)
    first_target = r["entry"] + r["risk"]
    partial = first_target < o["tp"]                       # sim manage: si el primer objetivo no llega antes, sale todo
    a = ob.simulate(cs, d, "A", "T1", ag.EXPIRY)
    return r, dict(entry=d * r["entry"], stop=d * o["sl"], unit=r["risk"],
                   tp_a=d * (first_target if partial else o["tp"]), tp_b=d * o["tp"], partial=partial,
                   shadow_limit_entry=d * a["P"])


def planned(c, direction):
    t = compute_targets(direction, c["S1"], c["evp"], c["si"])
    return dict(entry=t.entry, stop=t.stop, unit=t.unit, tp_a=t.tp_a, tp_b=t.tp_b, partial=t.partial,
                shadow_limit_entry=shadow_limit_entry(c["S1"], c["evp"], c["si"], tick_size=NO_TICK))


def compare(sim, plan):
    diffs = [f"{k}: simulación {sim[k]} / plan {plan[k]}" for k in FIELDS
             if abs(Decimal(str(sim[k])) - plan[k]) > TOL]
    if sim["partial"] != plan["partial"]:
        diffs.append(f"partial: simulación {sim['partial']} / plan {plan['partial']}")
    return diffs


def main():
    rr = Decimal(os.getenv("STRUCTURAL_TARGET_RR", "2.2"))
    if rr != Decimal(str(sim_lib.RR)):
        sys.exit(f"STRUCTURAL_TARGET_RR={rr} no es el de la simulación ({sim_lib.RR}): la comparación no tiene sentido")
    bias = stored_bias()
    compared, differences, excluded, not_traded = [], [], [], []
    for c in sim_lib.CASES:
        tag = f"{c['sym']:<7} {c['id'][:8]}"
        d_sim = ag.EDGE(c)
        if c["id"] not in bias:
            differences.append((tag, [f"sin market_bias en {DATA_DIR}"]))
            continue
        d_plan = SIGN[direction_for(bias[c["id"]])]
        if d_plan != d_sim:
            differences.append((tag, [f"dirección: simulación {d_sim:+d} / plan {d_plan:+d} "
                                      f"(market_bias guardado {bias[c['id']]!r})"]))
            continue
        if c["is_backdated_db"]:                           # RF-3
            excluded.append((tag, "backdated", ag.run("C", c, d_sim).get("status") in TRADED))
            continue
        if c["S1"] is None:
            not_traded.append((tag, "sin_dato", "sin precio al guardar en la exploración"))
            continue
        check = check_direction_and_levels(bias[c["id"]], c["evp"], c["si"], c["S1"])   # RF-4, RF-5
        if check.reason is not None:
            excluded.append((tag, check.reason, ag.run("C", c, d_sim).get("status") in TRADED))
            continue
        r, sim = simulated(c, d_sim)
        if sim is None:
            not_traded.append((tag, r.get("status"), r.get("why", "")))
            continue
        compared.append(tag)
        diffs = compare(sim, planned(c, check.direction))
        if diffs:
            differences.append((tag, diffs))

    print(f"Análisis de la exploración: {len(sim_lib.CASES)}. Tolerancia de precio: {TOL}.")
    print(f"Comparados (la simulación opera y la spec no excluye): {len(compared)}; con diferencias: {len(differences)}.")
    for tag, diffs in differences:
        print(f"  {tag}: " + "; ".join(diffs))
    print(f"Excluidos por la spec (RF-3 a RF-5), dentro de la simulación: {len(excluded)} "
          f"{dict(collections.Counter(x[1] for x in excluded))}")
    for tag, reason, sim_traded in excluded:
        print(f"  {tag} {reason}" + (" (la simulación lo opera)" if sim_traded else ""))
    print(f"La simulación no opera (toque antes de enviar, RF-6, o sin dato): {len(not_traded)}")
    for tag, status, why in not_traded:
        print(f"  {tag} {status} {why}")
    print("Fuera de la simulación (build_dataset_opcion_b.py, conteos):")
    for sym, counts in sim_lib.D["excluded"].items():
        print(f"  {sym:<7} {counts}")
    print(f"  sin resolver en S4 estricto: {dict(collections.Counter((s[0], s[2]) for s in sim_lib.D['skipped']))}")
    sys.exit(1 if differences else 0)


if __name__ == "__main__":
    main()
