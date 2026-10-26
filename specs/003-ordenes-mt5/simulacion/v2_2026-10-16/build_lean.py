"""Dataset liviano (sin P0 sistemático): todos los análisis medibles de los 4 activos, capas del operador,
camino de velas hasta el primer toque de EVP o SI. Solo lectura."""
import os, sys, pickle, collections
from datetime import datetime
WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
DATA = "/home/jorgecg/projects/trading/blast_master/.data"
sys.path.insert(0, WT); os.environ.setdefault("ACCOUNTS_DATA_DIR", DATA)
import numpy as np
from tools import p0_sistematico as ps
from tools import p0_prospectivo as pp
from tools.candle_bank import bank_csv_path
from core.candle_resolution import forward_path, horizon_end
from config.auto_resolution import MAX_HORIZON
SYMBOLS = {"XAUUSD": "flight_account_001_xauusd.db", "BTCUSD": "flight_account_002_btcusdtp.db",
           "US500": "flight_account_000_us500.db", "USTEC": "flight_account_003_us100.db"}
out = []
for symbol, db in SYMBOLS.items():
    db_path = os.path.join(DATA, db); bank = os.path.join(DATA, "candle_bank", symbol)
    candles = {tf: ps.read_candles(bank_csv_path(bank, tf)) for tf in ps.LADDER if os.path.exists(bank_csv_path(bank, tf))}
    items, _, _, _ = ps.load_analyses(db_path, symbol, candles, datetime(2100, 1, 1))
    truths = {i.trade_id: ps.geometric_truth_at(i, candles) for i in items}
    vec = ps.truth_vectors(items, truths)
    layers = pp.read_layers(db_path); h1 = candles.get("1H", [])
    for k, it in enumerate(items):
        if not vec["s4s_mask"][k]: continue
        end = horizon_end(it.anchor, h1, MAX_HORIZON); T, H, L = [], [], []
        for bar in forward_path(it.anchor, candles):
            if end is not None and bar.time >= end: break
            T.append((bar.time - it.anchor).total_seconds()/3600); H.append(bar.high); L.append(bar.low)
            if bar.high >= it.upper or bar.low <= it.lower: break
        out.append(dict(id=it.trade_id, sym=symbol, anchor=it.anchor, S=it.start_price, upper=it.upper, lower=it.lower,
                        thesis=1 if it.evp > it.start_price else -1, layers=layers.get(it.trade_id, {}),
                        T=np.array(T), H=np.array(H), L=np.array(L)))
out.sort(key=lambda o: o["anchor"])
pickle.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "lean.pkl"), "wb"))
print(len(out), collections.Counter(o["sym"] for o in out))
