"""
tools/backtest_dias_sin_analisis.py — Backtest del P0 sistemático (O2-v1.0) y el P2 sistemático (D600) en los días en
que el operador no hizo ningún análisis del símbolo.

Para cada día y cada hora de ancla (GT) arma un "análisis sintético": calcula el P0 y el P2 del modelo con las velas ya
cerradas en el ancla (los mismos cálculos que `tools/p0_model_feedback.py:model_p0` y
`tools/p2_model_feedback.py:model_p2`) y lo mide contra el precio.
- **La verdad:** sin objetivo ni invalidación del operador, los niveles son sintéticos y simétricos: el precio de
  partida (`start_price`) ± `atr_mult`·ATR14 de la TF `atr_tf`, con la última vela cerrada en el ancla. El primer toque
  lo da `resolve_first_touch`, con el mismo camino de velas que el resolvedor de los análisis reales.
- **El criterio:** S4 estricto (N51). Una dirección gana si el precio toca primero su nivel dentro de `window_h` horas;
  pierde si toca primero el otro o si no toca ninguno a tiempo. Un toque ambiguo (una vela toca los dos) no cuenta.
- **El azar justo:** el acierto esperado de un modelo que no sabe nada con la misma mezcla de Long y Short, con las
  frecuencias de "sube primero" y "baja primero" de la misma muestra (como la adenda `8e52447`).
- Los días con análisis del operador se calculan igual y se informan aparte, como control; nunca se mezclan.

Solo lee: las DBs en `mode=ro` con columnas explícitas y el banco de velas. Escribe el CSV y el resumen en
`.data/reports/` (datos del journal: no se commitean).

    PYTHONPATH=. python tools/backtest_dias_sin_analisis.py
    PYTHONPATH=. python tools/backtest_dias_sin_analisis.py --symbols XAUUSD --hours 6 --limit 20
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import sqlite3
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Sequence, Set

import numpy as np
import pandas as pd

import config.auto_resolution as cfg
from core.candle_resolution import (OUTCOME_CONFIRMED, OUTCOME_INVALIDATED, OUTCOME_OPEN, LADDER,
                                    resolve_first_touch, start_price)
from tools import p0_opcion2 as o2
from tools import p0_sistematico as ps
from tools import p2_backtest
from tools.auto_resolution import bank_clock_reason, parse_datetime
from tools.candle_bank import bank_csv_path
from tools.p2_model_feedback import model_p2

P0_MODEL = "O2-v1.0"
P2_MODEL = "D600"            # donde D tiene 800 velas semanales (XAU, BTC) da lo mismo que D; en los índices D no corre
SYMBOLS = ("XAUUSD", "BTCUSD", "USTEC", "US500")

TRUTH_UP, TRUTH_DOWN, TRUTH_NONE = "up", "down", "none"
MARKET_CLOSED = "market_closed"      # la última vela cerrada en el ancla es vieja: no hay mercado que analizar
STALE_LIMIT = timedelta(minutes=60)


# ---------------------------------------------------------------------------
# Días con análisis del operador
# ---------------------------------------------------------------------------

def analysis_days(data_dir: str) -> Dict[str, Set[date]]:
    """{símbolo MT5: días (GT) con al menos un análisis}, de todas las cuentas. Cuenta también los retroactivos: ese
    día el operador sí miró el mercado."""
    out: Dict[str, Set[date]] = {}
    for db in sorted(glob.glob(os.path.join(data_dir, "flight_account_*.db"))):
        conn = sqlite3.connect(f"file:{os.path.abspath(db)}?mode=ro", uri=True)
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(unified_department)")}
            start = "COALESCE(analysis_start_time, created_at)" if "analysis_start_time" in cols else "created_at"
            for asset, moment in conn.execute(f"SELECT asset, {start} FROM unified_department"):
                symbol = cfg.MT5_SYMBOL_MAP.get(asset)
                if symbol and moment:
                    out.setdefault(symbol, set()).add(parse_datetime(moment).date())
        finally:
            conn.close()
    return out


# ---------------------------------------------------------------------------
# Un ancla
# ---------------------------------------------------------------------------

@dataclass
class Row:
    symbol: str
    anchor: datetime
    has_analysis: bool
    status: str
    start: Optional[float] = None
    atr: Optional[float] = None
    p0_dir: Optional[int] = None
    p0_strength: Optional[str] = None
    p2_raw: Optional[float] = None
    p2_rescaled: Optional[int] = None
    p2_status: Optional[str] = None
    truth: Optional[str] = None
    hours_to_touch: Optional[float] = None


def last_closed_atr(candles: Sequence["ps.Candle"], tf: str, anchor: datetime) -> Optional[float]:
    closed = ps.candles_until({tf: candles}, anchor)[tf]
    if len(closed) < 15:
        return None
    value = ps.atr14(ps.bars_of(closed, tf))[-1]
    return None if np.isnan(value) else float(value)


def truth_at(anchor: datetime, candles: Dict[str, List["ps.Candle"]], start: float, half: float,
             window_h: float) -> tuple:
    """(verdad, horas hasta el toque) con niveles start ± half. `None` si no se puede juzgar todavía o es ambiguo."""
    ladder = {tf: candles[tf] for tf in LADDER if tf in candles}
    # Horizonte en velas de 1H: holgado para cruzar un fin de semana; el corte real es `window_h` horas de reloj.
    touch = resolve_first_touch(anchor, ladder, "long", start + half, start - half, max_horizon=int(window_h) + 72)
    if touch.outcome in (OUTCOME_CONFIRMED, OUTCOME_INVALIDATED):
        hours = (touch.touch_time - anchor).total_seconds() / 3600
        if hours > window_h:
            return TRUTH_NONE, hours
        return (TRUTH_UP if touch.outcome == OUTCOME_CONFIRMED else TRUTH_DOWN), hours
    if touch.outcome == OUTCOME_OPEN:
        return TRUTH_NONE, None
    if touch.path_end is not None and touch.path_end - anchor >= timedelta(hours=window_h):
        return TRUTH_NONE, None   # sin toque y las velas ya cubren la ventana entera
    return None, touch.outcome    # ambiguo o velas pendientes


def evaluate_anchor(symbol: str, anchor: datetime, has_analysis: bool, candles: Dict[str, List["ps.Candle"]],
                    bank_root: str, args) -> Row:
    sp = start_price(anchor, {tf: candles[tf] for tf in LADDER if tf in candles})
    if sp is None or anchor - sp.close_time > STALE_LIMIT:
        return Row(symbol, anchor, has_analysis, MARKET_CLOSED)
    atr = last_closed_atr(candles[args.atr_tf], args.atr_tf, anchor)
    if atr is None:
        return Row(symbol, anchor, has_analysis, "no_atr")
    row = Row(symbol, anchor, has_analysis, "ok", start=sp.price, atr=atr)

    truth, extra = truth_at(anchor, candles, sp.price, args.atr_mult * atr, args.window_h)
    if truth is None:
        row.status = f"truth_{extra}"
        return row
    row.truth = truth
    row.hours_to_touch = extra if isinstance(extra, float) else None

    # P0 (igual que model_p0, con las velas ya leídas una vez)
    market = ps.Market(symbol, ps.candles_until(candles, anchor))
    out = o2.Opcion2(market, o2.MODELS_BY_NAME[P0_MODEL]).predict_at(anchor)
    row.p0_dir, row.p0_strength = int(out["direction"]), out["strength"]

    # P2 (model_p2 tal cual)
    status, raw, rescaled, _ = model_p2(p2_backtest.MODELS_BY_NAME[P2_MODEL], symbol, anchor, bank_root)
    row.p2_status, row.p2_raw, row.p2_rescaled = status, raw, rescaled
    return row


# ---------------------------------------------------------------------------
# Métricas
# ---------------------------------------------------------------------------

def binom_sf(k: int, n: int, p: float) -> float:
    """P(X >= k), X ~ Binomial(n, p)."""
    return float(sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def score(df: pd.DataFrame, direction: pd.Series, label: str) -> dict:
    """S4 estricto de una columna de direcciones (+1, −1, 0 = no opina) contra `truth`."""
    opined = direction.fillna(0) != 0
    d, truth = direction[opined], df.loc[opined, "truth"]
    n = int(opined.sum())
    if n == 0:
        return {"modelo": label, "n_anclas": len(df), "opina": 0}
    wins = int(((d > 0) & (truth == TRUTH_UP)).sum() + ((d < 0) & (truth == TRUTH_DOWN)).sum())
    p_up = (df["truth"] == TRUTH_UP).mean()
    p_down = (df["truth"] == TRUTH_DOWN).mean()
    fair = float(((d > 0) * p_up + (d < 0) * p_down).mean())
    touched = truth != TRUTH_NONE
    wins_touched = wins
    n_touched = int(touched.sum())
    return {
        "modelo": label, "n_anclas": len(df), "opina": n, "long": int((d > 0).sum()), "short": int((d < 0).sum()),
        "aciertos": wins, "acierto_%": round(100 * wins / n, 1),
        "azar_justo_%": round(100 * fair, 1), "p_vs_azar": round(binom_sf(wins, n, fair), 4),
        "dir_con_toque_%": round(100 * wins_touched / n_touched, 1) if n_touched else None,
        "sin_toque_48h": int((~touched).sum()),
    }


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    ok = df[df["truth"].notna()].copy()
    p2_dir = np.sign(ok["p2_rescaled"].astype(float))
    p2_dir[ok["p2_status"] != "ok"] = 0
    ok["p2_dir"] = p2_dir
    both = ok["p0_dir"].where(ok["p0_dir"] == ok["p2_dir"], 0)
    rows = []
    for (symbol, has), part in [(("TODOS", h), ok[ok.has_analysis == h]) for h in (False, True)] + \
            [((s, h), ok[(ok.symbol == s) & (ok.has_analysis == h)]) for s in ok.symbol.unique() for h in (False, True)]:
        if part.empty:
            continue
        b = both.loc[part.index]
        for label, col in (("P0 O2-v1.0", part["p0_dir"]), ("P2 D600", part["p2_dir"]), ("P0 y P2 de acuerdo", b)):
            r = score(part, col, label)
            r = {"simbolo": symbol, "dias": "con análisis" if has else "SIN análisis", **r}
            rows.append(r)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--symbols", nargs="+", default=list(SYMBOLS))
    ap.add_argument("--hours", nargs="+", type=int, default=[6, 18], help="horas de ancla, GT")
    ap.add_argument("--atr-tf", default="4H")
    ap.add_argument("--atr-mult", type=float, default=1.0)
    ap.add_argument("--window-h", type=float, default=cfg.S4_WINDOW_H)
    ap.add_argument("--start", help="primer día (YYYY-MM-DD); por defecto, el primero con 1M en el banco")
    ap.add_argument("--end", help="último día (YYYY-MM-DD)")
    ap.add_argument("--limit", type=int, help="máximo de anclas por símbolo (para probar)")
    ap.add_argument("--out-dir", default=os.path.join(cfg.ACCOUNTS_DATA_DIR, "reports"))
    args = ap.parse_args(argv)

    bank_root = cfg.CANDLE_BANK_DIR
    days_with = analysis_days(cfg.ACCOUNTS_DATA_DIR)
    rows: List[Row] = []
    for symbol in args.symbols:
        bank_dir = os.path.join(bank_root, symbol)
        clock = bank_clock_reason(bank_dir)
        if clock:
            print(f"{symbol}: se saltea, reloj {clock}", file=sys.stderr)
            continue
        t0 = time.time()
        candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS}
        first = (candles["1M"][0].time + timedelta(days=1)).date()
        last = (candles["1M"][-1].time - timedelta(hours=args.window_h)).date()
        first = max(first, date.fromisoformat(args.start)) if args.start else first
        last = min(last, date.fromisoformat(args.end)) if args.end else last
        anchors = [datetime.combine(first + timedelta(days=i), datetime.min.time()) + timedelta(hours=h)
                   for i in range((last - first).days + 1) for h in args.hours]
        if args.limit:
            anchors = anchors[: args.limit]
        print(f"{symbol}: {len(anchors)} anclas, {first} a {last}", file=sys.stderr)
        for k, anchor in enumerate(anchors, 1):
            rows.append(evaluate_anchor(symbol, anchor, anchor.date() in days_with.get(symbol, set()),
                                        candles, bank_root, args))
            if k % 25 == 0:
                print(f"  {symbol} {k}/{len(anchors)} ({time.time() - t0:.0f}s)", file=sys.stderr)

    df = pd.DataFrame([r.__dict__ for r in rows])
    os.makedirs(args.out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    detail_path = os.path.join(args.out_dir, f"backtest_dias_sin_analisis_{stamp}.csv")
    df.to_csv(detail_path, index=False)
    summary = summarize(df)
    summary_path = os.path.join(args.out_dir, f"backtest_dias_sin_analisis_{stamp}_resumen.csv")
    summary.to_csv(summary_path, index=False)

    print("\nEstado de las anclas:", dict(Counter(df["status"])))
    print(f"Niveles: inicio +/- {args.atr_mult} x ATR14({args.atr_tf}); ventana {args.window_h:g} h; S4 estricto\n")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(summary.to_string(index=False))
    print(f"\nDetalle: {detail_path}\nResumen: {summary_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
