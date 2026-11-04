"""
windows_export/measure_spread.py — spec 003, T68 (RF-56, D39; plan.md §3.10): el spread de los ticks de MetaTrader, de
solo lectura, para correr con el Python NATIVO de Windows (MetaTrader5 es Windows-only), igual que
`export_p2_ohlc.py`.

Por qué con ticks: el spread que guardan las velas es el mínimo de cada minuto y no ve los picos (verificado el
2026-10-28). Acá el spread es precio de compra − precio de venta en cada tick con los dos precios.

Para cada activo pide los ticks de los últimos `--days` días (de a un día del servidor, `copy_ticks_range`) y los
resume en Windows mismo, por hora de Guatemala: cantidad de ticks, percentiles 50, 95 y 99 y máximo, en unidades de
precio. Los ticks crudos no se guardan (los de BTCUSD son casi un millón por día). El spread se mueve en pasos del
`point` del activo, así que se cuentan los ticks de cada spread en points: los percentiles salen exactos (rango más
cercano: el menor spread con al menos el p% de los ticks), sin guardar los valores.

Hora: MetaTrader da la hora del tick en la hora del servidor, escrita como si fuera UTC. Se convierte como en el
exportador de velas (`export_p2_ohlc.py`): el offset de ahora se detecta del último tick (o `--server-utc-offset`), de
él sale el de invierno, y cada tick usa el offset vigente en su fecha según `--dst-rule` (default `us`, la del broker,
confirmada en la spec 002). Los ticks de la hora del cambio de horario se descartan, como las velas.

Escribe en `--out-dir/<run_id>/` (run_id = fecha-hora UTC): `<SÍMBOLO>.csv` (una fila por hora de Guatemala con
ticks, y una fila `all`) y `meta.json` (rango, días con ticks y `point` de cada activo). Cada archivo, de forma
atómica. Imprime `RUN_DIR: <ruta>`. Lo lee `tools/spread_report.py`.

Solo funciones de LECTURA de MetaTrader5 (copy_ticks_range, symbol_info, symbol_info_tick). PROHIBIDO order_send,
order_check o cualquier función de escritura.

Uso, con MetaTrader abierto y el mercado abierto (para detectar el offset):
    python measure_spread.py --out-dir C:\\Users\\<usuario>\\MT5Exports\\_spread --days 14
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import MetaTrader5 as mt5  # noqa: E402  (Windows-only: falla en Linux a propósito)
from export_p2_ohlc import (  # noqa: E402
    DST_RULES, GT_OFFSET_HOURS, base_offset_from_current, detect_server_utc_offset, server_time_to_utc_dst)

UTC = timezone.utc
DEFAULT_SYMBOLS = ("XAUUSD", "BTCUSD", "US500", "USTEC")
PERCENTILES = (50, 95, 99)
COLUMNS = ("hour_gt", "ticks", "p50", "p95", "p99", "max")


def spread_points(bid: np.ndarray, ask: np.ndarray, point: float) -> Tuple[np.ndarray, np.ndarray]:
    """El spread de cada tick con los dos precios, en points enteros del activo, y qué ticks los tienen."""
    valid = (bid > 0) & (ask > 0) & (ask >= bid)
    return np.rint((ask[valid] - bid[valid]) / point).astype(np.int64), valid


def percentile_from_counts(counts: Mapping[int, int], p: float) -> int:
    """El percentil p de los valores contados, por rango más cercano: el menor valor con al menos p% de los casos."""
    total = sum(counts.values())
    if total == 0:
        raise ValueError("no values")
    rank = max(1, math.ceil(p / 100 * total))
    seen = 0
    for value in sorted(counts):
        seen += counts[value]
        if seen >= rank:
            return value
    return max(counts)


def gt_hours(time_msc: np.ndarray, base_offset_hours: float, dst_rule: str) -> Tuple[np.ndarray, np.ndarray,
                                                                                       np.ndarray]:
    """Hora y fecha de Guatemala de cada tick (hora del servidor en milisegundos), y qué ticks son ambiguos."""
    utc, ambiguous = server_time_to_utc_dst(pd.Series(time_msc // 1000), base_offset_hours, dst_rule)
    gt = utc.dt.tz_convert(None) - pd.Timedelta(hours=GT_OFFSET_HOURS)
    return gt.dt.hour.to_numpy(), gt.dt.date.to_numpy(), ambiguous.to_numpy()


class SpreadCounts:
    """Los ticks contados por hora de Guatemala y por spread en points, y los días con ticks."""

    def __init__(self) -> None:
        self.by_hour: Dict[int, Counter] = {}
        self.days: set = set()
        self.ambiguous = 0

    def add(self, hours: np.ndarray, dates: np.ndarray, points: np.ndarray, ambiguous: np.ndarray) -> None:
        keep = ~ambiguous
        self.ambiguous += int(ambiguous.sum())
        hours, dates, points = hours[keep], dates[keep], points[keep]
        self.days.update(dates.tolist())
        for hour in np.unique(hours):
            values, counts = np.unique(points[hours == hour], return_counts=True)
            bucket = self.by_hour.setdefault(int(hour), Counter())
            for v, c in zip(values.tolist(), counts.tolist()):
                bucket[v] += c

    def rows(self, point: float) -> List[Dict[str, object]]:
        """Una fila por hora con ticks y una `all`, en unidades de precio."""
        def row(label: object, counts: Mapping[int, int]) -> Dict[str, object]:
            out: Dict[str, object] = {"hour_gt": label, "ticks": sum(counts.values())}
            for p in PERCENTILES:
                out[f"p{p}"] = round(percentile_from_counts(counts, p) * point, 10)
            out["max"] = round(max(counts) * point, 10)
            return out
        everything: Counter = Counter()
        for counts in self.by_hour.values():
            everything.update(counts)
        rows = [row(hour, self.by_hour[hour]) for hour in sorted(self.by_hour)]
        return rows + ([row("all", everything)] if everything else [])


def atomic_write(path: Path, text: str) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def rows_csv(rows: Sequence[Mapping[str, object]]) -> str:
    return "\n".join([",".join(COLUMNS)] + [",".join(str(r[c]) for c in COLUMNS) for r in rows]) + "\n"


def day_windows(end_server: datetime, days: int) -> Iterable[Tuple[datetime, datetime]]:
    """Ventanas de un día hacia atrás desde `end_server`, en hora del servidor (como la pide MetaTrader)."""
    for k in range(days, 0, -1):
        yield end_server - timedelta(days=k), end_server - timedelta(days=k - 1)


def measure(symbol: str, *, days: int, base_offset_hours: float, dst_rule: str,
            end_server: datetime) -> Tuple[SpreadCounts, float]:
    info = mt5.symbol_info(symbol)
    if info is None:
        raise RuntimeError(f"symbol_info({symbol}) returned None ({mt5.last_error()}): is it in Market Watch?")
    counts = SpreadCounts()
    for start, end in day_windows(end_server, days):
        ticks = mt5.copy_ticks_range(symbol, start.replace(tzinfo=UTC), end.replace(tzinfo=UTC), mt5.COPY_TICKS_INFO)
        if ticks is None or len(ticks) == 0:
            continue
        points, valid = spread_points(ticks["bid"], ticks["ask"], info.point)
        hours, dates, ambiguous = gt_hours(ticks["time_msc"][valid], base_offset_hours, dst_rule)
        counts.add(hours, dates, points, ambiguous)
    return counts, float(info.point)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", required=True, type=Path, help="the base folder, MT5Exports\\_spread")
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--days", type=int, default=14, help="calendar days back from now (at least 10 market days)")
    parser.add_argument("--dst-rule", choices=DST_RULES, default="us")
    parser.add_argument("--server-utc-offset", type=float, default=None, help="the server offset now, in hours")
    args = parser.parse_args(argv)
    if not mt5.initialize():
        print(f"initialize failed: {mt5.last_error()}", file=sys.stderr)
        return 1
    try:
        symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
        current = args.server_utc_offset if args.server_utc_offset is not None else detect_server_utc_offset(
            symbols[0])
        now_utc = datetime.now(UTC).replace(tzinfo=None)
        end_server = now_utc + timedelta(hours=current)
        base = base_offset_from_current(current, end_server, args.dst_rule)
        run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        run_dir = args.out_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=False)
        meta = {"run_id": run_id, "days": args.days, "dst_rule": args.dst_rule, "server_utc_offset_now": current,
                "base_offset_hours": base, "end_server": end_server.isoformat(timespec="seconds"), "symbols": {}}
        for symbol in symbols:
            counts, point = measure(symbol, days=args.days, base_offset_hours=base, dst_rule=args.dst_rule,
                                    end_server=end_server)
            atomic_write(run_dir / f"{symbol}.csv", rows_csv(counts.rows(point)))
            meta["symbols"][symbol] = {"point": point, "days_with_ticks": sorted(d.isoformat() for d in counts.days),
                                       "ambiguous_ticks_dropped": counts.ambiguous}
            print(f"{symbol}: {len(counts.days)} days with ticks, "
                  f"{sum(sum(c.values()) for c in counts.by_hour.values())} ticks")
        atomic_write(run_dir / "meta.json", json.dumps(meta, indent=2) + "\n")
        print(f"RUN_DIR: {run_dir}")
        return 0
    finally:
        mt5.shutdown()


if __name__ == "__main__":
    sys.exit(main())
