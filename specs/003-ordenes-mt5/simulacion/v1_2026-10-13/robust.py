import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
import numpy as np
half = len(CASES)//2
for sname in ["Tesis (todos los análisis)", "Edge real (como operás hoy)", "O2-v1.0 solo (decisión principal)", "O2-v1.0 como filtro de la tesis", "Edge con reglas H1 + H2", "Edge H3a (P0 sistemático)", "Edge H3b (P0 + P2 sistemáticos)"]:
    line = f"{sname:34s}"
    for m in ("Solo structural entry (A)", "Reglas 1 + 2"):
        v = sim(CASES, SELECTORS[sname], m)
        x = np.array(sorted([u for u in v if u is not None]))
        h1 = sum(u for u in v[:half] if u is not None); h2 = sum(u for u in v[half:] if u is not None)
        line += f" | {m[:8]}: Σ{x.sum():+.1f} sin top5 {x[:-5].sum():+.1f} 1ª mitad {h1:+.1f} 2ª {h2:+.1f}"
    print(line)
_, tr = real_for(CASES, SELECTORS["Tesis (todos los análisis)"])
x = np.array(sorted(t["R"] for t in REAL)); print("real todas: Σ%+.1f sin top5 %+.1f" % (x.sum(), x[:-5].sum()))
print("corte de mitades en", CASES[half]["anchor"])
