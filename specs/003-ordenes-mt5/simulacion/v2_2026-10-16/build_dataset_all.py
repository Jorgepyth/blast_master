"""
Dataset de TODOS los análisis hasta hoy, de los 4 activos (XAU, BTC, US500, US100/USTEC), con:
- verdad S4 estricto / S1 (mismo cálculo que tools/p0_prospectivo.py),
- O2-v1.0 SOLO para análisis con ancla <= 2026-10-09 17:00 (los posteriores son la población prospectiva: el P0
  sistemático nunca se calcula ni se muestra para ellos),
- D600 (P2 sistemático, que el operador ya ve en la vista P2),
- capas P0-P4, camino de velas hasta el primer toque de cualquier nivel, trades reales.
Solo lectura.
"""
import os, sys, pickle, sqlite3, collections
from datetime import datetime

WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
DATA = "/home/jorgecg/projects/trading/blast_master/.data"
sys.path.insert(0, WT)
os.environ.setdefault("ACCOUNTS_DATA_DIR", DATA)

import numpy as np
from tools import p0_sistematico as ps
from tools import p0_opcion2 as o2
from tools import p0_prospectivo as pp
from tools import p2_backtest
from tools.p2_model_feedback import model_p2
from tools.candle_bank import bank_csv_path
from core.candle_resolution import forward_path, horizon_end
from config.auto_resolution import MAX_HORIZON, RECOVERED_BACKDATED

CUTOFF = pp.POPULATION_START
FAR = datetime(2100, 1, 1)
BANK = os.path.join(DATA, "candle_bank")
SYMBOLS = {"XAUUSD": "flight_account_001_xauusd.db", "BTCUSD": "flight_account_002_btcusdtp.db",
           "US500": "flight_account_000_us500.db", "USTEC": "flight_account_003_us100.db"}

params = o2.MODELS_BY_NAME[pp.MODEL]
out, real_trades, skipped, excluded = [], [], [], {}
for symbol, db_name in SYMBOLS.items():
    db_path = os.path.join(DATA, db_name)
    bank_dir = os.path.join(BANK, symbol)
    candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS
               if os.path.exists(bank_csv_path(bank_dir, tf))}
    items, _ind, excl, counts = ps.load_analyses(db_path, symbol, candles, FAR)
    excluded[symbol] = dict(collections.Counter(e.reason for e in excl))
    ladder = {tf: candles[tf] for tf in ps.LADDER if candles.get(tf)}
    truths = {item.trade_id: ps.geometric_truth_at(item, ladder) for item in items}
    vec = ps.truth_vectors(items, truths)
    layers = pp.read_layers(db_path)
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    backdated = {r[0]: bool(r[1]) for r in con.execute("select id, is_backdated from unified_department")}
    for tid, ep, sl, rm, et in con.execute(
            "select trade_id, entry_price, stop_loss, r_multiple, entry_time from tactical_audit "
            "where order_filled = 1 and r_multiple is not null"):
        real_trades.append(dict(trade_id=tid, symbol=symbol, entry=ep, stop=sl, R=float(rm), entry_time=et,
                                direction=1 if ep > sl else -1))
    con.close()
    h1 = candles.get("1H", [])
    print(symbol, "en alcance", len(items), "excluidos", excluded[symbol], flush=True)
    for k, item in enumerate(items):
        prosp = item.anchor > CUTOFF
        if not vec["s4s_mask"][k]:
            skipped.append((symbol, item.trade_id[:8], truths[item.trade_id].code, prosp))
            continue
        if prosp:
            pred = {"direction": 0, "strength": None}
        else:
            market = ps.Market(symbol, ps.candles_until(candles, item.anchor))
            pred = o2.Opcion2(market, params).predict_at(item.anchor)
        st, raw, d600, _ = model_p2(p2_backtest.MODEL_D600, symbol, item.anchor, BANK)
        end = horizon_end(item.anchor, h1, MAX_HORIZON)
        T, H, L = [], [], []
        for bar in forward_path(item.anchor, ladder):
            if end is not None and bar.time >= end:
                break
            T.append((bar.time - item.anchor).total_seconds() / 3600); H.append(bar.high); L.append(bar.low)
            if bar.high >= item.upper or bar.low <= item.lower:
                break
        out.append(dict(
            id=item.trade_id, sym=symbol, anchor=item.anchor, S=item.start_price, upper=item.upper, lower=item.lower,
            evp=item.evp, si=item.si, thesis=1 if item.evp > item.start_price else -1,
            bias_stored=item.bias, s4s=int(vec["s4s"][k]), s1=int(vec["s1"][k]) if vec["s1_mask"][k] else None,
            op_p0=item.operator_dir, o2_dir=int(pred["direction"]), o2_strength=pred["strength"],
            d600=None if st != "ok" or d600 is None else float(d600), d600_status=st,
            layers=layers.get(item.trade_id, {}), is_backdated_db=backdated.get(item.trade_id, False),
            recovered=item.trade_id in RECOVERED_BACKDATED, prospective=prosp,
            T=np.array(T), H=np.array(H), L=np.array(L)))

out.sort(key=lambda o: o["anchor"])
pickle.dump(dict(cases=out, real=real_trades, skipped=skipped, excluded=excluded),
            open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dataset_all.pkl"), "wb"))
print("sin resolver S4e:", collections.Counter((s[0], s[2], s[3]) for s in skipped))
print("casos", len(out), collections.Counter(o["sym"] for o in out),
      "prospectivos", sum(o["prospective"] for o in out), "trades reales", len(real_trades),
      collections.Counter(t["symbol"] for t in real_trades))
