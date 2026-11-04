"""
tools/spread_report.py — el reporte del spread de la cuenta demo (spec 003, T68; RF-56, D39; plan.md §3.10).

Lee los resúmenes que deja `windows_export/measure_spread.py` en `MT5Exports/_spread/<run_id>/` (por defecto, la última
corrida de `$MT5_INCOMING_DIR/../_spread/`) y escribe `specs/003-ordenes-mt5/exploracion/spread_<fecha>.md`: por
activo, los percentiles 95 y 99 de todo el período y por hora de Guatemala, y si la medición cumple RF-56 (al menos
10 días de mercado). El percentil 99 de cada activo es el tope fijo del spread que fija el pre-registro (D39, T71).
Son datos del mercado, no del diario: el reporte va al repo. Solo lee los resúmenes.

`python -m tools.spread_report [--run-dir DIR]`. Sale con 1 si no hay corrida y con 2 si algún activo no cumple RF-56.
"""
import argparse
import csv
import json
import os
import sys
from datetime import date
from typing import Dict, List, Mapping, Optional, Sequence

import config.auto_resolution as ar_cfg

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPREAD_DIR = os.path.join(os.path.dirname(ar_cfg.MT5_INCOMING_DIR), "_spread")
MIN_MARKET_DAYS = 10          # RF-56


def full_market_days(days_with_ticks: Sequence[str]) -> List[str]:
    """Los días completos de mercado (RF-56: que cubran todas las sesiones del día): de lunes a viernes, sin el
    primero ni el último del rango, que quedan cortados. Un domingo tiene ticks desde la apertura de la tarde, pero no
    es un día completo."""
    days = sorted(days_with_ticks)[1:-1]
    return [d for d in days if date.fromisoformat(d).weekday() < 5]


def latest_run(base: str = SPREAD_DIR) -> Optional[str]:
    runs = sorted(d for d in os.listdir(base) if os.path.isfile(os.path.join(base, d, "meta.json"))) \
        if os.path.isdir(base) else []
    return os.path.join(base, runs[-1]) if runs else None


def read_run(run_dir: str) -> Dict[str, object]:
    """`meta.json` y las filas de cada activo."""
    with open(os.path.join(run_dir, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    rows: Dict[str, List[Dict[str, str]]] = {}
    for symbol in meta["symbols"]:
        with open(os.path.join(run_dir, f"{symbol}.csv"), newline="", encoding="utf-8") as f:
            rows[symbol] = list(csv.DictReader(f))
    return {"meta": meta, "rows": rows}


def _num(text: str) -> str:
    value = float(text)
    return f"{value:g}"


def report(run: Mapping[str, object], *, today: date) -> str:
    meta, rows = run["meta"], run["rows"]
    lines = [f"# Spread de la cuenta demo ({today.isoformat()})", "",
             "Spec 003, T68 (RF-56, D39). Generado por `python -m tools.spread_report` con la corrida "
             f"`{meta['run_id']}` de `windows_export/measure_spread.py`: precio de compra − precio de venta en cada "
             f"tick de MetaTrader, de los últimos {meta['days']} días, en unidades de precio. Horas de Guatemala "
             f"(UTC−6); el reloj del servidor se convirtió con la regla `{meta['dst_rule']}`. Percentiles por rango "
             "más cercano.", "",
             "Días de mercado: de lunes a viernes con ticks, sin el primero ni el último del rango (quedan "
             f"cortados); RF-56 pide al menos {MIN_MARKET_DAYS}.", "",
             "| Activo | Días de mercado | Ticks | p50 | p95 | p99 | Máximo | RF-56 |", "|---|---|---|---|---|---|---|---|"]
    failing = []
    for symbol in meta["symbols"]:
        days = len(full_market_days(meta["symbols"][symbol]["days_with_ticks"]))
        total = next((r for r in rows[symbol] if r["hour_gt"] == "all"), None)
        ok = days >= MIN_MARKET_DAYS and total is not None
        if not ok:
            failing.append(symbol)
        if total is None:
            lines.append(f"| {symbol} | {days} | 0 | — | — | — | — | no cumple |")
            continue
        lines.append(f"| {symbol} | {days} | {total['ticks']} | {_num(total['p50'])} | {_num(total['p95'])} | "
                     f"{_num(total['p99'])} | {_num(total['max'])} | {'cumple' if ok else 'no cumple'} |")
    lines += ["", "**Tope fijo del spread para el pre-registro (D39, el percentil 99 de cada activo):** "
              + ", ".join(f"`{s}={_num(next(r for r in rows[s] if r['hour_gt'] == 'all')['p99'])}`"
                          for s in meta["symbols"] if any(r["hour_gt"] == "all" for r in rows[s]))
              + ". Se aplica junto con el 10% de la unidad de riesgo (RF-21).", ""]
    if failing:
        lines += [f"**No cumple RF-56** (menos de {MIN_MARKET_DAYS} días de mercado): {', '.join(failing)}.", ""]
    for symbol in meta["symbols"]:
        lines += [f"## {symbol}", "", "| Hora (GT) | Ticks | p50 | p95 | p99 | Máximo |", "|---|---|---|---|---|---|"]
        lines += [f"| {int(r['hour_gt']):02d}:00 | {r['ticks']} | {_num(r['p50'])} | {_num(r['p95'])} | "
                  f"{_num(r['p99'])} | {_num(r['max'])} |" for r in rows[symbol] if r["hour_gt"] != "all"]
        lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.spread_report")
    parser.add_argument("--run-dir", help=f"a run of measure_spread.py; default: the latest in {SPREAD_DIR}")
    args = parser.parse_args(argv)
    run_dir = args.run_dir or latest_run()
    if run_dir is None:
        print(f"no spread run in {SPREAD_DIR}: run windows_export/measure_spread.py first", file=sys.stderr)
        return 1
    run = read_run(run_dir)
    today = date.today()
    out = os.path.join(ROOT_DIR, "specs", "003-ordenes-mt5", "exploracion", f"spread_{today.isoformat()}.md")
    text = report(run, today=today)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(out)
    return 2 if "**No cumple RF-56**" in text else 0


if __name__ == "__main__":
    sys.exit(main())
