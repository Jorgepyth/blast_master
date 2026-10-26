"""
Arma el dataset de los análisis retrospectivos (ancla <= 2026-10-09 17:00 GT, XAU + BTC), con:
- la verdad S4 estricto / S1 (mismo cálculo que tools/p0_prospectivo.py),
- O2-v1.0 (dirección y fuerza, código congelado, velas cerradas en el ancla),
- D600 (P2 sistemático) recalculado en el ancla,
- las capas P0-P4 del operador,
- el camino de velas (1M -> 1H) desde el ancla hasta el primer toque de cualquiera de los dos niveles,
- los trades reales (order_filled = 1).
Solo lectura. Nunca toca la población prospectiva (ancla posterior a 2026-10-09 17:00).
"""
import os, sys, pickle, sqlite3
from datetime import timedelta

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
from config.auto_resolution import MAX_HORIZON, S4_WINDOW_H, RECOVERED_BACKDATED

CUTOFF = pp.POPULATION_START          # 2026-10-09 17:00 GT: todo lo posterior es la población prospectiva
BANK = os.path.join(DATA, "candle_bank")
SYMBOLS = {"XAUUSD": "flight_account_001_xauusd.db", "BTCUSD": "flight_account_002_btcusdtp.db"}

params = o2.MODELS_BY_NAME[pp.MODEL]
out = []
real_trades = []
for symbol, db_name in SYMBOLS.items():
    db_path = os.path.join(DATA, db_name)
    bank_dir = os.path.join(BANK, symbol)
    candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS
               if os.path.exists(bank_csv_path(bank_dir, tf))}
    retro, _independent, _excl, counts = ps.load_analyses(db_path, symbol, candles, CUTOFF)
    del _independent  # nunca se usa: población prospectiva
    assert all(item.anchor <= CUTOFF for item in retro)
    ladder = {tf: candles[tf] for tf in ps.LADDER if candles.get(tf)}
    truths = {item.trade_id: ps.geometric_truth_at(item, ladder) for item in retro}
    vec = ps.truth_vectors(retro, truths)
    layers = pp.read_layers(db_path)
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    mark = {r[0]: r[1] for r in con.execute("select id, mark_price from unified_department")}
    backdated = {r[0]: bool(r[1]) for r in con.execute("select id, is_backdated from unified_department")}
    for tid, ep, sl, rm, et in con.execute(
            "select trade_id, entry_price, stop_loss, r_multiple, entry_time from tactical_audit "
            "where order_filled = 1 and r_multiple is not null"):
        real_trades.append(dict(trade_id=tid, symbol=symbol, entry=ep, stop=sl, R=float(rm), entry_time=et,
                                direction=1 if ep > sl else -1))
    con.close()
    h1 = candles.get("1H", [])
    print(symbol, counts, "retro", len(retro), flush=True)
    for k, item in enumerate(retro):
        if not vec["s4s_mask"][k]:
            continue
        s4s = int(vec["s4s"][k])
        s1 = int(vec["s1"][k]) if vec["s1_mask"][k] else None
        # O2-v1.0 con el código congelado y velas cerradas en el ancla (igual que p0_model_feedback.model_p0)
        market = ps.Market(symbol, ps.candles_until(candles, item.anchor))
        pred = o2.Opcion2(market, params).predict_at(item.anchor)
        st, raw, d600, _ = model_p2(p2_backtest.MODEL_D600, symbol, item.anchor, BANK)
        # camino hasta el primer toque de cualquier nivel (ahí ya está resuelto cualquier trade entre los niveles)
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
            bias_stored=item.bias, s4s=s4s, s1=s1, op_p0=item.operator_dir,
            o2_dir=int(pred["direction"]), o2_strength=pred["strength"],
            d600=None if st != "ok" or d600 is None else float(d600), d600_status=st,
            layers=layers.get(item.trade_id, {}), mark_price=mark.get(item.trade_id),
            is_backdated_db=backdated.get(item.trade_id, False), recovered=item.trade_id in RECOVERED_BACKDATED,
            T=np.array(T), H=np.array(H), L=np.array(L), complete=end is not None,
        ))
        print(".", end="", flush=True)
    print(flush=True)

out.sort(key=lambda o: o["anchor"])
pickle.dump(dict(cases=out, real=real_trades), open("dataset.pkl", "wb"))
print("casos", len(out), {s: sum(o["sym"] == s for o in out) for s in SYMBOLS},
      "trades reales (todas las filas)", len(real_trades))
