"""
tools/p0_level_drift.py — la deriva de los niveles cuando pasan a ser órdenes (spec 003, T72; RF-58; adenda del
2026-11-04 de `docs/p0-reglas-opcion2.md`).

Desde la Etapa 1 el precio de validación y el de invalidación de cada análisis son también el objetivo y el stop de una
orden: el operador puede cambiar, sin querer, cómo los fija. La verdad de la medición del P0 no cambia (el primer nivel
tocado), pero la población puede cambiar. Este reporte la separa en tres períodos por el ancla del análisis:

- **antes de la Etapa 1**: antes del primer plan de orden (`order_plan.created_at`) de las cuentas reales;
- **Etapa 1**: desde ese plan hasta la primera orden enviada a la demo (el primer evento `sent`);
- **Etapa 2 en adelante**: desde esa orden.

Por activo y período: cuántos análisis hay (todos los que pasan los filtros de la evaluación, y cuántos son de la
población de la medición, ancla posterior a 2026-10-09 17:00 GT) y la distancia mediana del precio de partida al precio
de validación y al de invalidación, en % del precio, y su cociente. **No muestra ningún resultado.** Con `--resultados`
agrega, por período, los aciertos de O2-v1.0 en S4 estricto sobre sus opiniones: solo para las miradas que la medición
ya tiene fijadas (los cortes, H1 a H3 y las trimestrales), nunca para mirar entre ellas.

Reusa sin cambiarlos el filtro de la evaluación (`tools.p0_sistematico.load_analyses`) y el cargador del script
congelado de la medición (`tools.p0_prospectivo.load_cases`, `hit`): ese script no se toca (plan T16). Todo en solo
lectura: las DBs con `mode=ro` y el banco como archivos. Imprime el reporte y no escribe nada.

`python -m tools.p0_level_drift [--data-dir DIR] [--resultados]`
"""
import argparse
import os
import sqlite3
import statistics
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import config.auto_resolution as cfg

BEFORE, STAGE_1, STAGE_2 = "antes de la Etapa 1", "Etapa 1", "Etapa 2 en adelante"
PERIODS = (BEFORE, STAGE_1, STAGE_2)
GT_OFFSET = timedelta(hours=6)       # Guatemala = UTC−6, sin horario de verano
EARLIEST = datetime(2000, 1, 1)      # todo el historial de la evaluación, no solo la población


def _tables(con: sqlite3.Connection) -> set:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def stage_starts(db_paths: Iterable[str]) -> Tuple[Optional[datetime], Optional[datetime]]:
    """El inicio de la Etapa 1 (el primer plan) y de la Etapa 2 (la primera orden enviada), en hora de Guatemala sin
    zona; `None` si todavía no empezó. Una DB sin las tablas de la spec 003 (antes de la migración de T73) no aporta."""
    first_plan: Optional[datetime] = None
    first_sent: Optional[datetime] = None
    for path in db_paths:
        if not os.path.exists(path):
            continue
        con = sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True)
        try:
            tables = _tables(con)
            if "order_plan" in tables:
                value = con.execute("SELECT min(created_at) FROM order_plan").fetchone()[0]
                if value:
                    moment = datetime.fromisoformat(str(value))
                    first_plan = moment if first_plan is None else min(first_plan, moment)
            if "order_event" in tables:
                value = con.execute("SELECT min(at_utc) FROM order_event WHERE kind = 'sent'").fetchone()[0]
                if value:
                    moment = datetime.fromisoformat(str(value)) - GT_OFFSET      # at_utc: UTC sin zona
                    first_sent = moment if first_sent is None else min(first_sent, moment)
        finally:
            con.close()
    return first_plan, first_sent


def period_of(anchor: datetime, stage_1: Optional[datetime], stage_2: Optional[datetime]) -> str:
    if stage_2 is not None and anchor >= stage_2:
        return STAGE_2
    if stage_1 is not None and anchor >= stage_1:
        return STAGE_1
    return BEFORE


def distances(start_price: float, evp: float, si: float) -> Tuple[float, float]:
    """Del precio de partida al precio de validación y al de invalidación, en % del precio."""
    return abs(evp - start_price) / start_price * 100, abs(si - start_price) / start_price * 100


def _median(values: Sequence[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def drift_rows(items: Sequence[object], *, stage_1: Optional[datetime], stage_2: Optional[datetime],
               population_start: datetime) -> List[Dict[str, object]]:
    """Por activo y período: cantidades y medianas. `items`: los análisis de la evaluación (`AnalysisInput`)."""
    groups: Dict[Tuple[str, str], List[object]] = {}
    for item in items:
        groups.setdefault((item.symbol, period_of(item.anchor, stage_1, stage_2)), []).append(item)
    rows = []
    for symbol in sorted({s for s, _ in groups}):
        for period in PERIODS:
            mine = groups.get((symbol, period), [])
            pairs = [distances(i.start_price, i.evp, i.si) for i in mine]
            rows.append({"symbol": symbol, "period": period, "analyses": len(mine),
                         "in_population": sum(i.anchor > population_start for i in mine),
                         "validation_pct": _median([v for v, _ in pairs]),
                         "invalidation_pct": _median([s for _, s in pairs]),
                         "ratio": _median([v / s for v, s in pairs if s > 0])})
    return rows


def results_by_period(cases: Sequence[object], *, stage_1: Optional[datetime],
                      stage_2: Optional[datetime]) -> Dict[str, Tuple[int, int]]:
    """Por período: (aciertos, opiniones resueltas) de O2-v1.0 en S4 estricto, con `hit` del script congelado."""
    from tools.p0_prospectivo import hit
    out = {p: (0, 0) for p in PERIODS}
    for case in cases:
        if case.o2_dir not in (1, -1) or case.s4s is None:
            continue
        period = period_of(case.anchor, stage_1, stage_2)
        hits, n = out[period]
        out[period] = (hits + int(hit(case.o2_dir, case.s4s)), n + 1)
    return out


def _pct(value: Optional[float]) -> str:
    return "—" if value is None else f"{value:.2f}%"


def format_report(rows: Sequence[Mapping[str, object]], *, stage_1: Optional[datetime], stage_2: Optional[datetime],
                  results: Optional[Mapping[str, Tuple[int, int]]] = None) -> str:
    lines = ["Deriva de los niveles (RF-58, adenda del 2026-11-04 de docs/p0-reglas-opcion2.md)",
             f"Etapa 1 desde: {stage_1:%Y-%m-%d %H:%M} GT" if stage_1 else "Etapa 1: no empezó (no hay planes de orden)",
             f"Etapa 2 desde: {stage_2:%Y-%m-%d %H:%M} GT" if stage_2 else "Etapa 2: no empezó (no se envió ninguna orden)",
             "", f"{'activo':<8} {'período':<20} {'análisis':>9} {'población':>10} {'validación':>11} "
                 f"{'invalidación':>13} {'cociente':>9}"]
    for r in rows:
        ratio = "—" if r["ratio"] is None else f"{r['ratio']:.2f}"
        lines.append(f"{r['symbol']:<8} {r['period']:<20} {r['analyses']:>9} {r['in_population']:>10} "
                     f"{_pct(r['validation_pct']):>11} {_pct(r['invalidation_pct']):>13} {ratio:>9}")
    lines += ["", "Distancias: mediana del precio de partida a cada nivel, en % del precio; cociente = validación / "
              "invalidación. Sin resultados."]
    if results is not None:
        lines += ["", "O2-v1.0 en S4 estricto, por período (solo para las miradas fijadas):"]
        for period in PERIODS:
            hits, n = results[period]
            lines.append(f"  {period}: {hits} aciertos de {n} opiniones resueltas")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.p0_level_drift")
    parser.add_argument("--data-dir", default=cfg.ACCOUNTS_DATA_DIR, help="the journal accounts, read only")
    parser.add_argument("--resultados", action="store_true",
                        help="also O2-v1.0 per period: only at the looks the measurement already fixed")
    args = parser.parse_args(argv)
    from tools import p0_prospectivo as frozen
    from tools import p0_sistematico as ps
    from tools.candle_bank import bank_csv_path
    data_dir = os.path.abspath(args.data_dir)
    stage_1, stage_2 = stage_starts(os.path.join(data_dir, name) for _, name in frozen.ACCOUNTS.values())
    items = []
    for symbol, (_, db_name) in frozen.ACCOUNTS.items():
        db_path, bank_dir = os.path.join(data_dir, db_name), os.path.join(data_dir, "candle_bank", symbol)
        if not os.path.exists(db_path) or not os.path.isdir(bank_dir):
            continue
        candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS
                   if os.path.exists(bank_csv_path(bank_dir, tf))}
        _, every, _, _ = ps.load_analyses(db_path, symbol, candles, EARLIEST)
        items += every
    rows = drift_rows(items, stage_1=stage_1, stage_2=stage_2, population_start=frozen.POPULATION_START)
    results = None
    if args.resultados:
        cases, _ = frozen.load_cases(data_dir)
        results = results_by_period(cases, stage_1=stage_1, stage_2=stage_2)
    print(format_report(rows, stage_1=stage_1, stage_2=stage_2, results=results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
