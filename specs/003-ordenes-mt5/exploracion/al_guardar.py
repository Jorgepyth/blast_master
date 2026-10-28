"""
Spec 003 — las propuestas de tipo de orden con la orden calculada y enviada AL GUARDAR el análisis.

Reusa `opcion_b.simulate` (verificado contra `sim_lib.mgmt` en `opcion_b.md` §2) sobre el dataset de
`build_dataset_opcion_b.py`, con dos cambios respecto de `opcion_b.py`:
- la entrada de la Regla 1 sale del precio al guardar (`S1`), no del precio en el ancla, porque el objetivo y el stop
  recién existen al guardar;
- "siempre a mercado" (C) se agrega como propuesta, y se simula también con la orden enviada 5, 15, 30 y 60 min
  después de guardar (`S_delay`).

Solo agregados: ningún id ni resultado de un análisis individual. Escribe `al_guardar.md` al lado de este archivo.
Uso: ver la sección "Cómo volver a correrlo" de `al_guardar.md` (entorno conda `blast_master`; nunca el CLI).
"""
import os, sys, collections
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import opcion_b as ob                                      # importa sim_lib y el dataset de DATASET
from sim_lib import CASES, REAL, BASE_SELECTORS, stats, paired_delta

EDGE = BASE_SELECTORS["Edge real (como operás hoy)"]
EXPIRY = 4.0                                               # D8: las pendientes vencen a las 4 h
DELAYS = (0, 5, 15, 30, 60)
NEW_ROWS = ("c77654ac", "b7aa8926")                        # ejecuciones registradas el 2026-10-20: la foto es la del 19-10
PROPOSALS = [("A", "Límite a mitad de camino (regla actual del documento)"),
             ("B1", "Tabla literal, con orden stop"),
             ("B2", "Tabla literal, sin orden en ese caso"),
             ("C", "Siempre a mercado")]


def at_save(c, delay=0):
    """El caso con el precio de partida y el momento de envío corridos al guardar (+ demora)."""
    s = c["S1"] if delay == 0 else c["S_delay"][delay]
    return dict(c, S=s, S1=s, T1=c["T1"] + timedelta(minutes=delay))


def run(name, c, d, delay=0, anchor=False, expiry=EXPIRY):
    if d == 0:
        return dict(R=None, status="sin_opinion")
    if anchor:                                             # la simulación original: todo en el ancla
        return ob.simulate(c, d, "A", "T0", expiry)
    cs = at_save(c, delay)
    if cs["S1"] is None:
        return dict(R=None, status="sin_dato")
    if name == "C":                                        # mercado en las dos ramas
        r = ob.simulate(cs, d, "B2", "T1", EXPIRY)
        return ob.simulate(cs, d, "A", "T1", EXPIRY) if r.get("branch") == "Sk<P" else r
    return ob.simulate(cs, d, name, "T1", EXPIRY)


def summarize(rs, cases=None):
    cases = CASES if cases is None else cases
    R = [r["R"] for r in rs]
    s = stats(R, len(cases))
    vals = sorted(x for x in R if x is not None)
    net = sum(ob.net(r, c) for r, c in zip(rs, cases) if r["R"] is not None)
    st = collections.Counter(r.get("status") for r in rs if r.get("status") != "sin_opinion")
    return dict(s, net=net, top5=sum(vals[:-5]), status=st, R=R)


def main():
    out = []
    w = out.append
    opinion = [c for c in CASES if EDGE(c) != 0]
    anchors = [c["anchor"] for c in opinion]
    res = {k: summarize([run(k, c, EDGE(c)) for c in CASES]) for k, _ in PROPOSALS}
    anchor_a = summarize([run("A", c, EDGE(c), anchor=True) for c in CASES])
    anchor_a0 = summarize([run("A", c, EDGE(c), anchor=True, expiry=None) for c in CASES])
    one_side = sum(1 for c in opinion if c["S1"] is not None and
                   ob.simulate(at_save(c), EDGE(c), "A", "T1", EXPIRY).get("branch") == "Sk<P")

    w("# Spec 003 — la orden al guardar el análisis")
    w("")
    w("Generado por `al_guardar.py` (al lado de este archivo). **Decisión del usuario (2026-10-26): siempre a mercado al "
      "guardar; la orden límite a mitad de camino se registra en paralelo, sin operarla.**")
    w("")
    w(f"Población: los {len(opinion)} análisis con dirección según el edge manual (de {len(CASES)} medibles), con ancla "
      f"del {min(anchors):%Y-%m-%d} al {max(anchors):%Y-%m-%d}; velas cortadas en 2026-10-16 12:00. Todo es in-sample.")
    w("")
    w("Palabras: *precio de validación* = el objetivo; *precio de invalidación* = el stop; *entrada estructural* = el "
      "precio donde el objetivo queda a 2.2 veces la distancia del stop; *unidad de riesgo* = lo que se pierde si toca el "
      "stop (1% del balance, así que +1 unidad ≈ +1% del balance, sumado sin interés compuesto).")
    w("")
    w("## 1. Por qué al guardar")
    w("")
    w(f"La simulación original colocaba la orden en el ancla, antes de que existieran el objetivo y el stop. La regla "
      f"actual (límite a mitad de camino, vence a las 4 h) daba ahí {anchor_a['tot']:+.1f} unidades en {anchor_a['n']} "
      f"operaciones ({anchor_a0['tot']:+.1f} en {anchor_a0['n']} sin vencimiento, la cifra de la §1.1 del documento de "
      f"entrada); calculada y enviada al guardar da {res['A']['tot']:+.1f} en {res['A']['n']}. Al guardar, el precio "
      f"estaba más allá de la entrada estructural en {one_side} de {len(opinion)} análisis: por eso las propuestas 2, 3 y 4 "
      f"hacen lo mismo en casi todos. Las secciones 2 a 4 incluyen los análisis retroactivos; la cifra realista, sin "
      f"ellos, está en la §5.")
    w("")
    w("## 2. Las cuatro propuestas, todas al guardar")
    w("")
    w("| | " + " | ".join(f"{i}. {n}" for i, (_, n) in enumerate(PROPOSALS, 1)) + " |")
    w("|---|" + "---|" * len(PROPOSALS))
    row = lambda label, f: w(f"| {label} | " + " | ".join(f(res[k]) for k, _ in PROPOSALS) + " |")
    row("Operaciones", lambda s: f"{s['n']}")
    row("Canceladas porque el precio tocó el objetivo antes", lambda s: f"{s['status'].get('cancelada_evp', 0)}")
    row("Vencidas a las 4 h", lambda s: f"{s['status'].get('vencida', 0)}")
    row("Resultado total (unidades)", lambda s: f"{s['tot']:+.1f}")
    row("Después de costos estimados", lambda s: f"{s['net']:+.1f}")
    row("Por operación", lambda s: f"{s['exp']:+.2f}")
    row("Operaciones ganadoras", lambda s: f"{s['wr']:.0%}")
    row("Unidades ganadas por cada unidad perdida", lambda s: f"{s['pf']:.2f}")
    row("Peor caída acumulada", lambda s: f"−{s['dd']:.1f}")
    row("Sin las 5 mejores operaciones", lambda s: f"{s['top5']:+.1f}")
    w("")
    for k, n in PROPOSALS[1:]:
        d = paired_delta(res[k]["R"], res["A"]["R"])
        w(f"- {n} contra la regla actual: {d[0]:+.1f} unidades (rango probable {d[1]:+.1f} a {d[2]:+.1f}).")
    w("")
    w("## 3. Comparado con las operaciones reales")
    w("")
    traded = collections.defaultdict(list)
    for t in REAL:
        if t["trade_id"][:8] not in NEW_ROWS:
            traded[t["trade_id"]].append(t)
    op = [c for c in opinion if traded[c["id"]]]
    real_r = sum(t["R"] for c in op for t in traded[c["id"]])
    w(f"De los {len(opinion)} análisis, el operador operó {len(op)} ({sum(len(traded[c['id']]) for c in op)} "
      f"operaciones), con {real_r:+.1f} unidades (foto del 19-10).")
    w("")
    w(f"| | En los {len(op)} operados | En los {len(opinion) - len(op)} no operados | Total |")
    w("|---|---|---|---|")
    w(f"| Operador | {real_r:+.1f} | — | {real_r:+.1f} |")
    for k, n in (PROPOSALS[0], PROPOSALS[3]):
        rs = {c["id"]: r for c, r in zip(CASES, res[k]["R"])}
        a = sum(rs[c["id"]] or 0 for c in op)
        b = sum(rs[c["id"]] or 0 for c in opinion if not traded[c["id"]])
        w(f"| {n} | {a:+.1f} | {b:+.1f} | {a + b:+.1f} |")
    w("")
    w("## 4. Siempre a mercado, si la orden sale más tarde")
    w("")
    w("Precio de entrada = el del momento de enviar; si antes se tocó el objetivo o el stop, no hay orden.")
    w("")
    w("**Decisión del usuario (2026-10-27): en los modos con confirmación, máximo 15 minutos para confirmar; después "
      "la orden vence sin enviarse y queda registrada con el motivo.** Hasta 30 minutos el resultado no cambia; a la "
      "hora cae a la mitad.")
    w("")
    w("| Demora después de guardar | Operaciones | Sin orden (ya tocó un nivel) | Sin dato | Resultado total | "
      "Por operación | Diferencia contra enviar al guardar |")
    w("|---|---|---|---|---|---|---|")
    base = None
    for delay in DELAYS:
        s = summarize([run("C", c, EDGE(c), delay) for c in CASES])
        if base is None:
            base, diff = s["R"], "—"
        else:
            d = paired_delta(s["R"], base)
            diff = f"{d[0]:+.1f} (rango probable {d[1]:+.1f} a {d[2]:+.1f})"
        w(f"| {delay} min | {s['n']} | {s['status'].get('resuelto_antes_de_enviar', 0)} | "
          f"{s['status'].get('sin_dato', 0)} | {s['tot']:+.1f} | "
          f"{s['exp']:+.2f} | {diff} |")
    w("")
    keep = [c for c in CASES if not c["is_backdated_db"]]
    n_bd = sum(1 for c in opinion if c["is_backdated_db"])
    sub = {k: summarize([run(k, c, EDGE(c)) for c in keep], keep) for k, _ in PROPOSALS}
    w("## 5. Sin los análisis retroactivos (la cifra realista)")
    w("")
    w(f"El sistema nunca opera un análisis retroactivo: se carga después de que pasó todo. Las secciones 2 a 4 incluyen "
      f"{n_bd} retroactivos recuperados con dirección; sin ellos quedan {len(opinion) - n_bd} análisis.")
    w("")
    w("| | " + " | ".join(f"{i}. {n}" for i, (_, n) in enumerate(PROPOSALS, 1)) + " |")
    w("|---|" + "---|" * len(PROPOSALS))
    srow = lambda label, f: w(f"| {label} | " + " | ".join(f(sub[k]) for k, _ in PROPOSALS) + " |")
    srow("Operaciones", lambda s: f"{s['n']}")
    srow("Resultado total (unidades)", lambda s: f"{s['tot']:+.1f}")
    srow("Después de costos estimados", lambda s: f"{s['net']:+.1f}")
    srow("Por operación", lambda s: f"{s['exp']:+.2f}")
    srow("Operaciones ganadoras", lambda s: f"{s['wr']:.0%}")
    srow("Unidades ganadas por cada unidad perdida", lambda s: f"{s['pf']:.2f}")
    srow("Peor caída acumulada", lambda s: f"−{s['dd']:.1f}")
    w("")
    d = paired_delta(sub["C"]["R"], sub["A"]["R"])
    w(f"- Siempre a mercado contra la regla actual: {d[0]:+.1f} unidades (rango probable {d[1]:+.1f} a {d[2]:+.1f}).")
    op_k = [c for c in op if not c["is_backdated_db"]]
    no_k = [c for c in opinion if not traded[c["id"]] and not c["is_backdated_db"]]
    real_k = sum(t["R"] for c in op_k for t in traded[c["id"]])
    by_id = {k: {c["id"]: r for c, r in zip(keep, sub[k]["R"])} for k in sub}
    w(f"- En los {len(op_k)} análisis que el operador operó: operador {real_k:+.1f}, límite a mitad de camino "
      f"{sum(by_id['A'][c['id']] or 0 for c in op_k):+.1f}, siempre a mercado "
      f"{sum(by_id['C'][c['id']] or 0 for c in op_k):+.1f}. En los {len(no_k)} que no operó: límite "
      f"{sum(by_id['A'][c['id']] or 0 for c in no_k):+.1f}, siempre a mercado {sum(by_id['C'][c['id']] or 0 for c in no_k):+.1f}.")
    delays = []
    for delay in DELAYS:
        s = summarize([run("C", c, EDGE(c), delay) for c in keep], keep)
        delays.append(f"{delay} min {s['tot']:+.1f} ({s['n']})")
    w("- Siempre a mercado con demora después de guardar (resultado y operaciones): " + "; ".join(delays) + ".")
    contra = sum(1 for c in keep if EDGE(c) != 0 and c["S1"] is not None and
                 ((c["evp"] - c["S1"]) * EDGE(c) <= 0 or (c["si"] - c["S1"]) * EDGE(c) >= 0))
    w(f"- Análisis cuyo precio de validación no está del lado de la dirección del edge manual (o el de invalidación no "
      f"está del lado contrario) al guardar: {contra}.")
    wk = []
    for c, r in zip(keep, [run("C", c, EDGE(c)) for c in keep]):
        if r["R"] is None:
            continue
        t_out = c["anchor"] + timedelta(hours=float(c["Tend"][r["k_exit"]]))
        days = {(c["T1"] + timedelta(days=i)).weekday() for i in range((t_out.date() - c["T1"].date()).days + 1)}
        if 5 in days or 6 in days:
            wk.append(r["R"])
    w(f"- Siempre a mercado, operaciones abiertas durante un fin de semana: {len(wk)} de {sub['C']['n']}; ganaron "
      f"{sum(x > 0 for x in wk)}, perdieron {sum(x < 0 for x in wk)}, total {sum(wk):+.1f}.")
    w("")
    w("## 6. Límites")
    w("")
    w("- In-sample: son los mismos análisis con los que se diseñaron las Reglas 1+2; los números son optimistas.")
    w("- Sin los topes de riesgo (máximo 3 análisis a la vez, pérdida diaria y semanal) ni interés compuesto.")
    w("- Costos estimados con el spread supuesto de `kpis.py`, no medido; sin deslizamiento en las órdenes a mercado.")
    w("- Las velas de MetaTrader son precio de venta (bid): la simulación de órdenes límite es algo optimista.")
    w("- Rango probable = bootstrap pareado por análisis (`sim_lib.paired_delta`, 4000 remuestreos, seed 1).")
    w("- Sin dato: el precio tocó un nivel dentro de la vela que contiene el momento de enviar (ver `opcion_b.py`).")
    w("")
    w("## 7. Cómo volver a correrlo")
    w("")
    w("Desde la raíz de un checkout sin `.data/`, con el entorno conda `blast_master`; nunca el CLI. Los `.pkl` van "
      "fuera del repo (`OUT_DIR`): tienen datos del diario.")
    w("")
    w("```")
    w("OUT_DIR=/tmp/x PYTHONPATH=. python specs/003-ordenes-mt5/exploracion/build_dataset_opcion_b.py")
    w("DATASET=/tmp/x/dataset_opcion_b.pkl PYTHONPATH=. python specs/003-ordenes-mt5/simulacion/v2_2026-10-16/run_all.py "
      "> /tmp/x/run_all_out.txt")
    w("DATASET=/tmp/x/dataset_opcion_b.pkl RUN_ALL_OUT=/tmp/x/run_all_out.txt PYTHONPATH=. python "
      "specs/003-ordenes-mt5/exploracion/opcion_b.py   # escribe opcion_b.md (no se commitea)")
    w("DATASET=/tmp/x/dataset_opcion_b.pkl RUN_ALL_OUT=/tmp/x/run_all_out.txt PYTHONPATH=. python "
      "specs/003-ordenes-mt5/exploracion/al_guardar.py")
    w("```")
    with open(os.path.join(HERE, "al_guardar.md"), "w") as f:
        f.write("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
