"""
KPIs para accionistas: Reglas 1+2 aplicadas a tres contextos (edge manual, edge mixto H3b, O2 solo).
Población: análisis medibles de XAU, BTC, US500 y US100 con ancla <= 2026-10-09 17:00 (los posteriores son la
población prospectiva: el P0 sistemático nunca se calcula para ellos). Solo lectura.
"""
import os, sys, pickle, sqlite3, collections, json
from datetime import datetime, timedelta
WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
DATA = "/home/jorgecg/projects/trading/blast_master/.data"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WT); os.environ.setdefault("ACCOUNTS_DATA_DIR", DATA)
import numpy as np

CACHE = os.path.join(HERE, "kpi_dataset.pkl")
if not os.path.exists(CACHE):
    from tools import p0_sistematico as ps, p0_opcion2 as o2, p0_prospectivo as pp, p2_backtest
    from tools.p2_model_feedback import model_p2
    from tools.candle_bank import bank_csv_path
    from core.candle_resolution import forward_path, horizon_end
    from config.auto_resolution import MAX_HORIZON
    SYMBOLS = {"XAUUSD": "flight_account_001_xauusd.db", "BTCUSD": "flight_account_002_btcusdtp.db",
               "US500": "flight_account_000_us500.db", "USTEC": "flight_account_003_us100.db"}
    params = o2.MODELS_BY_NAME[pp.MODEL]
    cases, real = [], []
    for sym, db in SYMBOLS.items():
        dbp = os.path.join(DATA, db); bank = os.path.join(DATA, "candle_bank", sym)
        candles = {tf: ps.read_candles(bank_csv_path(bank, tf)) for tf in ps.ALL_TFS if os.path.exists(bank_csv_path(bank, tf))}
        items, _, _, _ = ps.load_analyses(dbp, sym, candles, datetime(2100, 1, 1))
        items = [i for i in items if i.anchor <= pp.POPULATION_START]          # nunca la población prospectiva
        ladder = {tf: candles[tf] for tf in ps.LADDER if candles.get(tf)}
        truths = {i.trade_id: ps.geometric_truth_at(i, ladder) for i in items}
        vec = ps.truth_vectors(items, truths)
        layers = pp.read_layers(dbp); h1 = candles.get("1H", [])
        con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
        created = dict(con.execute("select id, created_at from unified_department"))
        for tid, ep, sl, rm, et in con.execute("select trade_id, entry_price, stop_loss, r_multiple, entry_time from tactical_audit where order_filled=1 and r_multiple is not null"):
            real.append(dict(trade_id=tid, sym=sym, entry=ep, stop=sl, R=float(rm), entry_time=et, created=created.get(tid), direction=1 if ep > sl else -1))
        con.close()
        for k, it in enumerate(items):
            if not vec["s4s_mask"][k]: continue
            pred = o2.Opcion2(ps.Market(sym, ps.candles_until(candles, it.anchor)), params).predict_at(it.anchor)
            st, _, d600, _ = model_p2(p2_backtest.MODEL_D600, sym, it.anchor, os.path.join(DATA, "candle_bank"))
            end = horizon_end(it.anchor, h1, MAX_HORIZON); T, H, L = [], [], []
            for bar in forward_path(it.anchor, ladder):
                if end is not None and bar.time >= end: break
                T.append((bar.time - it.anchor).total_seconds()/3600); H.append(bar.high); L.append(bar.low)
                if bar.high >= it.upper or bar.low <= it.lower: break
            cases.append(dict(id=it.trade_id, sym=sym, anchor=it.anchor, S=it.start_price, upper=it.upper, lower=it.lower,
                              thesis=1 if it.evp > it.start_price else -1, s4s=int(vec["s4s"][k]), op_p0=it.operator_dir,
                              o2_dir=int(pred["direction"]), o2_strength=pred["strength"],
                              d600=float(d600) if st == "ok" and d600 is not None else None,
                              layers=layers.get(it.trade_id, {}), T=np.array(T), H=np.array(H), L=np.array(L)))
        print(sym, "ok", flush=True)
    cases.sort(key=lambda c: c["anchor"])
    pickle.dump(dict(cases=cases, real=real), open(CACHE, "wb"))

D = pickle.load(open(CACHE, "rb")); CASES, REAL = D["cases"], D["real"]
from cli.main import determine_market_bias, get_dir_val, get_str_val
from core.math_engine import calculate_edge_score
RR, BIG = 2.2, 10**9
def first(m):
    w = np.flatnonzero(m); return w[0] if len(w) else BIG
def lv(d, s): return get_dir_val(d) * get_str_val(s)
def edge(c, x0=None, x2=None):
    xs = [lv(*c["layers"].get(f"P{k}", (None, None))) for k in range(5)]
    if x0 is not None: xs[0] = x0
    if x2 is not None: xs[2] = x2
    b = determine_market_bias(calculate_edge_score(*xs)); return 1 if b == "Bullish" else -1 if b == "Bearish" else 0
CTX = {"Edge manual": lambda c: edge(c),
       "Edge mixto": lambda c: edge(c, x0=c["o2_dir"]*get_str_val(c["o2_strength"]), x2=c["d600"] if c["d600"] is not None else 0.0),
       "O2 solo": lambda c: c["o2_dir"]}

def r12(c, d):
    """Reglas 1+2 con tiempos. Devuelve dict(status, R, t_fill, t_exit, risk_px, past)."""
    if d > 0: s, tp, sl, H, L = c["S"], c["upper"], c["lower"], c["H"], c["L"]
    else: s, tp, sl, H, L = -c["S"], -c["lower"], -c["upper"], -c["L"], -c["H"]
    T = c["T"]; E = (tp + RR*sl)/(1+RR); e = min(s - 0.5*(s - E), s); past = e >= s
    if not past:
        i = first((L <= e) | (H >= tp))
        if i == BIG: return dict(status="sin llenar")
        if H[i] >= tp: return dict(status="cancelada")
        if L[i] <= sl: return dict(status="ok", R=-1.0, t_fill=T[i], t_exit=T[i], risk_px=e-sl, past=False, d=d)
        i0, tf = i+1, T[i]
    else: i0, tf = 0, 0.0
    risk = e - sl; h, l, t = H[i0:], L[i0:], T[i0:]
    a, b, k = first(l <= sl), first(h >= tp), first(h >= e + risk)
    if min(a, b, k) == BIG: return dict(status="abierta")
    out = dict(status="ok", t_fill=tf, risk_px=risk, past=past, d=d)
    if a <= k and a <= b: return dict(out, R=-1.0, t_exit=t[a])
    if b <= k: return dict(out, R=(tp-e)/risk, t_exit=t[b])
    h2, l2, t2 = h[k+1:], l[k+1:], t[k+1:]; a2, b2 = first(l2 <= e), first(h2 >= tp)
    if min(a2, b2) == BIG: return dict(status="abierta")
    return dict(out, R=0.5 + (0.5*(tp-e)/risk if b2 < a2 else 0.0), t_exit=t2[min(a2, b2)])

# Supuestos de costo (spread de ida y vuelta, en puntos de precio) — estimación, no medida
SPREAD = {"XAUUSD": 0.30, "BTCUSD": 15.0, "US500": 0.6, "USTEC": 1.8}
RISK_PCT = 0.01
ts = lambda c, h: c["anchor"] + timedelta(hours=float(h))

def kpis(sel, cases=CASES):
    rows, st = [], collections.Counter()
    for c in cases:
        d = sel(c)
        if not d: continue
        r = r12(c, d); st[r["status"]] += 1
        if r["status"] != "ok": continue
        cost = SPREAD[c["sym"]] / r["risk_px"]
        rows.append(dict(c=c, R=r["R"], Rn=r["R"] - cost, cost=cost, fill=ts(c, r["t_fill"]), exit=ts(c, r["t_exit"]),
                         past=r["past"], d=d, lev=RISK_PCT * abs(c["S"]) / r["risk_px"]))
    rows.sort(key=lambda x: x["exit"])
    R = np.array([x["R"] for x in rows]); Rn = np.array([x["Rn"] for x in rows])
    w, l = Rn[Rn > 0], Rn[Rn < 0]
    eq = np.cumprod(1 + RISK_PCT*Rn); peak = np.maximum.accumulate(np.concatenate([[1], eq]))[1:]
    mdd = float((eq/peak - 1).min())
    cumR = np.cumsum(Rn); mddR = float(np.max(np.maximum.accumulate(np.concatenate([[0], cumR]))[1:] - cumR))
    t0 = min(x["fill"] for x in rows); t1 = max(x["exit"] for x in rows); yrs = (t1 - t0).days/365.25
    cagr = eq[-1]**(1/yrs) - 1
    months = collections.OrderedDict()
    for x in rows: months.setdefault(x["exit"].strftime("%Y-%m"), []).append(x["Rn"])
    # meses sin trades cuentan como 0
    allm = []; m = datetime(t0.year, t0.month, 1)
    while m <= t1: allm.append(m.strftime("%Y-%m")); m = datetime(m.year + (m.month == 12), m.month % 12 + 1, 1)
    mret = np.array([np.prod([1 + RISK_PCT*r for r in months.get(k, [])]) - 1 for k in allm])
    mR = np.array([sum(months.get(k, [])) for k in allm])
    sharpe = mret.mean()/mret.std(ddof=1)*np.sqrt(12)
    dd_dev = np.sqrt(np.mean(np.minimum(mret, 0)**2)); sortino = mret.mean()/dd_dev*np.sqrt(12) if dd_dev else float("inf")
    var95 = float(np.percentile(Rn, 5)); es95 = float(Rn[Rn <= var95].mean())
    # exposición concurrente
    ev = sorted([(x["fill"], 1, x["d"]) for x in rows] + [(x["exit"], -1, x["d"]) for x in rows], key=lambda e: (e[0], e[1]))
    op = net = mx = mxn = 0
    for _, k, d in ev:
        op += k; net += k*d; mx = max(mx, op); mxn = max(mxn, abs(net))
    # fuera de muestra: US500 + USTEC (no se usaron para definir las reglas 1+2 ni para calibrar O2)
    oos = [x["Rn"] for x in rows if x["c"]["sym"] in ("US500", "USTEC")]
    ops = sum(st.values())
    return dict(
        opiniones=ops, trades=len(rows), estados=dict(st),
        net_R_bruto=R.sum(), costo_R=float(R.sum() - Rn.sum()), net_R=Rn.sum(),
        roi_simple=RISK_PCT*Rn.sum(), roi_comp=eq[-1]-1, cagr=cagr, anos=yrs, desde=str(t0.date()), hasta=str(t1.date()),
        expectancy=Rn.mean(), pf=w.sum()/-l.sum(), avg_trade=Rn.mean(),
        mdd_pct=mdd, mdd_R=mddR, sharpe=sharpe, sortino=sortino, calmar=cagr/abs(mdd), meses=len(allm),
        var95_R=var95, es95_R=es95, var95_mes=float(np.percentile(mret, 5)) if len(mret) >= 5 else float(mret.min()),
        max_simult=mx, max_neta=mxn, lev_med=float(np.median([x["lev"] for x in rows])), lev_p90=float(np.percentile([x["lev"] for x in rows], 90)),
        win_rate=float((Rn > 0).mean()), avg_win=w.mean(), avg_loss=-l.mean(), wl=w.mean()/-l.mean(), recovery=Rn.sum()/mddR,
        oos_n=len(oos), oos_R=float(sum(oos)), meses_pos=int((mR > 0).sum()), meses_R=[round(v, 1) for v in mR], meses_lbl=allm,
        mes_std=float(mR.std(ddof=1)),
        fill_rate=len(rows)/ops, cancel_ratio=st["cancelada"]/len(rows), sin_llenar=st["sin llenar"], abiertas=st["abierta"],
        mejora_precio=sum(x["past"] for x in rows),
        t_fill_med_h=float(np.median([(x["fill"] - x["c"]["anchor"]).total_seconds()/3600 for x in rows if not x["past"]])),
        t_trade_med_h=float(np.median([(x["exit"] - x["fill"]).total_seconds()/3600 for x in rows])),
        costo_med_R=float(np.median([x["cost"] for x in rows])),
        top5_sin=float(np.sort(Rn)[:-5].sum()),
    )

out = {k: kpis(s) for k, s in CTX.items()}
# ejecución real (todas las ejecuciones con R) y brecha contra la simulación en los mismos análisis
byid = {c["id"]: c for c in CASES}
rr = [t for t in REAL if t["trade_id"] in byid]
lat = []
for t in REAL:
    try:
        et = datetime.fromisoformat(str(t["entry_time"])); cr = datetime.fromisoformat(str(t["created"]))
        lat.append((et - cr).total_seconds()/60)
    except Exception: pass
same = []
for t in rr:
    r = r12(byid[t["trade_id"]], t["direction"])
    if r["status"] == "ok": same.append((t["R"], r["R"]))
real = dict(n=len(REAL), n_pob=len(rr), R=sum(t["R"] for t in REAL), R_pob=sum(t["R"] for t in rr),
            mismos_n=len(same), mismos_real=sum(a for a, _ in same), mismos_sim=sum(b for _, b in same),
            lat_min_med=float(np.median(lat)) if lat else None, lat_n=len(lat),
            lat_p95=float(np.percentile(lat, 95)) if lat else None, lat_neg=sum(v < 0 for v in lat))
print(json.dumps(dict(ctx=out, real=real, n_cases=len(CASES), por_activo=collections.Counter(c["sym"] for c in CASES)), default=float, indent=1, ensure_ascii=False))
