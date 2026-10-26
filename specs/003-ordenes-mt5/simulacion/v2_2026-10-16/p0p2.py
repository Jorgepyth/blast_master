import sys, os, collections; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
pre = [c for c in CASES if not c["prospective"]]
print("D600 por activo:", collections.Counter((c["sym"], c["d600_status"].split(":")[0]) for c in pre))
W0, W2 = 0.30/0.45, 0.15/0.45          # pesos de P0 y P2 del edge, renormalizados a 1
def dir_of(x0, x2, thr=0.26):
    s = (W0*x0 + W2*x2)/2.0
    return 1 if s >= thr else -1 if s <= -thr else 0
op0 = lambda c: layer_value(*c["layers"].get("P0", (None, None)))
op2 = lambda c: layer_value(*c["layers"].get("P2", (None, None)))
sy0 = lambda c: o2_x0(c)
sy2 = lambda c: c["d600"] if c["d600"] is not None else 0.0
SEL = {
 "Manual: tu P0 + tu P2": lambda c: dir_of(op0(c), op2(c)),
 "Sistemático: O2 + D600": lambda c: dir_of(sy0(c), sy2(c)),
 "Mixto: O2 + tu P2": lambda c: dir_of(sy0(c), op2(c)),
 "Mixto: tu P0 + D600": lambda c: dir_of(op0(c), sy2(c)),
 "Ref: edge completo (P0-P4)": lambda c: edge_dir(c),
}
def row(name, cs, sel, ref=None):
    d = [sel(c) for c in cs]; ops = [(x, c) for x, c in zip(d, cs) if x]
    h = sum(x == c["s4s"] for x, c in ops); rev = sum(x == -c["thesis"] for x, c in ops)
    out = f"  {name:28s} opina {len(ops):3d} (contra tesis {rev:2d}) S4e {h:3d}/{len(ops):<3d} {h/len(ops) if ops else 0:4.0%} neto {2*h-len(ops):+3d}"
    for m in ("Solo structural entry (A)", "Reglas 1 + 2"):
        v = sim(cs, sel, m); s = stats(v, len(cs))
        out += f" | {m[:6]} n={s['n']:2d} Σ{s['tot']:+6.1f} E{s['exp']:+.2f} PF{s['pf']:.2f}"
        if ref:
            dd = paired_delta(v, sim(cs, ref, m)); out += f" Δ{dd[0]:+.1f}[{dd[1]:+.1f},{dd[2]:+.1f}]"
    _, tr = real_for(cs, sel); s = stats(tr, len(cs))
    out += f" | real n={s['n']:2d} Σ{s['tot']:+5.1f}"
    print(out)
for sym in ["XAUUSD", "BTCUSD", "US500", "USTEC", None]:
    cs = [c for c in pre if sym is None or c["sym"] == sym]
    print(f"-- {sym or 'TOTAL'} ({len(cs)})")
    for k, s in SEL.items(): row(k, cs, s, ref=None if k.startswith("Manual") else SEL["Manual: tu P0 + tu P2"])
# acuerdo manual vs sistemático por capa
print()
for sym in ["XAUUSD", "BTCUSD", "US500", "USTEC", None]:
    cs = [c for c in pre if sym is None or c["sym"] == sym]
    sg = lambda x: (x > 0) - (x < 0)
    p0 = collections.Counter("ambos opinan, igual" if sg(op0(c))*sg(sy0(c)) == 1 else "ambos, opuestos" if sg(op0(c))*sg(sy0(c)) == -1 else "solo tú" if sg(op0(c)) else "solo sistema" if sg(sy0(c)) else "ninguno" for c in cs)
    p2 = collections.Counter("ambos opinan, igual" if sg(op2(c))*sg(sy2(c)) == 1 else "ambos, opuestos" if sg(op2(c))*sg(sy2(c)) == -1 else "solo tú" if sg(op2(c)) else "solo sistema" if sg(sy2(c)) else "ninguno" for c in cs)
    m = [sg(SEL["Manual: tu P0 + tu P2"](c)) for c in cs]; s_ = [sg(SEL["Sistemático: O2 + D600"](c)) for c in cs]
    ed = collections.Counter("igual" if a == b and a else "opuestos" if a*b == -1 else "solo manual" if a else "solo sistemático" if b else "ninguno" for a, b in zip(m, s_))
    print(sym or "TOTAL", "P0:", dict(p0), "| P2:", dict(p2), "| edge P0+P2:", dict(ed))
# acierto por capa individual (dirección de la capa sola)
print()
for sym in ["XAUUSD", "BTCUSD", "US500", "USTEC", None]:
    cs = [c for c in pre if sym is None or c["sym"] == sym]
    out = f"{sym or 'TOTAL':7s}"
    for nm, f in (("tu P0", op0), ("O2", sy0), ("tu P2", op2), ("D600", sy2)):
        v = [((f(c) > 0) - (f(c) < 0), c["s4s"]) for c in cs if f(c) != 0]
        h = sum(a == b for a, b in v); out += f" | {nm} {h}/{len(v)} ({h/len(v) if v else 0:.0%})"
    print(out)
