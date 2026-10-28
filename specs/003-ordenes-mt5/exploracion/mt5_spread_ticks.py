"""Read-only: compare the spread from ticks (ask - bid) with the spread stored in 1-minute bars, over the same ~24 h.
No order functions are used. Prints one JSON object."""
import json
import sys
from datetime import datetime, timedelta, timezone

import MetaTrader5 as mt5
import numpy as np

SYMBOLS = ["XAUUSD", "BTCUSD", "US500", "USTEC"]

if not mt5.initialize():
    print(json.dumps({"error": f"initialize failed: {mt5.last_error()}"}))
    sys.exit(1)
try:
    out = {}
    for s in SYMBOLS:
        si = mt5.symbol_info(s)
        last = mt5.symbol_info_tick(s)
        end = datetime.fromtimestamp(last.time, timezone.utc)
        start = end - timedelta(hours=24)
        ticks = mt5.copy_ticks_range(s, start, end, mt5.COPY_TICKS_INFO)
        rates = mt5.copy_rates_range(s, mt5.TIMEFRAME_M1, start, end)
        d = {}
        if ticks is not None and len(ticks):
            sp = ticks["ask"] - ticks["bid"]
            sp = sp[(ticks["ask"] > 0) & (ticks["bid"] > 0)]
            d.update(ticks=int(len(sp)), tick_p50=float(np.percentile(sp, 50)), tick_p95=float(np.percentile(sp, 95)),
                     tick_p99=float(np.percentile(sp, 99)), tick_max=float(sp.max()), tick_min=float(sp.min()))
        if rates is not None and len(rates):
            bs = rates["spread"].astype(float) * si.point
            d.update(bars=int(len(rates)), bar_p50=float(np.percentile(bs, 50)), bar_p95=float(np.percentile(bs, 95)),
                     bar_max=float(bs.max()), bar_min=float(bs.min()))
        out[s] = d
    print(json.dumps(out))
finally:
    mt5.shutdown()
