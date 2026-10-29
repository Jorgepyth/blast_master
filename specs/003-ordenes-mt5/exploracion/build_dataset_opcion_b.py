"""
Dataset para opcion_b.py: el de simulacion/v2_2026-10-16/build_dataset_all.py armado como dice el README de la
simulación ("Cómo volver a correrlo sin riesgo"), más lo que hace falta para enviar en T1 = created_at.

Diferencias con build_dataset_all.py (todas a propósito):
- WT es este checkout y el .pkl se escribe en OUT_DIR (fuera del repo), no junto al script;
- se descartan los análisis con ancla posterior a POPULATION_START antes de calcular nada (README, paso 3);
- el camino de velas se corta en CAP = 2026-10-16 12:00 GT (README, paso 4);
- O2 (P0 sistemático) no se calcula: o2_dir = 0 y o2_strength = None (regla R3 de la tarea). Las filas de run_all.py
  que usan O2 quedan sin sentido y no se miran; la fila "Edge real" no depende de O2;
- se agregan: created_at, T1, S1 = start_price(T1, ladder), y Tend (cierre de cada vela del camino, en horas desde el
  ancla), y por vela su TF.
Solo lectura: las DBs en mode=ro, el banco de velas como CSV.
"""
import os, sys, pickle, sqlite3, collections
from datetime import datetime, timedelta

WT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
DATA = os.environ.get("DATA_DIR", "/home/jorgecg/projects/trading/blast_master/.data")   # T12: una copia de los datos
OUT_DIR = os.environ["OUT_DIR"]
sys.path.insert(0, WT)
os.environ.setdefault("ACCOUNTS_DATA_DIR", DATA)

import numpy as np
from tools import p0_sistematico as ps
from tools import p0_prospectivo as pp
from tools import p2_backtest
from tools.p2_model_feedback import model_p2
from tools.candle_bank import bank_csv_path
from core.candle_resolution import forward_path, horizon_end, start_price
from config.auto_resolution import MAX_HORIZON, RECOVERED_BACKDATED

CUTOFF = pp.POPULATION_START
CAP = datetime(2026, 10, 16, 12, 0)
FAR = datetime(2100, 1, 1)
BANK = os.path.join(DATA, "candle_bank")
SYMBOLS = {"XAUUSD": "flight_account_001_xauusd.db", "BTCUSD": "flight_account_002_btcusdtp.db",
           "US500": "flight_account_000_us500.db", "USTEC": "flight_account_003_us100.db"}

out, real_trades, skipped, excluded = [], [], [], {}
for symbol, db_name in SYMBOLS.items():
    db_path = os.path.join(DATA, db_name)
    bank_dir = os.path.join(BANK, symbol)
    candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS
               if os.path.exists(bank_csv_path(bank_dir, tf))}
    items, _ind, excl, counts = ps.load_analyses(db_path, symbol, candles, FAR)
    items = [i for i in items if i.anchor <= CUTOFF]          # nunca la población prospectiva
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
    print(symbol, "en alcance", len(items), flush=True)
    for k, item in enumerate(items):
        if not vec["s4s_mask"][k]:
            skipped.append((symbol, item.trade_id[:8], truths[item.trade_id].code, False))
            continue
        st, raw, d600, _ = model_p2(p2_backtest.MODEL_D600, symbol, item.anchor, BANK)
        end = horizon_end(item.anchor, h1, MAX_HORIZON)
        end = CAP if end is None or end > CAP else end
        T, Tend, TF, H, L = [], [], [], [], []
        for bar in forward_path(item.anchor, ladder):
            if end is not None and bar.time >= end:
                break
            T.append((bar.time - item.anchor).total_seconds() / 3600); H.append(bar.high); L.append(bar.low)
            Tend.append((bar.end - item.anchor).total_seconds() / 3600); TF.append(bar.timeframe)
            if bar.high >= item.upper or bar.low <= item.lower:
                break
        is_bd = backdated.get(item.trade_id, False)
        t1 = item.anchor if is_bd else item.created_at
        sp1 = start_price(t1, ladder)
        # para al_guardar.py: precio si la orden sale 5/15/30/60 min después de guardar
        s_delay = {m: start_price(t1 + timedelta(minutes=m), ladder) for m in (5, 15, 30, 60)}
        out.append(dict(
            id=item.trade_id, sym=symbol, anchor=item.anchor, S=item.start_price, upper=item.upper, lower=item.lower,
            evp=item.evp, si=item.si, thesis=1 if item.evp > item.start_price else -1,
            bias_stored=item.bias, s4s=int(vec["s4s"][k]), s1=int(vec["s1"][k]) if vec["s1_mask"][k] else None,
            op_p0=item.operator_dir, o2_dir=0, o2_strength=None,
            d600=None if st != "ok" or d600 is None else float(d600), d600_status=st,
            layers=layers.get(item.trade_id, {}), is_backdated_db=is_bd,
            recovered=item.trade_id in RECOVERED_BACKDATED, prospective=False,
            T=np.array(T), H=np.array(H), L=np.array(L),
            # agregados para T1
            created_at=item.created_at, T1=t1, S1=None if sp1 is None else sp1.price,
            S1_tf=None if sp1 is None else sp1.timeframe, Tend=np.array(Tend), TF=TF,
            path_end_cap=end, S_delay={m: (None if v is None else v.price) for m, v in s_delay.items()}))

out.sort(key=lambda o: o["anchor"])
pickle.dump(dict(cases=out, real=real_trades, skipped=skipped, excluded=excluded),
            open(os.path.join(OUT_DIR, "dataset_opcion_b.pkl"), "wb"))
print("sin resolver S4e:", collections.Counter((s[0], s[2]) for s in skipped))
print("casos", len(out), collections.Counter(o["sym"] for o in out), "trades reales", len(real_trades))
