import sys, os, json; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
N = len(CASES)
res = {}
base_edge = SELECTORS["Edge real (como operás hoy)"]
for sname, sel in SELECTORS.items():
    dirs = [sel(c) for c in CASES]
    ops = sum(d != 0 for d in dirs)
    hits = sum(d == c["s4s"] for d, c in zip(dirs, CASES) if d != 0 and c["s4s"] != 0)
    s1h = sum(d == c["s1"] for d, c in zip(dirs, CASES) if d != 0 and c["s1"])
    s1n = sum(1 for d, c in zip(dirs, CASES) if d != 0 and c["s1"])
    rev = sum(d == -c["thesis"] for d, c in zip(dirs, CASES))
    row = dict(opinions=ops, s4e_hits=hits, s1_hits=s1h, s1_n=s1n, reversed=rev, methods={})
    print(f"\n### {sname}: opina {ops}, S4e {hits}/{ops}, S1 {s1h}/{s1n}, contra la tesis {rev}")
    for m in METHODS:
        v = sim(CASES, sel, m); s = stats(v, N)
        dv = paired_delta(v, sim(CASES, base_edge, m))
        row["methods"][m] = dict(s, delta_vs_edge=dv)
        if s["n"]:
            print(f"  {m:27s} n={s['n']:2d} WR={s['wr']:4.0%} E={s['exp']:+.2f} [{s['lo']:+.2f},{s['hi']:+.2f}] tot={s['tot']:+6.2f} PF={s['pf']:.2f} DD={s['dd']:4.1f} R/an97={s['per_an']:+.3f}  Δvs edge {dv[0]:+.1f} [{dv[1]:+.1f},{dv[2]:+.1f}]")
    v, trades = real_for(CASES, sel); s = stats(trades, N)
    dv = paired_delta(v, real_for(CASES, base_edge)[0])
    row["methods"]["Real"] = dict(s, delta_vs_edge=dv)
    if s["n"]:
        print(f"  {'Real (tus ejecuciones)':27s} n={s['n']:2d} WR={s['wr']:4.0%} E={s['exp']:+.2f} [{s['lo']:+.2f},{s['hi']:+.2f}] tot={s['tot']:+6.2f} PF={s['pf']:.2f} DD={s['dd']:4.1f} R/an97={s['per_an']:+.3f}  Δvs edge {dv[0]:+.1f} [{dv[1]:+.1f},{dv[2]:+.1f}]")
    res[sname] = row
# todas las ejecuciones reales, sin selector
allr = [t["R"] for t in sorted(REAL, key=lambda t: str(t["entry_time"]))]
s = stats(allr, N); res["_real_all"] = s
print(f"\nREAL tal cual: n={s['n']} WR={s['wr']:.0%} E={s['exp']:+.2f} [{s['lo']:+.2f},{s['hi']:+.2f}] tot={s['tot']:+.2f} PF={s['pf']:.2f} DD={s['dd']:.1f}")
json.dump(res, open("results.json", "w"), default=float, indent=1)
