"""
tools/backtest_reglas_1_2.py — Las Reglas 1+2 (spec 003, §4) operando la dirección del P0 sistemático (O2-v1.0), del
P2 sistemático (D600) y de los dos de acuerdo, sobre las anclas de `tools/backtest_dias_sin_analisis.py`.

Toma el CSV de detalle de ese backtest (las direcciones ya calculadas por ancla) y simula la orden con las velas del
banco, con las reglas de la simulación del 2026-10-03 (`.data/reports/2026-10-03_entrada_estructural_expectancy.html`):
- **Niveles sintéticos** (no hay EVP ni SI del operador), en unidades de ATR14 de 4H desde el precio de partida S:
  - `atr`: simétricos, EVP = S ± `atr_mult`·ATR y SI = S ∓ `atr_mult`·ATR (los del backtest de dirección);
  - `operador`: la geometría típica del operador en ese símbolo, la mediana de |EVP − S| y |SI − S| en ATR de sus
    análisis reales con los dos niveles (solo distancias: no mira ningún resultado).
- **Regla 1:** E = (EVP + 2.2·SI)/3.2; límite en (S + E)/2; SL = SI.
- **Regla 2:** mitad A con TP1 = entrada + 1R; mitad B con TP2 = EVP, y al cerrarse A, el SL de B pasa a la entrada. Si
  TP1 queda más allá de la EVP, las dos mitades van a la EVP.
- **Velas de 1M** por el camino de `forward_path`. El límite se llena si la vela toca la entrada; si esa misma vela toca
  el stop, pierde. Si el precio toca la EVP antes de llenar, o en la misma vela, no hay trade (missed). Una vela que toca
  stop y objetivo pierde (conservador). Sin vencimiento, sin spread ni comisión, como la simulación original.
- Un trade sin resolver a las `horizon_h` horas cuenta lo ya cerrado (la mitad A, si cerró) y queda marcado `open`.

**Azar (moneda):** en las mismas anclas, el promedio de operar Long y operar Short; es lo que da elegir la dirección
tirando una moneda con las mismas reglas.

    PYTHONPATH=. python tools/backtest_reglas_1_2.py                 # el detalle más reciente de .data/reports/
    PYTHONPATH=. python tools/backtest_reglas_1_2.py --detail RUTA.csv --geometry atr
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

import config.auto_resolution as cfg
from core.candle_resolution import LADDER, forward_path, start_price
from tools import p0_sistematico as ps
from tools.auto_resolution import parse_datetime
from tools.backtest_dias_sin_analisis import last_closed_atr
from tools.candle_bank import bank_csv_path

RR_STRUCTURAL = 2.2       # STRUCTURAL_TARGET_RR del .env, el de la simulación

FILLED, MISSED, NOT_FILLED = "filled", "missed", "not_filled"


# ---------------------------------------------------------------------------
# Simulación de una orden (long normalizado)
# ---------------------------------------------------------------------------

@dataclass
class Trade:
    status: str                 # filled, missed (tocó la EVP antes de llenar) o not_filled (no llegó a la entrada)
    r: float = 0.0
    exit: Optional[str] = None  # sl, tp2, tp1_be, tp1_tp2, open


def simulate(bars, direction: int, s: float, evp: float, si: float, horizon_end: datetime) -> Trade:
    """Reglas 1+2 sobre el camino `bars` (PathBar). `direction` +1/−1; con −1 se espejan los precios."""
    k = direction
    S, T, L = k * s, k * evp, k * si               # en el espacio normalizado el long gana hacia arriba
    E = (T + RR_STRUCTURAL * L) / (1 + RR_STRUCTURAL)
    entry = (S + E) / 2
    risk = entry - L
    tp1 = entry + risk
    split = tp1 < T                                 # si TP1 cae más allá de la EVP, las dos mitades van a la EVP
    r_tp2 = (T - entry) / risk
    state, banked = "pending", 0.0
    for bar in bars:
        if bar.time >= horizon_end:
            break
        hi, lo = (bar.high, bar.low) if k > 0 else (-bar.low, -bar.high)
        if state == "pending":
            if hi >= T:
                return Trade(MISSED)
            if lo <= entry:
                if lo <= L:
                    return Trade(FILLED, -1.0, "sl")
                state = "open"
            continue
        if state == "open":
            if lo <= L:
                return Trade(FILLED, -1.0, "sl")
            if hi >= T:   # la EVP antes que TP1 o en la misma vela: toda la posición sale en la EVP (como `mgmt`)
                return Trade(FILLED, r_tp2, "tp2")
            if split and hi >= tp1:
                state, banked = "be", 0.5
            continue
        # state == "be": la mitad B con el stop en la entrada
        if lo <= entry:
            return Trade(FILLED, banked, "tp1_be")
        if hi >= T:
            return Trade(FILLED, banked + 0.5 * r_tp2, "tp1_tp2")
    if state == "pending":
        return Trade(NOT_FILLED)
    return Trade(FILLED, banked, "open")


# ---------------------------------------------------------------------------
# Geometría del operador
# ---------------------------------------------------------------------------

def operator_geometry(candles_by_symbol: Dict[str, Dict[str, list]], atr_tf: str) -> Dict[str, tuple]:
    """{símbolo: (mediana |EVP−S|/ATR, mediana |SI−S|/ATR, n)} de los análisis reales con los dos niveles y la tesis
    bien formada (EVP y SI a lados opuestos de S)."""
    dist: Dict[str, List[tuple]] = {}
    for db in sorted(glob.glob(os.path.join(cfg.ACCOUNTS_DATA_DIR, "flight_account_*.db"))):
        conn = sqlite3.connect(f"file:{os.path.abspath(db)}?mode=ro", uri=True)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(unified_department)")}
            start = "COALESCE(analysis_start_time, created_at)" if "analysis_start_time" in cols else "created_at"
            rows = conn.execute(f"SELECT asset, {start}, edge_validation_price, structural_invalidation "
                                "FROM unified_department WHERE edge_validation_price IS NOT NULL "
                                "AND structural_invalidation IS NOT NULL").fetchall()
        finally:
            conn.close()
        for asset, moment, evp, si in rows:
            symbol = cfg.MT5_SYMBOL_MAP.get(asset)
            candles = candles_by_symbol.get(symbol)
            if candles is None or not moment:
                continue
            anchor = parse_datetime(moment)
            sp = start_price(anchor, {tf: candles[tf] for tf in LADDER})
            atr = last_closed_atr(candles[atr_tf], atr_tf, anchor)
            evp, si = float(evp), float(si)
            if sp is None or atr is None or (evp - sp.price) * (sp.price - si) <= 0:
                continue
            dist.setdefault(symbol, []).append((abs(evp - sp.price) / atr, abs(si - sp.price) / atr))
    return {s: (float(np.median([d[0] for d in v])), float(np.median([d[1] for d in v])), len(v))
            for s, v in dist.items()}


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------

def stats(r: pd.Series, filled: pd.Series, coin: pd.Series, label: str) -> dict:
    trades = r[filled]
    wins, losses = trades[trades > 0].sum(), -trades[trades < 0].sum()
    curve = trades.cumsum()
    return {
        "modelo": label, "anclas_con_señal": len(r), "trades": int(filled.sum()),
        "llenado_%": round(100 * filled.mean(), 1) if len(r) else None,
        "win_%": round(100 * (trades > 0).mean(), 1) if len(trades) else None,
        "R_total": round(trades.sum(), 1), "R_por_trade": round(trades.mean(), 3) if len(trades) else None,
        "R_por_ancla": round(r.mean(), 3) if len(r) else None,
        "R_por_ancla_moneda": round(coin.mean(), 3) if len(coin) else None,
        "PF": round(wins / losses, 2) if losses else None,
        "DD": round(float((curve.cummax().clip(lower=0) - curve).max()), 1) if len(trades) else None,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def latest_detail() -> str:
    # Solo el detalle del backtest (`..._AAAAMMDD_HHMM.csv`), no los derivados (`_resumen`, `_reglas12_*`).
    paths = [p for p in glob.glob(os.path.join(cfg.ACCOUNTS_DATA_DIR, "reports", "backtest_dias_sin_analisis_*.csv"))
             if re.fullmatch(r"backtest_dias_sin_analisis_\d{8}_\d{4}\.csv", os.path.basename(p))]
    if not paths:
        sys.exit("No hay detalle de tools/backtest_dias_sin_analisis.py en .data/reports/: correlo primero.")
    return max(paths)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--detail", default=None, help="CSV de detalle (por defecto, el más reciente)")
    ap.add_argument("--geometry", nargs="+", choices=("atr", "operador"), default=["atr", "operador"])
    ap.add_argument("--atr-tf", default="4H")
    ap.add_argument("--atr-mult", type=float, default=1.0)
    ap.add_argument("--horizon-h", type=float, default=168.0, help="horas hasta dar un trade por abierto")
    args = ap.parse_args(argv)

    detail_path = args.detail or latest_detail()
    df = pd.read_csv(detail_path, parse_dates=["anchor"])
    df = df[(df["status"] == "ok") & df["start"].notna()].copy()
    p2 = np.sign(df["p2_rescaled"].fillna(0)).where(df["p2_status"] == "ok", 0)
    df["P0"] = df["p0_dir"].fillna(0).astype(int)
    df["P2"] = p2.astype(int)
    df["P0yP2"] = df["P0"].where(df["P0"] == df["P2"], 0)

    candles = {}
    for symbol in df["symbol"].unique():
        bank_dir = os.path.join(cfg.CANDLE_BANK_DIR, symbol)
        candles[symbol] = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in set(LADDER) | {args.atr_tf}}

    geometries = {}
    if "atr" in args.geometry:
        geometries["atr"] = {s: (args.atr_mult, args.atr_mult, None) for s in candles}
    if "operador" in args.geometry:
        geometries["operador"] = operator_geometry(candles, args.atr_tf)
        print("Geometría del operador (mediana en ATR14 4H: objetivo, invalidación, n):")
        for s, g in geometries["operador"].items():
            print(f"  {s}: EVP {g[0]:.2f}, SI {g[1]:.2f} (n={g[2]})")

    out_rows, per_anchor = [], []
    for gname, geo in geometries.items():
        results = []
        for row in df.itertuples():
            if row.symbol not in geo:
                continue
            up, down, _ = geo[row.symbol]
            ladder = {tf: candles[row.symbol][tf] for tf in LADDER}
            end = row.anchor + timedelta(hours=args.horizon_h)
            sims = {}
            for d in (1, -1):
                evp = row.start + d * up * row.atr
                si = row.start - d * down * row.atr
                sims[d] = simulate(forward_path(row.anchor.to_pydatetime(), ladder), d, row.start, evp, si, end)
            results.append({"symbol": row.symbol, "anchor": row.anchor, "has_analysis": row.has_analysis,
                            "P0": row.P0, "P2": row.P2, "P0yP2": row.P0yP2,
                            "r_long": sims[1].r, "fill_long": sims[1].status == FILLED, "exit_long": sims[1].exit,
                            "r_short": sims[-1].r, "fill_short": sims[-1].status == FILLED,
                            "exit_short": sims[-1].exit})
        res = pd.DataFrame(results)
        res["geometria"] = gname
        per_anchor.append(res)
        for sym in ["TODOS"] + sorted(res["symbol"].unique()):
            for has in (False, True):
                part = res[(res.has_analysis == has) & ((res.symbol == sym) | (sym == "TODOS"))]
                for model in ("P0", "P2", "P0yP2"):
                    sig = part[part[model] != 0]
                    r = np.where(sig[model] > 0, sig["r_long"], sig["r_short"])
                    filled = np.where(sig[model] > 0, sig["fill_long"], sig["fill_short"])
                    coin = (sig["r_long"] + sig["r_short"]) / 2
                    label = {"P0": "P0 O2-v1.0", "P2": "P2 D600", "P0yP2": "P0 y P2 de acuerdo"}[model]
                    out_rows.append({"geometria": gname, "simbolo": sym,
                                     "dias": "con análisis" if has else "SIN análisis",
                                     **stats(pd.Series(r, dtype=float), pd.Series(filled, dtype=bool), coin, label)})

    summary = pd.DataFrame(out_rows)
    base = detail_path[:-4]
    summary.to_csv(base + "_reglas12_resumen.csv", index=False)
    pd.concat(per_anchor).to_csv(base + "_reglas12_detalle.csv", index=False)
    with pd.option_context("display.width", 220, "display.max_columns", 20, "display.max_rows", 200):
        print(summary.to_string(index=False))
    print(f"\nResumen: {base}_reglas12_resumen.csv\nDetalle: {base}_reglas12_detalle.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
