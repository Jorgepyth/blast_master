import sys, os, sqlite3, collections; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim_lib import *
DATA = "/home/jorgecg/projects/trading/blast_master/.data"
byid = {c["id"]: c for c in CASES}
N = len(CASES)
# cuántos análisis cambia cada regla respecto del edge real
er = SELECTORS["Edge real (como operás hoy)"]
for k in ["Edge con regla H1", "Edge con regla H2", "Edge con reglas H1 + H2", "Edge H3a (P0 sistemático)", "Edge H3b (P0 + P2 sistemáticos)", "O2-v1.0 como filtro de la tesis"]:
    sel = SELECTORS[k]
    added = [c for c in CASES if er(c) == 0 and sel(c) != 0]
    dropped = [c for c in CASES if er(c) != 0 and sel(c) == 0]
    flipped = [c for c in CASES if er(c) * sel(c) == -1]
    def tot(cs, s, m): return sum(v for v in sim(cs, s, m) if v is not None)
    print(f"{k:34s} agrega {len(added):2d} (A {tot(added, sel, 'Solo structural entry (A)'):+.1f}, R1+2 {tot(added, sel, 'Reglas 1 + 2'):+.1f})  "
          f"saca {len(dropped):2d} (A {tot(dropped, er, 'Solo structural entry (A)'):+.1f}, R1+2 {tot(dropped, er, 'Reglas 1 + 2'):+.1f})  da vuelta {len(flipped)}")
# ---- análisis ejecutados vs no ejecutados
ex_ids = {t["trade_id"] for t in REAL}
X = [c for c in CASES if c["id"] in ex_ids]; NX = [c for c in CASES if c["id"] not in ex_ids]
print("\nanálisis con ejecución real:", len(X), "trades:", len(REAL), "| sin ejecución:", len(NX))
th = SELECTORS["Tesis (todos los análisis)"]
for name, grp in (("ejecutados", X), ("no ejecutados", NX)):
    for m in METHODS:
        s = stats(sim(grp, th, m), len(grp))
        print(f"  {name:13s} {m:27s} n={s['n']:2d} WR={s['wr']:4.0%} E={s['exp']:+.2f} tot={s['tot']:+6.2f} PF={s['pf']:.2f} R/an={s['per_an']:+.2f}")
    print(f"  {name:13s} S4e tesis {sum(c['s4s']==c['thesis'] for c in grp)}/{len(grp)}  S1 {sum(c['s1']==c['thesis'] for c in grp)}/{len(grp)}")
# ---- por trade: dónde entraste, dónde pusiste el stop y cómo salió, contra la simulación
rows = []
for t in REAL:
    c = byid[t["trade_id"]]; d = t["direction"]
    o = normalized(c, d)
    e_real = t["entry"] * d; sl_real = t["stop"] * d
    f = (o["s"] - e_real) / (o["s"] - o["e"]) if o["s"] != o["e"] else float("nan")   # 0 = market, 1 = E
    stop_ratio = (e_real - sl_real) / (e_real - o["sl"]) if e_real != o["sl"] else float("nan")  # 1 = stop en SI
    rows.append(dict(id=t["trade_id"][:8], sym=c["sym"], d=d, thesis=d == c["thesis"], f=f, stop_ratio=stop_ratio, R=t["R"],
                     A=mgmt(o, 1.0), R12=mgmt(o, 0.5, part=1.0), M=mgmt(o, 0.0), s1=c["s1"] == d, s4=c["s4s"] == d))
import pandas as pd
df = pd.DataFrame(rows)
pd.set_option("display.width", 220); pd.set_option("display.max_rows", 100)
print(df.round(2).to_string())
print("\nentrada real (f: 0=market, 1=E): mediana %.2f, p25 %.2f, p75 %.2f" % tuple(df.f.quantile([.5, .25, .75])))
print("stop real / distancia a SI: mediana %.2f, p25 %.2f, p75 %.2f;  stop más ajustado que SI (<0.95): %d de %d" % (*df.stop_ratio.quantile([.5, .25, .75]), (df.stop_ratio < .95).sum(), len(df)))
print("R real: ganadores", (df.R > 0).sum(), "media ganadores %.2f" % df.R[df.R > 0].mean(), "| perdedores", (df.R < 0).sum(), "media %.2f" % df.R[df.R < 0].mean())
print("ganadores reales chicos (0 < R < 1):", ((df.R > 0) & (df.R < 1)).sum())
print("S1 de los trades reales a favor:", df.s1.sum(), "de", len(df), "| S4e", df.s4.sum())
for col in ("A", "R12", "M"):
    v = df[col].dropna()
    print(f"  mismos trades, simulación {col}: llenaría {len(v)} de {len(df)}, ΣR {v.sum():+.2f}")
# real vs sim cuando el análisis acertó (S1) o falló
for ok in (True, False):
    g = df[df.s1 == ok]
    print(f"  análisis que {'acertaron' if ok else 'fallaron'} (S1): {len(g)} trades, R real Σ {g.R.sum():+.2f} (media {g.R.mean():+.2f}); A Σ {g.A.dropna().sum():+.2f}; market Σ {g.M.dropna().sum():+.2f}")
# skip_reason de los análisis no ejecutados
reasons = collections.Counter()
rr = collections.defaultdict(list)
for sym, db in (("XAUUSD", "flight_account_001_xauusd.db"), ("BTCUSD", "flight_account_002_btcusdtp.db")):
    con = sqlite3.connect(f"file:{DATA}/{db}?mode=ro", uri=True)
    for tid, sr in con.execute("select trade_id, skip_reason from tactical_audit where coalesce(order_filled,0)=0"):
        if tid in byid and tid not in ex_ids:
            rr[sr or "sin_razon"].append(tid)
    no_tac = [c["id"] for c in NX if c["sym"] == sym and not con.execute("select 1 from tactical_audit where trade_id=?", (c["id"],)).fetchone()]
    rr["sin_tactical_audit"] += no_tac
print("\nNo ejecutados por motivo (A y R1+2 en dirección de la tesis):")
for k, ids in rr.items():
    ids = list(dict.fromkeys(ids)); g = [byid[i] for i in ids]
    a = [v for v in sim(g, th, "Solo structural entry (A)") if v is not None]; r12 = [v for v in sim(g, th, "Reglas 1 + 2") if v is not None]
    print(f"  {k:24s} {len(g):2d} análisis; S4e tesis {sum(c['s4s']==c['thesis'] for c in g)}/{len(g)}; A {len(a)} trades Σ {sum(a):+.2f}; R1+2 {len(r12)} trades Σ {sum(r12):+.2f}")
# por activo
print()
for sname in ["Tesis (todos los análisis)", "Edge real (como operás hoy)", "O2-v1.0 como filtro de la tesis", "Edge con reglas H1 + H2", "Edge H3a (P0 sistemático)", "Edge H3b (P0 + P2 sistemáticos)"]:
    for sym in ("XAUUSD", "BTCUSD"):
        g = [c for c in CASES if c["sym"] == sym]
        a = stats(sim(g, SELECTORS[sname], "Solo structural entry (A)"), len(g)); b = stats(sim(g, SELECTORS[sname], "Reglas 1 + 2"), len(g))
        _, tr = real_for(g, SELECTORS[sname]); r = stats(tr, len(g))
        print(f"{sname:34s} {sym}: A n={a['n']} Σ{a['tot']:+.1f} | R1+2 n={b['n']} Σ{b['tot']:+.1f} | real n={r['n']} Σ{r['tot']:+.1f}")
