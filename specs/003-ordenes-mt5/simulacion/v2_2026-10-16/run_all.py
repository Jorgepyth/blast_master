import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
import numpy as np
SYMS = ["XAUUSD", "BTCUSD", "US500", "USTEC"]
def acc(cs, sel):
    v = [(sel(c), c["s4s"]) for c in cs if sel(c) != 0]
    h = sum(d == t for d, t in v if t != 0); return h, len(v)
def line(name, cs, sel, ref=None):
    h, n = acc(cs, sel)
    out = f"{name:38s} S4e {h:3d}/{n:<3d}"
    for m in ("E puro", "Solo structural entry (A)", "Market al analizar", "Reglas 1 + 2"):
        v = sim(cs, sel, m); s = stats(v, len(cs))
        out += f" | {m[:6]} n={s['n']:2d} Σ{s['tot']:+6.1f} E{s['exp']:+.2f} PF{s['pf']:.2f} DD{s['dd']:.1f}"
        if ref and m in ("Solo structural entry (A)", "Reglas 1 + 2"):
            d = paired_delta(v, sim(cs, ref, m)); out += f" Δ{d[0]:+.1f}[{d[1]:+.1f},{d[2]:+.1f}]"
    _, tr = real_for(cs, sel); s = stats(tr, len(cs))
    out += f" | real n={s['n']:2d} Σ{s['tot']:+5.1f} E{s['exp']:+.2f}"
    print(out)
print("=== TODOS LOS ANÁLISIS (incluye los 4 posteriores al 09-10), por activo y total ===")
for sym in SYMS + [None]:
    cs = [c for c in CASES if sym is None or c["sym"] == sym]
    print(f"-- {sym or 'TOTAL'} ({len(cs)} análisis)")
    for k, sel in BASE_SELECTORS.items(): line(k, cs, sel)
allr = [t["R"] for t in REAL]; s = stats(allr, 1)
print("real tal cual, todas las filas:", s["n"], f"Σ{s['tot']:+.2f} E{s['exp']:+.2f} PF{s['pf']:.2f}", {sym: round(sum(t['R'] for t in REAL if t['symbol']==sym),2) for sym in SYMS})
pre = [c for c in CASES if not c["prospective"]]
print(f"\n=== HIPÓTESIS (solo ancla <= 09-10 17:00: {len(pre)} análisis) ===")
er = BASE_SELECTORS["Edge real (como operás hoy)"]
for grp, cs in (("TOTAL 4 activos", pre), ("XAU+BTC", [c for c in pre if c["sym"] in ("XAUUSD", "BTCUSD")]), ("US500+USTEC", [c for c in pre if c["sym"] in ("US500", "USTEC")])):
    print(f"-- {grp} ({len(cs)})")
    line("Edge real (como operás hoy)", cs, er)
    for k, sel in HYP_SELECTORS.items(): line(k, cs, sel, ref=None if k.startswith("Casos") else er)
