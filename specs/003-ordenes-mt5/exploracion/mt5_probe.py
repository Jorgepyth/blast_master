"""Read-only probe of the MetaTrader 5 demo account: account data, symbol specs, live spread and 1-minute spread history.
No order functions are used. Prints one JSON object."""
import json
import sys

import MetaTrader5 as mt5
import numpy as np

SYMBOLS = ["XAUUSD", "BTCUSD", "US500", "USTEC"]
SYMBOL_FIELDS = ("point", "digits", "spread", "spread_float", "trade_stops_level", "trade_freeze_level",
                 "trade_contract_size", "trade_tick_value", "trade_tick_size", "volume_min", "volume_step",
                 "volume_max", "filling_mode", "trade_exemode", "currency_profit", "currency_margin", "visible")
ACCOUNT_FIELDS = ("login", "server", "company", "currency", "leverage", "trade_mode", "margin_mode")

if not mt5.initialize():
    print(json.dumps({"error": f"initialize failed: {mt5.last_error()}"}))
    sys.exit(1)
try:
    ai = mt5.account_info()
    out = {"account": {k: getattr(ai, k) for k in ACCOUNT_FIELDS} if ai else None, "symbols": {}}
    for s in SYMBOLS:
        si = mt5.symbol_info(s)
        if si is None:
            out["symbols"][s] = {"error": str(mt5.last_error())}
            continue
        d = {k: getattr(si, k) for k in SYMBOL_FIELDS}
        tick = mt5.symbol_info_tick(s)
        if tick is not None:
            d.update(bid=tick.bid, ask=tick.ask, tick_time=int(tick.time))
        rates = mt5.copy_rates_from_pos(s, mt5.TIMEFRAME_M1, 0, 50000)
        if rates is not None and len(rates):
            sp = rates["spread"].astype(float) * si.point
            d.update(m1_bars=int(len(rates)), m1_from=int(rates["time"][0]), m1_to=int(rates["time"][-1]),
                     m1_spread_p50=float(np.percentile(sp, 50)), m1_spread_p95=float(np.percentile(sp, 95)),
                     m1_spread_p99=float(np.percentile(sp, 99)), m1_spread_max=float(sp.max()),
                     m1_spread_zero_share=float((sp == 0).mean()))
        out["symbols"][s] = d
    print(json.dumps(out, default=str))
finally:
    mt5.shutdown()
