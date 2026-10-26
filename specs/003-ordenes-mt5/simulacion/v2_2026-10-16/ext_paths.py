"""Caminos extendidos: para cada análisis y cada dirección, hasta que el trade de Regla 1 quede resuelto
(toca el nivel contrario o el objetivo de 3R desde la entrada de la regla 1). Solo lectura."""
import os, sys, pickle
WT = "/home/jorgecg/projects/trading/blast_master/.claude/worktrees/sad-grothendieck-8cac1f"
DATA = "/home/jorgecg/projects/trading/blast_master/.data"
sys.path.insert(0, WT); os.environ.setdefault("ACCOUNTS_DATA_DIR", DATA)
import numpy as np
from tools import p0_sistematico as ps
from tools.candle_bank import bank_csv_path
from core.candle_resolution import forward_path, horizon_end
from config.auto_resolution import MAX_HORIZON
here = os.path.dirname(os.path.abspath(__file__))
D = pickle.load(open(os.path.join(here, "dataset_all.pkl"), "rb"))
RR, KMAX = 2.2, 3.0
by_sym = {}
for c in D["cases"]: by_sym.setdefault(c["sym"], []).append(c)
for sym, cs in by_sym.items():
    bank = os.path.join(DATA, "candle_bank", sym)
    candles = {tf: ps.read_candles(bank_csv_path(bank, tf)) for tf in ps.LADDER if os.path.exists(bank_csv_path(bank, tf))}
    h1 = candles.get("1H", [])
    for c in cs:
        S, up, lo = c["S"], c["upper"], c["lower"]
        # long: tp=up, sl=lo ; short: tp=lo, sl=up
        eL = (up + RR*lo)/(1+RR); e1L = min(S, (S + eL)/2); TL = e1L + KMAX*(e1L - lo)
        eS = (lo + RR*up)/(1+RR); e1S = max(S, (S + eS)/2); TS = e1S - KMAX*(up - e1S)
        doneL = doneS = False
        end = horizon_end(c["anchor"], h1, MAX_HORIZON)
        T, H, L = [], [], []
        for bar in forward_path(c["anchor"], candles):
            if end is not None and bar.time >= end: break
            T.append((bar.time - c["anchor"]).total_seconds()/3600); H.append(bar.high); L.append(bar.low)
            doneL = doneL or bar.low <= lo or bar.high >= max(TL, up)
            doneS = doneS or bar.high >= up or bar.low <= min(TS, lo)
            if doneL and doneS: break
        c["T2"], c["H2"], c["L2"] = np.array(T), np.array(H), np.array(L)
    print(sym, len(cs), flush=True)
pickle.dump(D, open(os.path.join(here, "dataset_ext.pkl"), "wb"))
