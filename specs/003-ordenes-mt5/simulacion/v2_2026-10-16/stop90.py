import os, sys, pickle, collections
WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
sys.path.insert(0, WT); os.environ.setdefault("ACCOUNTS_DATA_DIR", "/home/jorgecg/projects/trading/blast_master/.data")
import numpy as np
from cli.main import determine_market_bias, get_dir_val, get_str_val
from core.math_engine import calculate_edge_score
C = pickle.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean.pkl"), "rb"))
RR, BIG = 2.2, 10**9
def first(m):
    w = np.flatnonzero(m); return w[0] if len(w) else BIG
def edge_dir(c):
    xs = [get_dir_val(c["layers"].get(f"P{k}", (None, None))[0]) * get_str_val(c["layers"].get(f"P{k}", (None, None))[1]) for k in range(5)]
    b = determine_market_bias(calculate_edge_score(*xs)); return 1 if b == "Bullish" else -1 if b == "Bearish" else 0
def norm(c, d):
    if d > 0: return dict(s=c["S"], tp=c["upper"], sl=c["lower"], H=c["H"], L=c["L"])
    return dict(s=-c["S"], tp=-c["lower"], sl=-c["upper"], H=-c["L"], L=-c["H"])
def trade(o, f, k=1.0, part=False, watch=None):
    """f: fracción del camino S->E (1 = entrada estructural, 0.5 = regla 1). k: stop al k·distancia a SI.
    Devuelve dict(R en R propio, Rorig = R en R del stop original, touched=si tocó watch·riesgo en contra)."""
    s, tp, sl0, H, L = o["s"], o["tp"], o["sl"], o["H"], o["L"]
    E = (tp + RR*sl0)/(1+RR); e = min(s - f*(s - E), s)
    sl = e - k*(e - sl0); risk = e - sl; risk0 = e - sl0
    if e < s:
        i = first((L <= e) | (H >= tp))
        if i == BIG or H[i] >= tp: return None
        if L[i] <= sl: return dict(R=-1.0, Rorig=-k, touched=True)
        i0 = i + 1
    else: i0 = 0
    h, l = H[i0:], L[i0:]
    a, b = first(l <= sl), first(h >= tp)
    tw = first(l <= e - watch*risk0) if watch else BIG
    if not part:
        if min(a, b) == BIG: return None
        R = -1.0 if a <= b else (tp - e)/risk
        return dict(R=R, Rorig=R*k, touched=tw <= min(a, b))
    t = first(h >= e + risk)
    if min(a, b, t) == BIG: return None
    if a <= t and a <= b: R = -1.0
    elif b <= t: R = (tp - e)/risk
    else:
        a2, b2 = first(l[t+1:] <= e), first(h[t+1:] >= tp)
        if min(a2, b2) == BIG: return None
        R = 0.5 + (0.5*(tp - e)/risk if b2 < a2 else 0.0)
    return dict(R=R, Rorig=R*k, touched=None)
def stats(rs, key="R"):
    x = np.array([r[key] for r in rs if r is not None]); w, l = x[x > 0], x[x < 0]
    cum = np.cumsum(x); dd = float(np.max(np.maximum.accumulate(np.concatenate([[0], cum]))[1:] - cum))
    bs = np.random.default_rng(0).choice(x, (4000, len(x))).mean(1)
    srt = np.sort(x)
    return f"n={len(x):2d} WR={len(w)/len(x):4.0%} E={x.mean():+.2f} [{np.percentile(bs,2.5):+.2f},{np.percentile(bs,97.5):+.2f}] Σ{x.sum():+6.1f} PF={w.sum()/-l.sum():.2f} DD={dd:.1f} sin top5 {srt[:-5].sum():+.1f}"
SEL = {"Edge manual": edge_dir, "Tesis (todos)": lambda c: c["thesis"]}
# ---- 1. verificar la estadística: si el precio llegó a -0.9R (90% del camino a SI), ¿cuántos terminaron perdiendo?
print("== 1. Trades llenados con stop en SI: ¿qué pasó después de tocar X·R en contra? ==")
for sname, sel in SEL.items():
    for f, fl in ((1.0, "entrada E"), (0.5, "regla 1")):
        rs = [trade(norm(c, sel(c)), f, 1.0, watch=0.9) if sel(c) else None for c in C]
        for w in (0.5, 0.7, 0.8, 0.9, 0.95):
            rr = [trade(norm(c, sel(c)), f, 1.0, watch=w) if sel(c) else None for c in C]
            rr = [r for r in rr if r is not None]
            t = [r for r in rr if r["touched"]]; wins_t = sum(r["R"] > 0 for r in t)
            nt = [r for r in rr if not r["touched"]]
            allw = sum(r["R"] > 0 for r in rr)
            print(f"  {sname:13s} {fl:9s} tocó -{w:.2f}R: {len(t):2d} de {len(rr)} llenados; de esos ganaron {wins_t} ({wins_t/len(t) if t else 0:.0%}); "
                  f"ganadores que tocaron: {wins_t}/{allw} ({wins_t/allw:.0%}); WR de los que no tocaron {sum(r['R']>0 for r in nt)}/{len(nt)}")
# ---- 2. simulación con el stop acortado
print("\n== 2. Stop al k·distancia a SI (R medido con el riesgo de cada trade; 'Rorig' = mismos lotes que con SI) ==")
for sname, sel in SEL.items():
    for f, part, lab in ((1.0, False, "Solo structural entry"), (0.5, True, "Reglas 1+2")):
        print(f"-- {sname} · {lab}")
        for k in (1.0, 0.95, 0.9, 0.85, 0.8):
            rs = [trade(norm(c, sel(c)), f, k, part=part) if sel(c) else None for c in C]
            print(f"   k={k:.2f}  R propio: {stats(rs)} | mismos lotes: {stats(rs, 'Rorig').split(' E=')[1].split(' PF')[0]}")
# ---- 3. por activo con k=0.9 vs 1.0 (edge manual, reglas 1+2 y A)
print("\n== 3. Por activo (edge manual) ==")
for sym in ("XAUUSD", "BTCUSD", "US500", "USTEC"):
    cs = [c for c in C if c["sym"] == sym]
    for f, part, lab in ((1.0, False, "A"), (0.5, True, "R1+2")):
        line = f"  {sym:7s} {lab:5s}"
        for k in (1.0, 0.9):
            rs = [trade(norm(c, edge_dir(c)), f, k, part=part) if edge_dir(c) else None for c in cs]
            x = [r["R"] for r in rs if r is not None]
            line += f" | k={k}: n={len(x)} Σ{sum(x):+.1f}"
        print(line)
