import sys, os, collections; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
pre = [c for c in CASES if not c["prospective"]]
CTX = {
 "1. Edge manual (P0-P4 tuyos)": lambda c: edge_dir(c),
 "2. Edge mixto (P0+P2 sist., P1/P3/P4 tuyos)": lambda c: edge_dir(c, x0=o2_x0(c), x2=c["d600"] if c["d600"] is not None else 0.0),
 "3. O2-v1.0 solo": lambda c: c["o2_dir"],
}
ref = CTX["1. Edge manual (P0-P4 tuyos)"]
for sym in ["XAUUSD", "BTCUSD", "US500", "USTEC", None]:
    cs = [c for c in pre if sym is None or c["sym"] == sym]
    print(f"-- {sym or 'TOTAL'} ({len(cs)})")
    for k, sel in CTX.items():
        d = [sel(c) for c in cs]; ops = [(x, c) for x, c in zip(d, cs) if x]
        h = sum(x == c["s4s"] for x, c in ops); rev = sum(x == -c["thesis"] for x, c in ops)
        out = f"  {k:44s} opina {len(ops):3d} (contra tesis {rev:2d}) S4e {h:3d}/{len(ops):<3d} {h/len(ops) if ops else 0:4.0%} neto {2*h-len(ops):+3d}"
        for m in ("Market al analizar", "Solo structural entry (A)", "Reglas 1 + 2"):
            v = sim(cs, sel, m); s = stats(v, len(cs))
            out += f" | {m[:6]} n={s['n']:2d} Σ{s['tot']:+6.1f} E{s['exp']:+.2f} PF{s['pf']:.2f} DD{s['dd']:.1f}"
            if sel is not ref and m != "Market al analizar":
                dd = paired_delta(v, sim(cs, ref, m)); out += f" Δ{dd[0]:+.1f}[{dd[1]:+.1f},{dd[2]:+.1f}]"
        _, tr = real_for(cs, sel); s = stats(tr, len(cs))
        out += f" | real n={s['n']:2d} Σ{s['tot']:+5.1f}"
        print(out)
# coincidencias entre contextos (total)
sg = lambda x: (x > 0) - (x < 0)
for a, b in (("1. Edge manual (P0-P4 tuyos)", "2. Edge mixto (P0+P2 sist., P1/P3/P4 tuyos)"), ("1. Edge manual (P0-P4 tuyos)", "3. O2-v1.0 solo"), ("2. Edge mixto (P0+P2 sist., P1/P3/P4 tuyos)", "3. O2-v1.0 solo")):
    cnt = collections.Counter()
    hits = collections.defaultdict(lambda: [0, 0])
    for c in pre:
        x, y = CTX[a](c), CTX[b](c)
        k = "igual" if x == y and x else "opuestos" if x * y == -1 else "solo 1º" if x else "solo 2º" if y else "ninguno"
        cnt[k] += 1
        d = x or y
        if d: hits[k][0] += d == c["s4s"]; hits[k][1] += 1
    print(a[:2], "vs", b[:2], dict(cnt), {k: f"{v[0]}/{v[1]}" for k, v in hits.items()})
# sin los 5 mejores y por mitades (total)
half = len(pre)//2
for k, sel in CTX.items():
    for m in ("Solo structural entry (A)", "Reglas 1 + 2"):
        v = sim(pre, sel, m); x = np.array(sorted(u for u in v if u is not None))
        print(f"{k[:2]} {m[:6]} Σ{x.sum():+.1f} sin top5 {x[:-5].sum():+.1f} mitades {sum(u for u in v[:half] if u is not None):+.1f}/{sum(u for u in v[half:] if u is not None):+.1f}")
