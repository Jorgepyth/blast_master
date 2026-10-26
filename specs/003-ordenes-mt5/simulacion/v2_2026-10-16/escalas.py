import sys, os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["DATASET"] = "dataset_ext.pkl"
from sim_lib import *
pre = [c for c in CASES if not c["prospective"]]

def norm2(c, d):
    if d > 0: s, tp, sl, H, L = c["S"], c["upper"], c["lower"], c["H2"], c["L2"]
    else:     s, tp, sl, H, L = -c["S"], -c["lower"], -c["upper"], -c["L2"], -c["H2"]
    return dict(s=s, tp=tp, sl=sl, e=(tp + RR*sl)/(1+RR), H=H, L=L)

def ladder(o, steps, evp_mode, f=0.5):
    """steps: [(R, fracción, nuevo stop en R)], el último cierra todo. evp_mode: 'final' (resto a EVP, como la regla 2),
    'cap' (EVP cierra todo lo que quede si llega antes), 'ignore'."""
    s = o["s"]; e = min(s - f*(s - o["e"]), s); sl = o["sl"]; evp = o["tp"]; H, L = o["H"], o["L"]
    if e < s:
        i = first((L <= e) | (H >= evp))
        if i == BIG or H[i] >= evp: return None
        if L[i] <= sl: return -1.0
        i0 = i + 1
    else: i0 = 0
    risk = e - sl; rem = 1.0; got = 0.0; stop = sl; k = 0
    evp_R = (evp - e)/risk
    for j in range(i0, len(H)):
        h, l = H[j], L[j]
        if l <= stop:                          # el stop primero (conservador)
            return got + rem*(stop - e)/risk
        if evp_mode in ("final", "cap") and h >= evp and (evp_mode == "final" or True):
            # 'final': el resto sale en EVP; 'cap': si EVP llega antes que el próximo escalón, cierra todo ahí
            if evp_mode == "final" or k >= len(steps) or evp_R <= steps[k][0]:
                return got + rem*evp_R
        while k < len(steps) and h >= e + steps[k][0]*risk:
            R, frac, newstop = steps[k]
            take = rem if (k == len(steps)-1 and evp_mode != "final") else frac
            got += take*R; rem -= take; k += 1
            if rem <= 1e-9: return got
            stop = e + newstop*risk
            if evp_mode == "cap" and h >= evp: return got + rem*evp_R
    return None

V = {
 "Reglas 1+2 (actual: 50% en +1R, resto a la validación)": dict(steps=[(1.0, 0.5, 0.0)], evp="final"),
 "Tu propuesta: 50% en +1R, 25% en +2R, 25% en +2.5R (ignora la validación)": dict(steps=[(1.0, 0.5, 0.0), (2.0, 0.25, 0.0), (2.5, 0.25, 0.0)], evp="ignore"),
 "Tu propuesta, pero la validación cierra todo si llega antes": dict(steps=[(1.0, 0.5, 0.0), (2.0, 0.25, 0.0), (2.5, 0.25, 0.0)], evp="cap"),
 "Tu propuesta, con stop a +1R después de +2R": dict(steps=[(1.0, 0.5, 0.0), (2.0, 0.25, 1.0), (2.5, 0.25, 1.0)], evp="ignore"),
}
CTX = {
 "Edge manual": lambda c: edge_dir(c),
 "Edge mixto (H3b)": lambda c: edge_dir(c, x0=o2_x0(c), x2=c["d600"] if c["d600"] is not None else 0.0),
 "O2 solo": lambda c: c["o2_dir"],
}
# validación: el motor nuevo con 'Reglas 1+2' debe dar lo mismo que mgmt()
for k, sel in CTX.items():
    a = [None if sel(c) == 0 else mgmt(normalized(c, sel(c)), 0.5, part=1.0) for c in pre]
    b = [None if sel(c) == 0 else ladder(norm2(c, sel(c)), [(1.0, 0.5, 0.0)], "final") for c in pre]
    print("validación", k, round(sum(x for x in a if x is not None), 2), round(sum(x for x in b if x is not None), 2))
# distancia a la validación en R desde la entrada de la regla 1
import numpy as np
dist = []
for c in pre:
    d = edge_dir(c)
    if d:
        o = norm2(c, d); e = min(o["s"] - 0.5*(o["s"]-o["e"]), o["s"]); dist.append((o["tp"]-e)/(e-o["sl"]))
dist = np.array(dist)
print("validación en R desde la entrada R1 (edge manual): mediana %.2f p25 %.2f p75 %.2f; >=2R: %d de %d; >=2.5R: %d" % (np.median(dist), *np.percentile(dist,[25,75]), (dist>=2).sum(), len(dist), (dist>=2.5).sum()))
for sym in ["XAUUSD", "BTCUSD", "US500", "USTEC", None]:
    cs = [c for c in pre if sym is None or c["sym"] == sym]
    print(f"\n-- {sym or 'TOTAL'} ({len(cs)})")
    for ck, sel in CTX.items():
        base = None
        for vk, v in V.items():
            r = [None if sel(c) == 0 else ladder(norm2(c, sel(c)), v["steps"], v["evp"]) for c in cs]
            s = stats(r, len(cs)); x = np.array(sorted(u for u in r if u is not None))
            dl = "" if base is None else " Δ%+.1f[%+.1f,%+.1f]" % paired_delta(r, base)
            base = base or r
            dist_out = __import__("collections").Counter(np.round(x, 2)).most_common(4)
            print(f"  {ck:17s} {vk[:44]:44s} n={s['n']:2d} WR={s['wr']:4.0%} E={s['exp']:+.2f} [{s['lo']:+.2f},{s['hi']:+.2f}] Σ{s['tot']:+6.1f} PF={s['pf']:.2f} DD={s['dd']:.1f} sin top5 {x[:-5].sum():+.1f}{dl}" + (f"  {dist_out}" if sym is None and ck == 'Edge manual' else ""))
