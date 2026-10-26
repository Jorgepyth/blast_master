import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
import collections
print("casos", len(CASES), "backdated en DB:", sum(c["is_backdated_db"] for c in CASES), "recuperados:", sum(c["recovered"] for c in CASES))
c90 = [c for c in CASES if not c["is_backdated_db"]]
print("subconjunto del 3-oct:", len(c90), collections.Counter(c["sym"] for c in c90))
print("incompletos (horizonte no llega):", sum(not c["complete"] for c in CASES))
th = SELECTORS["Tesis (todos los análisis)"]
for m in METHODS:
    s = stats(sim(c90, th, m), 90)
    print(f"  90 tesis {m:28s} n={s['n']} tot={s['tot']:+.2f} E={s['exp']:+.3f} PF={s['pf']:.2f} DD={s['dd']:.1f} R/an={s['per_an']:+.3f}")
# trades reales dentro de los 90
ids90 = {c["id"] for c in c90}
r90 = [t["R"] for t in REAL if t["trade_id"] in ids90]
print("reales: todas las filas", len(REAL), "ΣR %.2f" % sum(t["R"] for t in REAL), "| dentro de los 90:", len(r90), "ΣR %.2f" % sum(r90))
r97 = [t for t in REAL if t["trade_id"] in {c["id"] for c in CASES}]
print("reales dentro de los 97:", len(r97), "ΣR %.2f" % sum(t["R"] for t in r97))
# dirección real vs tesis
byid = {c["id"]: c for c in CASES}
print("dirección real vs tesis:", collections.Counter(t["direction"] == byid[t["trade_id"]]["thesis"] for t in r97))
# cifras S4 estricto publicadas (p0_prospectivo sobre los 97)
def acc(sel):
    v = [(sel(c), c["s4s"]) for c in CASES if sel(c) != 0]
    h = sum(d == t for d, t in v if t != 0)
    return f"{h}/{len(v)} neto {h - (len(v) - h):+d}"
for k in ["Tesis (todos los análisis)", "Edge real (como operás hoy)", "O2-v1.0 solo (decisión principal)", "Edge H3a (P0 sistemático)", "Edge H3b (P0 + P2 sistemáticos)", "Casos H1 (tu P0, sistema sin opinión)", "Casos H2 (tu P0 contra tu tesis)", "P0 del operador solo"]:
    print(f"  S4e {k:40s} {acc(SELECTORS[k])}")
print("edge recalculado == guardado:", sum((edge_dir(c) == (1 if c['bias_stored']=='Bullish' else -1 if c['bias_stored']=='Bearish' else 0)) for c in CASES), "/97")
print("D600 status:", collections.Counter(c["d600_status"].split(':')[0] for c in CASES))
print("O2 contra la tesis:", sum(c["o2_dir"] == -c["thesis"] for c in CASES), "a favor:", sum(c["o2_dir"] == c["thesis"] for c in CASES), "sin opinión:", sum(c["o2_dir"] == 0 for c in CASES))
