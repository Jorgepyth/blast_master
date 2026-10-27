"""
Spec 003, tabla §4.2: opción A (la que simuló el código de referencia) contra la lectura literal (B1, B2).
Genera opcion_b.md junto a este archivo. Lee el dataset de build_dataset_opcion_b.py (env DATASET, fuera del repo).

Notación en long (en short se espeja con sim_lib.normalized): EVP = tp, SI = sl, E = (EVP + 2.2·SI)/3.2,
S0 = precio en el ancla, P = (S0 + E)/2, Sk = precio al enviar (start_price en Tk).
  A:  Sk > P → límite en P.     Sk ≤ P → mercado en Sk.
  B1: Sk > P → mercado en Sk.   Sk < P → stop de compra en P.
  B2: Sk > P → mercado en Sk.   Sk < P → sin orden.
  Sk = P va por la rama de mercado en las tres.
Gestión: Regla 2 exactamente como sim_lib.mgmt(o, f, part=1.0). Solo lectura; no escribe nada fuera de opcion_b.md.
"""
import os, sys, collections
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REF = os.path.join(HERE, "..", "simulacion", "v2_2026-10-16")
sys.path.insert(0, WT)
sys.path.insert(0, REF)
os.environ.setdefault("ACCOUNTS_DATA_DIR", "/home/jorgecg/projects/trading/blast_master/.data")
assert os.path.isabs(os.environ["DATASET"]), "DATASET tiene que ser una ruta absoluta fuera del repo"

import sim_lib as sl_ref                                   # el motor de referencia, sin cambios
from sim_lib import CASES, BASE_SELECTORS, normalized, mgmt, stats, paired_delta, first, BIG

# kpis.py: "Supuestos de costo (spread de ida y vuelta, en puntos de precio) — estimación, no medida"
SPREAD = {"XAUUSD": 0.30, "BTCUSD": 15.0, "US500": 0.6, "USTEC": 1.8}
SYMS = ["XAUUSD", "BTCUSD", "US500", "USTEC"]
VARIANTS = ["A", "B1", "B2"]
TKS = ["T0", "T1"]
EXPIRIES = [None, 4.0]
NO_ORDER = {"sin_opinion", "resuelto_antes_de_enviar", "sin_orden_rama", "sin_dato"}


def manage(e, sl, tp, h, l, offset):
    """La parte de sim_lib.mgmt(o, f, part=1.0) desde el llenado. Devuelve (R o None si sigue abierta, índice de salida)."""
    risk = e - sl
    trig = e + 1.0 * risk
    a, b, t = first(l <= sl), first(h >= tp), first(h >= trig)
    if min(a, b, t) == BIG:
        return None, None
    if a <= t and a <= b:
        return -1.0, offset + a
    if b <= t:
        return (tp - e) / risk, offset + b
    h2, l2 = h[t + 1:], l[t + 1:]
    a2, b2 = first(l2 <= e), first(h2 >= tp)
    if min(a2, b2) == BIG:
        return None, None
    return 0.5 * 1.0 + (0.5 * (tp - e) / risk if b2 < a2 else 0.0), offset + t + 1 + min(a2, b2)


def simulate(c, d, variant, tk_mode, expiry):
    """Un análisis con dirección d. Devuelve un dict con status, R (None si no hay trade resuelto) y detalles."""
    r = dict(status=None, R=None, branch=None, order=None, entry=None, risk=None, k_fill=None, k_exit=None, tk=None,
             sk=None)
    if d == 0:
        return dict(r, status="sin_opinion")
    o = normalized(c, d)
    s0, tp, sl, H, L = o["s"], o["tp"], o["sl"], o["H"], o["L"]
    T, Tend = c["T"], c["Tend"]
    P = s0 - 0.5 * (s0 - o["e"])                           # misma expresión que mgmt con f = 0.5
    r["P"] = P
    if tk_mode == "T0":
        tk, sk, k0 = 0.0, s0, 0
    else:
        tk = (c["T1"] - c["anchor"]).total_seconds() / 3600
        sk = None if c["S1"] is None else (c["S1"] if d > 0 else -c["S1"])
        touch = (H >= tp) | (L <= sl)
        if sk is None:
            return dict(r, status="sin_dato", why="sin Sk")
        if np.any((Tend <= tk) & touch):
            return dict(r, status="resuelto_antes_de_enviar", why="toque entre T0 y Tk", tk=tk, sk=sk)
        if np.any((T < tk) & (Tend > tk) & touch):
            return dict(r, status="sin_dato", why="toque en la vela que contiene Tk", tk=tk, sk=sk)
        k0 = first(T >= tk)
        if k0 == BIG:
            return dict(r, status="sin_dato", why="el camino termina antes de Tk", tk=tk, sk=sk)
        if sk >= tp or sk <= sl:
            return dict(r, status="resuelto_antes_de_enviar", why="Sk fuera de los niveles", tk=tk, sk=sk)
    r.update(tk=tk, sk=sk)
    branch = "Sk>P" if sk > P else "Sk<P" if sk < P else "Sk=P"
    r["branch"] = branch
    if variant == "A":
        order = "limite" if branch == "Sk>P" else "mercado"
    else:
        order = "mercado" if branch != "Sk<P" else ("stop" if variant == "B1" else None)
    r["order"] = order
    if order is None:
        return dict(r, status="sin_orden_rama")
    if order == "mercado":
        R, kx = manage(sk, sl, tp, H[k0:], L[k0:], k0)
        return dict(r, status="llenada" if R is not None else "abierta", R=R, entry=sk, risk=sk - sl, k_fill=k0,
                    k_exit=kx)
    idx = np.arange(k0, len(T))
    if expiry is not None:
        idx = idx[T[idx] < tk + expiry]
    h, l = H[idx], L[idx]
    fill = (l <= P) if order == "limite" else (h >= P)
    j = first(fill | (h >= tp) | (l <= sl))
    if j == BIG:
        covered = expiry is not None and len(Tend) and Tend[-1] >= tk + expiry
        return dict(r, status="vencida" if covered else "pendiente_al_final")
    k = idx[j]
    if H[k] >= tp:
        return dict(r, status="cancelada_evp")
    if fill[j]:
        if L[k] <= sl:
            return dict(r, status="llenada", R=-1.0, entry=P, risk=P - sl, k_fill=k, k_exit=k)
        R, kx = manage(P, sl, tp, H[k + 1:], L[k + 1:], k + 1)
        return dict(r, status="llenada" if R is not None else "abierta", R=R, entry=P, risk=P - sl, k_fill=k,
                    k_exit=kx)
    return dict(r, status="cancelada_si")


def run(selector):
    out = {}
    for v in VARIANTS:
        for tk in TKS:
            for ex in EXPIRIES:
                out[(v, tk, ex)] = [simulate(c, selector(c), v, tk, ex) for c in CASES]
    return out


def net(res, c):
    return res["R"] - SPREAD[c["sym"]] / res["risk"]


def summary(rows, ref_rows):
    R = [x["R"] for x in rows]
    st = stats(R, len(rows))
    vals = sorted([x for x in R if x is not None], reverse=True)
    Rn = [net(x, c) if x["R"] is not None else None for x, c in zip(rows, CASES)]
    cnt = collections.Counter(x["status"] for x in rows)
    return dict(
        op=sum(x["status"] != "sin_opinion" for x in rows),
        orders=sum(x["status"] not in NO_ORDER for x in rows),
        filled=cnt["llenada"] + cnt["abierta"], resolved=cnt["llenada"], open=cnt["abierta"], nodata=cnt["sin_dato"],
        tot=st["tot"], net=float(sum(x for x in Rn if x is not None)), exp=st["exp"], wr=st["wr"], pf=st["pf"],
        dd=st["dd"], notop5=float(sum(vals[5:])), n=st["n"], cnt=cnt,
        delta=paired_delta(R, [x["R"] for x in ref_rows]),
        delta_net=paired_delta(Rn, [net(x, c) if x["R"] is not None else None for x, c in zip(ref_rows, CASES)]))


def fmt_ex(ex):
    return "sin" if ex is None else f"{ex:.0f} h"


def fmt_d(dl):
    return f"{dl[0]:+.1f} [{dl[1]:+.1f}, {dl[2]:+.1f}]"


def branch_sums(R, tk, ex, members):
    sel = [i for i, x in enumerate(R[("A", tk, ex)]) if x["branch"] in members]
    out = dict(n=len(sel))
    for v in VARIANTS:
        rr = [x for x in (R[(v, tk, ex)][i]["R"] for i in sel) if x is not None]
        out[v] = (len(rr), float(sum(rr)))
    return out


def shift(R, ex=None):
    """Por variante: (análisis cuyo R cambia de T0 a T1, suma de R en T1 − suma en T0)."""
    out = {}
    for v in VARIANTS:
        r0, r1 = [x["R"] for x in R[(v, "T0", ex)]], [x["R"] for x in R[(v, "T1", ex)]]
        out[v] = (sum(a != b for a, b in zip(r0, r1)), float(sum((b or 0) - (a or 0) for a, b in zip(r0, r1))))
    return out


def gate_market_branch():
    """Chequeo extra: B en la rama Sk > P en T0 (mercado en S0) contra sim_lib.mgmt(o, 0.0, part=1.0)."""
    lines = []
    for name, sel in BASE_SELECTORS.items():
        n = diff = 0
        for c in CASES:
            d = sel(c)
            if d == 0:
                continue
            r = simulate(c, d, "B1", "T0", None)
            if r["branch"] != "Sk>P":
                continue
            ref = mgmt(normalized(c, d), 0.0, part=1.0)
            n += 1
            diff += not (ref == r["R"] or (ref is None and r["R"] is None))
        lines.append((name, n, diff))
    return lines


def gate_b():
    lines, total_diff = [], 0
    for name, sel in BASE_SELECTORS.items():
        diff, n_trades = 0, 0
        for c in CASES:
            d = sel(c)
            ref = None if d == 0 else mgmt(normalized(c, d), 0.5, part=1.0)
            mine = simulate(c, d, "A", "T0", None)["R"]
            diff += not (ref == mine or (ref is None and mine is None))
            n_trades += ref is not None
        total_diff += diff
        lines.append((name, len(CASES), n_trades, diff))
    return lines, total_diff


def main():
    gb, gb_diff = gate_b()
    if gb_diff:
        print("COMPUERTA (b) FALLA:", gb)
        sys.exit(1)
    edge, thesis = BASE_SELECTORS["Edge real (como operás hoy)"], BASE_SELECTORS["Tesis (todos los análisis)"]
    RE, RT = run(edge), run(thesis)
    SE = {k: summary(v, RE[("A", k[1], k[2])]) for k, v in RE.items()}
    ST = {k: summary(v, RT[("A", k[1], k[2])]) for k, v in RT.items()}
    keys = [(v, tk, ex) for tk in TKS for ex in EXPIRIES for v in VARIANTS]
    n_bd = sum(c["is_backdated_db"] for c in CASES)
    dmin = collections.Counter(round((c["T1"] - c["anchor"]).total_seconds() / 60) for c in CASES)

    L = []
    w = L.append
    w("# Spec 003 — opción B de la tabla §4.2: cuánto cambia el resultado")
    w("")
    w(f"Generado por `opcion_b.py` (al lado de este archivo) sobre los {len(CASES)} análisis medibles con ancla ≤ "
      "2026-10-09 17:00, camino de velas cortado en 2026-10-16 12:00 GT. **Todo es in-sample** (ver §7).")
    w("")
    # ---------------------------------------------------------------- 1. Resumen
    w("## 1. Resumen")
    w("")
    for tk in TKS:
        a, b1, b2 = SE[("A", tk, None)], SE[("B1", tk, None)], SE[("B2", tk, None)]
        w(f"- {tk}, sin vencimiento, edge manual: A {a['tot']:+.1f}R (n={a['n']}), B1 {b1['tot']:+.1f}R (n={b1['n']}), "
          f"B2 {b2['tot']:+.1f}R (n={b2['n']}). Δ B1−A {fmt_d(b1['delta'])}R; Δ B2−A {fmt_d(b2['delta'])}R "
          f"(IC 95%, n={len(CASES)} análisis).")
    a4, b14, b24 = SE[("A", "T1", 4.0)], SE[("B1", "T1", 4.0)], SE[("B2", "T1", 4.0)]
    w(f"- T1 con vencimiento de 4 h: A {a4['tot']:+.1f}R (n={a4['n']}), B1 {b14['tot']:+.1f}R (n={b14['n']}), "
      f"B2 {b24['tot']:+.1f}R (n={b24['n']}); Δ B1−A {fmt_d(b14['delta'])}R, Δ B2−A {fmt_d(b24['delta'])}R.")
    up = branch_sums(RE, "T0", None, ("Sk>P",))
    w(f"- En T0 la diferencia sale sobre todo de la rama Sk > P (n={up['n']} análisis): A espera la límite en P "
      f"({up['A'][0]} trades, {up['A'][1]:+.1f}R) y B entra a mercado en Sk ({up['B1'][0]} trades, {up['B1'][1]:+.1f}R).")
    mv = shift(RE)
    w(f"- De T0 a T1 (20 min después en la mayoría), A cambia en {mv['A'][0]} análisis ({mv['A'][1]:+.1f}R); B1 en "
      f"{mv['B1'][0]} ({mv['B1'][1]:+.1f}R) y B2 en {mv['B2'][0]} ({mv['B2'][1]:+.1f}R). Detalle en la §4.3.")
    w("")
    # ---------------------------------------------------------------- 2. Compuerta
    w("## 2. Compuerta")
    w("")
    w("**(a)** `simulacion/v2_2026-10-16/run_all.py` sin cambios de lógica (solo el dataset de entrada, armado como dice "
      "el README), sección de hipótesis, fila \"Edge real (como operás hoy)\", TOTAL 4 activos (113):")
    w("")
    w("```")
    w(GATE_A_LINE)
    w("```")
    w("")
    w("Esperado `Reglas n=62 Σ +33.6 E+0.54 PF3.10 DD4.3`: **coincide**. El dataset no calcula O2 (R3): las filas de "
      "`run_all.py` que usan O2 no se miraron; la fila de la compuerta no depende de O2.")
    w("")
    w("**(b)** A en T0 sin vencimiento (implementación de `opcion_b.py`) contra `sim_lib.mgmt(o, 0.5, part=1.0)`, "
      "análisis por análisis (igualdad exacta de floats; `None` = sin trade):")
    w("")
    w("| Selector | Análisis | Trades de la referencia | Diferencias |")
    w("|---|---|---|---|")
    for name, n, nt, df in gb:
        w(f"| {name} | {n} | {nt} | {df} |")
    w("")
    w("**Pasa: 0 diferencias.**")
    w("")
    w("Chequeo extra (no pedido): en T0, B en la rama Sk > P es entrar a mercado en S0 con la Regla 2, que es "
      "`sim_lib.mgmt(o, 0.0, part=1.0)`. " + "; ".join(f"{name}: {n} análisis, {df} diferencias"
                                                       for name, n, df in gate_market_branch()) + ".")
    w("")
    # ---------------------------------------------------------------- 3. Tabla principal
    w("## 3. Tabla principal — edge manual (`Edge real (como operás hoy)`)")
    w("")
    w(f"T0 = el ancla. T1 = `created_at`: en {len(CASES) - n_bd} análisis T1 = T0 + "
      f"{', '.join(f'{k} min (n={v})' for k, v in sorted(dmin.items()) if k)}; en {n_bd} retroactivos recuperados "
      f"(`is_backdated`) T1 = T0. Venc. = vencimiento de las órdenes pendientes desde Tk. ΣR, E/trade, win rate, PF, DD y "
      "\"sin top 5\" son en bruto, sobre los trades resueltos. Δ = `sim_lib.paired_delta` (bootstrap pareado por análisis, "
      f"4000 remuestreos, seed 1, n={len(CASES)} análisis; un análisis sin trade cuenta 0).")
    w("")
    w("| Variante | Tk | Venc. | Análisis con opinión | Órdenes | Llenadas | Resueltas | Abiertas | Sin dato | ΣR bruto | "
      "ΣR neto | E/trade | Win rate | PF | DD máx | ΣR sin top 5 | Δ vs A (mismo Tk y venc.) [IC 95%] |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k in keys:
        s = SE[k]
        dl = "—" if k[0] == "A" else fmt_d(s["delta"])
        w(f"| {k[0]} | {k[1]} | {fmt_ex(k[2])} | {s['op']} | {s['orders']} | {s['filled']} | {s['resolved']} | "
          f"{s['open']} | {s['nodata']} | {s['tot']:+.1f} | {s['net']:+.1f} | {s['exp']:+.2f} | {s['wr']:.0%} | "
          f"{s['pf']:.2f} | {s['dd']:.1f} | {s['notop5']:+.1f} | {dl} |")
    w("")
    w("Δ neto (mismo bootstrap, restando el spread supuesto a cada trade):")
    w("")
    w("| Variante | Tk | Venc. | Δ neto vs A [IC 95%] |")
    w("|---|---|---|---|")
    for k in keys:
        if k[0] != "A":
            w(f"| {k[0]} | {k[1]} | {fmt_ex(k[2])} | {fmt_d(SE[k]['delta_net'])} |")
    w("")
    w("Qué pasó con cada análisis con opinión (cuentas por estado; suman \"Análisis con opinión\"):")
    w("")
    states = [("resuelto_antes_de_enviar", "Tocó EVP/SI antes de enviar"), ("sin_dato", "Sin dato"),
              ("sin_orden_rama", "Sin orden (B2, Sk < P)"), ("cancelada_evp", "Cancelada: EVP antes del llenado"),
              ("cancelada_si", "Cancelada: SI antes del llenado"), ("vencida", "Vencida (4 h)"),
              ("pendiente_al_final", "Pendiente al final del camino"), ("llenada", "Llenada y resuelta"),
              ("abierta", "Llenada, abierta")]
    w("| Variante | Tk | Venc. | " + " | ".join(lbl for _, lbl in states) + " |")
    w("|---|---|---|" + "---|" * len(states))
    for k in keys:
        cnt = SE[k]["cnt"]
        w(f"| {k[0]} | {k[1]} | {fmt_ex(k[2])} | " + " | ".join(str(cnt[s]) for s, _ in states) + " |")
    w("")
    # ---------------------------------------------------------------- 4. Desglose
    w("## 4. Desglose — edge manual")
    w("")
    w("### 4.1 Por rama (Sk contra P en el momento de enviar)")
    w("")
    w("Cada celda: trades resueltos / ΣR bruto. \"Análisis\" = los que llegaron a decidir el tipo de orden en esa rama "
      "(con opinión, sin toque antes de enviar y con dato). En Sk > P, A manda límite en P y B1/B2 mandan mercado en Sk; "
      "en Sk ≤ P, A manda mercado en Sk, B1 stop en P y B2 nada.")
    w("")
    w("| Tk | Venc. | Rama | Análisis | A | B1 | B2 |")
    w("|---|---|---|---|---|---|---|")
    for tk in TKS:
        for ex in EXPIRIES:
            for br, members in (("Sk > P", ("Sk>P",)), ("Sk ≤ P", ("Sk<P", "Sk=P"))):
                ref = RE[("A", tk, ex)]
                sel = [i for i, x in enumerate(ref) if x["branch"] in members]
                cells = []
                for v in VARIANTS:
                    rr = [RE[(v, tk, ex)][i]["R"] for i in sel]
                    rr = [x for x in rr if x is not None]
                    cells.append(f"{len(rr)} / {sum(rr):+.1f}")
                w(f"| {tk} | {fmt_ex(ex)} | {br} | {len(sel)} | " + " | ".join(cells) + " |")
    n_eq = {tk: sum(x["branch"] == "Sk=P" for x in RE[("A", tk, None)]) for tk in TKS}
    w("")
    w(f"Casos con Sk = P exacto (van por mercado): T0 n={n_eq['T0']}, T1 n={n_eq['T1']}.")
    w("")
    w("### 4.2 Por activo")
    w("")
    w("Cada celda: trades resueltos / ΣR bruto. \"Con opinión\" = análisis del activo con dirección del edge manual.")
    w("")
    w("| Tk | Venc. | Activo | Análisis | Con opinión | A | B1 | B2 | Δ B1−A | Δ B2−A |")
    w("|---|---|---|---|---|---|---|---|---|---|")
    for tk in TKS:
        for ex in EXPIRIES:
            for sym in SYMS:
                sel = [i for i, c in enumerate(CASES) if c["sym"] == sym]
                op = sum(RE[("A", tk, ex)][i]["status"] != "sin_opinion" for i in sel)
                cells, sums = [], {}
                for v in VARIANTS:
                    rr = [x for x in (RE[(v, tk, ex)][i]["R"] for i in sel) if x is not None]
                    sums[v] = sum(rr)
                    cells.append(f"{len(rr)} / {sum(rr):+.1f}")
                w(f"| {tk} | {fmt_ex(ex)} | {sym} | {len(sel)} | {op} | " + " | ".join(cells) +
                  f" | {sums['B1'] - sums['A']:+.1f} | {sums['B2'] - sums['A']:+.1f} |")
    w("")
    w("### 4.3 De T0 a T1")
    w("")
    w("P queda fijo (sale de S0); lo que cambia en T1 es Sk y desde qué vela se mira. Análisis con opinión por rama en T0 "
      "y en T1 (n), y para cada variante cuántos análisis cambian de R y la suma del cambio (T1 − T0):")
    w("")
    trans = collections.Counter((RE[("A", "T0", None)][i]["branch"], RE[("A", "T1", None)][i]["branch"])
                                for i in range(len(CASES)) if RE[("A", "T0", None)][i]["branch"])
    w("| Rama en T0 → rama en T1 | n |")
    w("|---|---|")
    for (b0, b1), n in sorted(trans.items()):
        w(f"| {b0} → {b1} | {n} |")
    w("")
    w("| Variante | Venc. | Análisis con R distinto | ΣR T1 − ΣR T0 |")
    w("|---|---|---|---|")
    for ex in EXPIRIES:
        mv = shift(RE, ex)
        for v in VARIANTS:
            w(f"| {v} | {fmt_ex(ex)} | {mv[v][0]} | {mv[v][1]:+.1f} |")
    w("")
    # ---------------------------------------------------------------- 5. Tesis
    w("## 5. Selector \"Tesis (todos los análisis)\" — resumen")
    w("")
    w("| Variante | Tk | Venc. | Con opinión | Órdenes | Resueltas | Abiertas | Sin dato | ΣR bruto | ΣR neto | E/trade | PF | "
      "DD máx | Δ vs A [IC 95%] |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k in keys:
        s = ST[k]
        dl = "—" if k[0] == "A" else fmt_d(s["delta"])
        w(f"| {k[0]} | {k[1]} | {fmt_ex(k[2])} | {s['op']} | {s['orders']} | {s['resolved']} | {s['open']} | "
          f"{s['nodata']} | {s['tot']:+.1f} | {s['net']:+.1f} | {s['exp']:+.2f} | {s['pf']:.2f} | {s['dd']:.1f} | {dl} |")
    w("")
    w("Por rama, tesis (trades resueltos / ΣR bruto):")
    w("")
    w("| Tk | Venc. | Rama | Análisis | A | B1 | B2 |")
    w("|---|---|---|---|---|---|---|")
    for tk in TKS:
        for ex in EXPIRIES:
            for br, members in (("Sk > P", ("Sk>P",)), ("Sk ≤ P", ("Sk<P", "Sk=P"))):
                sel = [i for i, x in enumerate(RT[("A", tk, ex)]) if x["branch"] in members]
                cells = []
                for v in VARIANTS:
                    rr = [x for x in (RT[(v, tk, ex)][i]["R"] for i in sel) if x is not None]
                    cells.append(f"{len(rr)} / {sum(rr):+.1f}")
                w(f"| {tk} | {fmt_ex(ex)} | {br} | {len(sel)} | " + " | ".join(cells) + " |")
    w("")
    # ---------------------------------------------------------------- 6. Ejemplo
    w("## 6. Ejemplo trabajado")
    w("")
    L.extend(example(RE, edge))
    w("")
    # ---------------------------------------------------------------- 7. Límites
    nd = {k: SE[k]["nodata"] for k in keys}
    w("## 7. Límites")
    w("")
    w(f"- **In-sample (R6).** Estos {len(CASES)} análisis ya se usaron para elegir las Reglas 1+2. Los números de arriba "
      "describen esta muestra; no sirven para elegir reglas ni parámetros nuevos.")
    w("- **Costos supuestos.** El neto resta a cada trade llenado `SPREAD[símbolo] / riesgo en precio`, con el SPREAD de "
      "`kpis.py` (XAUUSD 0.30, BTCUSD 15, US500 0.6, USTEC 1.8), que es una estimación, no una medida.")
    w("- **Velas bid.** Las velas de MT5 son precio bid. Un long límite se llena cuando el ask toca la entrada; con velas "
      "bid la simulación lo da por llenado antes (o cuando en la realidad no se llenaba): las órdenes límite (A en Sk > P) "
      "salen optimistas. Con la orden stop de compra (B1) pasa al revés: el ask llega antes que el bid. En short se "
      "invierte.")
    w("- **Sin slippage.** El mercado entra exacto en Sk (cierre de la última vela de 1M cerrada en Tk) y las pendientes "
      "exacto en P, incluso la orden stop, que en la realidad se llena al primer precio disponible después de P (con gaps, "
      "peor).")
    w(f"- **T1 casi no se aleja de T0.** Diferencia T1 − T0 en minutos: "
      f"{', '.join(f'{k} (n={v})' for k, v in sorted(dmin.items()))}. Los 20 min son el valor por defecto de "
      "`analysis_anchor` (ancla = `created_at − 20 min` cuando no hay `analysis_start_time`); los 0 min son los "
      f"{n_bd} retroactivos recuperados. Análisis con opinión que tocaron la EVP o la SI entre T0 y T1: "
      f"{SE[('A', 'T1', None)]['cnt']['resuelto_antes_de_enviar']} de {SE[('A', 'T1', None)]['op']}. La demora real análisis → "
      "entrada (mediana 75 min, §1.1) no se simula acá.")
    w("- **Vela que contiene Tk.** En T1 cuentan como \"antes de enviar\" las velas que cierran en Tk o antes, y para la "
      "gestión solo las que abren en Tk o después; una vela que contiene Tk (abre antes y cierra después) no entra en "
      "ninguna de las dos, igual que la vela que contiene el ancla en T0 (N17). Si esa vela toca un nivel, el análisis va "
      "como \"sin dato\". Pasó en "
      f"{sum(x.get('why') == 'toque en la vela que contiene Tk' for x in RE[('A', 'T1', None)])} análisis (edge "
      "manual, T1).")
    w("- **Vencimiento de 4 h.** Una pendiente se puede llenar en una vela que abre antes de Tk + 4 h. Si el camino "
      "termina (tope de horizonte o CAP) sin llenado ni toque, la orden queda \"pendiente al final del camino\" (no es "
      "trade).")
    w(f"- **Sin dato:** {', '.join(f'{k[0]} {k[1]} {fmt_ex(k[2])}: {v}' for k, v in nd.items())} (edge manual). "
      "Ningún análisis se sacó en silencio: los que no tienen trade están en la tabla de estados de la §3.")
    w("- La medición prospectiva del P0 no se tocó: los análisis con ancla posterior a `POPULATION_START` se descartan "
      "antes de calcular nada, y O2 no se calcula.")
    w("")
    w("## Archivos")
    w("")
    w("- `specs/003-ordenes-mt5/exploracion/build_dataset_opcion_b.py`: arma el dataset (fuera del repo, en `OUT_DIR`).")
    w("- `specs/003-ordenes-mt5/exploracion/opcion_b.py`: simula A, B1 y B2 y escribe este archivo.")
    w("")
    w("Para volver a correrlo (con el entorno conda `blast_master`; nunca el CLI):")
    w("")
    w("```")
    w("OUT_DIR=/tmp/x PYTHONPATH=. python specs/003-ordenes-mt5/exploracion/build_dataset_opcion_b.py")
    w("DATASET=/tmp/x/dataset_opcion_b.pkl PYTHONPATH=. python specs/003-ordenes-mt5/simulacion/v2_2026-10-16/run_all.py"
      " > /tmp/x/run_all_out.txt")
    w("DATASET=/tmp/x/dataset_opcion_b.pkl RUN_ALL_OUT=/tmp/x/run_all_out.txt python "
      "specs/003-ordenes-mt5/exploracion/opcion_b.py")
    w("```")
    open(os.path.join(HERE, "opcion_b.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    for k in keys:
        s = SE[k]
        print(k, s["n"], round(s["tot"], 2), round(s["net"], 2), fmt_d(s["delta"]), dict(s["cnt"]))


def px(x, d):
    return x if d > 0 else -x


def hm(c, hours):
    from datetime import timedelta
    return (c["anchor"] + timedelta(hours=float(hours))).strftime("%Y-%m-%d %H:%M")


def describe(c, d, res, label):
    if res["order"] is None:
        return f"- **{label}:** sin orden ({res['status']})."
    kind = {"limite": "límite", "mercado": "a mercado", "stop": "stop"}[res["order"]]
    where = res["entry"] if res["entry"] is not None else res["P"]
    s = f"- **{label}:** orden {kind} {'comprar' if d > 0 else 'vender'} en {px(where, d):.2f}"
    if res["k_fill"] is not None:
        s += f"; se llena en la vela de {hm(c, c['T'][res['k_fill']])}, R = {res['risk']:.2f}"
        tp1 = res["entry"] + res["risk"]
        s += f", TP1 = {px(tp1, d):.2f}" + (" (pasa la EVP: las dos mitades a la EVP)" if tp1 >= normalized(c, d)["tp"]
                                             else "")
    if res["R"] is not None:
        s += f"; termina en la vela de {hm(c, c['T'][res['k_exit']])} con **{res['R']:+.2f}R**"
        s += f" (neto {net(res, c):+.2f}R)."
    else:
        s += f"; estado: {res['status']}."
    return s


def example(RE, edge):
    out = []
    a, b1, b2 = RE[("A", "T0", None)], RE[("B1", "T0", None)], RE[("B2", "T0", None)]
    pick = next((i for i, c in enumerate(CASES) if a[i]["branch"] == "Sk>P" and a[i]["R"] is not None
                 and b1[i]["R"] is not None and a[i]["R"] != b1[i]["R"]), None)
    if pick is None:
        return ["No hay un análisis con trades resueltos distintos en A y B en T0."]
    c, d = CASES[pick], edge(CASES[pick])
    o = normalized(c, d)
    out.append(f"Análisis `{c['id'][:8]}`, {c['sym']}, ancla {c['anchor']:%Y-%m-%d %H:%M} GT, edge manual "
               f"{'long' if d > 0 else 'short'}; T0, sin vencimiento.")
    out.append("")
    out.append(f"- Niveles: EVP {c['evp']:.2f}, SI {c['si']:.2f}, E = (EVP + 2.2·SI)/3.2 = {px(o['e'], d):.2f}.")
    out.append(f"- S0 = Sk = {c['S']:.2f}; P = (S0 + E)/2 = {px(a[pick]['P'], d):.2f}. "
               "Sk ya está entre P y la EVP: rama Sk > P (en short los precios se espejan).")
    out.append(describe(c, d, a[pick], "A"))
    out.append(describe(c, d, b1[pick], "B1 (= B2 en esta rama)"))
    out.append(f"- Diferencia en este análisis: {b1[pick]['R'] - a[pick]['R']:+.2f}R (B − A).")
    return out


GATE_A_EXPECTED = "Reglas n=62 Σ +33.6 E+0.54 PF3.10 DD4.3"


def gate_a_line(path):
    """La fila "Edge real" del grupo "TOTAL 4 activos" de la sección de hipótesis, en la salida de run_all.py."""
    lines = open(path, encoding="utf-8").read().splitlines()
    k = next(i for i, x in enumerate(lines) if x.startswith("-- TOTAL 4 activos"))
    row = lines[k + 1]
    assert row.startswith("Edge real (como operás hoy)"), row
    return row


GATE_A_LINE = gate_a_line(os.environ["RUN_ALL_OUT"])
if GATE_A_EXPECTED not in GATE_A_LINE:
    print("COMPUERTA (a) FALLA:", GATE_A_LINE)
    sys.exit(1)

if __name__ == "__main__":
    main()
