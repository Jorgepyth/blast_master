import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "p0p2.py")).read().split("def row")[0])
sel = SEL["Sistemático: O2 + D600"]
for lab, f in (("a favor de tu tesis", lambda c: sel(c) == c["thesis"]), ("contra tu tesis", lambda c: sel(c) == -c["thesis"])):
    cs = [c for c in pre if f(c)]
    h = sum(sel(c) == c["s4s"] for c in cs)
    a = [v for v in sim(cs, sel, "Solo structural entry (A)") if v is not None]; b = [v for v in sim(cs, sel, "Reglas 1 + 2") if v is not None]
    print(f"{lab}: {len(cs)} análisis, S4e {h}/{len(cs)}, A {len(a)} trades Σ{sum(a):+.1f}, R1+2 {len(b)} Σ{sum(b):+.1f}")
