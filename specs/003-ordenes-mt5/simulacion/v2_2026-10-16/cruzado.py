import os, sys, collections
from datetime import datetime
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "kpis.py")).read().split("# Supuestos de costo")[0]
exec(src)

def r12x(c, d):
    if d > 0: s, tp, sl, H, L = c["S"], c["upper"], c["lower"], c["H"], c["L"]
    else: s, tp, sl, H, L = -c["S"], -c["lower"], -c["upper"], -c["L"], -c["H"]
    E = (tp + RR*sl)/(1+RR); e = min(s - 0.5*(s - E), s)
    if e < s:
        i = first((L <= e) | (H >= tp))
        if i == BIG: return "sin llenar", None
        if H[i] >= tp: return "cancelada", None
        if L[i] <= sl: return "pérdida", -1.0
        i0 = i + 1
    else: i0 = 0
    risk = e - sl; h, l = H[i0:], L[i0:]
    a, b, k = first(l <= sl), first(h >= tp), first(h >= e + risk)
    if min(a, b, k) == BIG: return "abierta", None
    if a <= k and a <= b: return "pérdida", -1.0
    if b < k: return "validación sin +1R", (tp - e)/risk
    if b == k: return "completa", (tp - e)/risk
    h2, l2 = h[k+1:], l[k+1:]; a2, b2 = first(l2 <= e), first(h2 >= tp)
    if min(a2, b2) == BIG: return "abierta", None
    return ("completa", 0.5 + 0.5*(tp - e)/risk) if b2 < a2 else ("parcial +0.5R", 0.5)

def struct(c, d):
    """S1 en la dirección d: el nivel de su lado se tocó primero. S4e: lo mismo en 48 h (0 = nada en 48 h)."""
    s4 = "confirmada" if c["s4s"] == d else "invalidada" if c["s4s"] == -d else "sin toque 48h"
    return s4

ORDER = ["completa", "validación sin +1R", "parcial +0.5R", "pérdida", "cancelada"]
for name, sel in CTX.items():
    tab = collections.defaultdict(lambda: [0, 0.0])
    sig = 0
    for c in CASES:
        d = sel(c)
        if not d: continue
        sig += 1
        ex, R = r12x(c, d); st = struct(c, d)
        tab[(ex, st)][0] += 1; tab[(ex, st)][1] += R or 0.0
    filled = sum(v[0] for (ex, _), v in tab.items() if ex in ORDER[:4])
    n = lambda f: sum(v[0] for k, v in tab.items() if f(*k))
    Rs = lambda f: sum(v[1] for k, v in tab.items() if f(*k))
    print(f"\n### {name}: {sig} señales, {filled} llenadas")
    print("   ejecución \\ estructura (S4e):", ["confirmada", "invalidada", "sin toque 48h"])
    for ex in ORDER:
        print(f"   {ex:20s}", [f"{tab[(ex, s)][0]} ({tab[(ex, s)][1]:+.1f}R)" for s in ("confirmada", "invalidada", "sin toque 48h")])
    eff = n(lambda ex, st: ex in ("completa", "validación sin +1R", "parcial +0.5R"))
    one = n(lambda ex, st: ex in ("completa", "parcial +0.5R"))
    full = n(lambda ex, st: ex in ("completa", "validación sin +1R"))
    cross = n(lambda ex, st: ex in ("completa", "validación sin +1R", "parcial +0.5R") and st == "confirmada")
    infl = n(lambda ex, st: ex == "parcial +0.5R" and st != "confirmada")
    strc = n(lambda ex, st: st == "confirmada")
    print(f"   WR efectivo (cierra en ganancia)        {eff}/{filled} = {eff/filled:.0%}")
    print(f"   WR +1R antes del stop                   {one}/{filled} = {one/filled:.0%}")
    print(f"   WR completo (llega a la validación)     {full}/{filled} = {full/filled:.0%}  R {Rs(lambda ex, st: ex in ('completa','validación sin +1R')):+.1f}")
    print(f"   WR cruzado (gana Y estructura confirma) {cross}/{filled} = {cross/filled:.0%}")
    print(f"   ganancias +0.5R con estructura NO confirmada: {infl} (R {Rs(lambda ex, st: ex == 'parcial +0.5R' and st != 'confirmada'):+.1f})")
    print(f"   WR estructural de las señales (S4e)     {strc}/{sig} = {strc/sig:.0%}")
    print(f"   llenadas con estructura confirmada {n(lambda ex, st: ex in ORDER[:4] and st=='confirmada')}/{filled}; canceladas confirmadas {tab[('cancelada','confirmada')][0]}")

# trades reales: con su entrada, su stop y la hora de entrada reales
print("\n### Ejecución real")
byid = {c["id"]: c for c in CASES}
rows = []
for t in REAL:
    c = byid.get(t["trade_id"])
    if c is None: continue
    d = t["direction"]
    try: et = datetime.fromisoformat(str(t["entry_time"]))
    except Exception: et = None
    one = None
    if et is not None:
        h = (et - c["anchor"]).total_seconds()/3600
        j = int(np.searchsorted(c["T"], h))
        H, L = (c["H"][j:], c["L"][j:]) if d > 0 else (-c["L"][j:], -c["H"][j:])
        e, sl = d*t["entry"], d*t["stop"]; risk = e - sl
        a, k = first(L <= sl), first(H >= e + risk)
        one = None if min(a, k) == BIG else (k < a)
    rows.append(dict(R=t["R"], st=struct(c, d), one=one))
N = len(rows)
eff = sum(r["R"] > 0 for r in rows); one = [r for r in rows if r["one"] is not None]
print(f"   operaciones {N}; WR efectivo (R>0) {eff}/{N} = {eff/N:.0%}; ganancia ≥1R {sum(r['R']>=1 for r in rows)}/{N}")
print(f"   tocó +1R (su propio riesgo) antes de su stop: {sum(r['one'] for r in one)}/{len(one)} = {sum(r['one'] for r in one)/len(one):.0%} (sin dato {N-len(one)})")
print(f"   tocó +1R pero cerró ≤ 0: {sum(r['one'] and r['R']<=0 for r in one)}")
for s in ("confirmada", "invalidada", "sin toque 48h"):
    g = [r for r in rows if r["st"] == s]
    print(f"   estructura {s:14s} {len(g):2d} ops, ganan {sum(r['R']>0 for r in g):2d}, R {sum(r['R'] for r in g):+.1f}")
