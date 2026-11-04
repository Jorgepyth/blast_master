"""
tests/test_measure_spread.py — el spread de los ticks (spec 003, T68; RF-56): `windows_export/measure_spread.py` con
un MetaTrader falso, y `tools/spread_report.py` sobre una corrida de prueba en `tmp_path`.

MetaTrader5 no está instalado en Linux a propósito (CLAUDE.md, "Acceso a APIs de broker"): como en
`tests/test_export_p2_ohlc.py`, se inyecta un stand-in en sys.modules antes de importar el script.
"""
import json
import sys
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

if "MetaTrader5" not in sys.modules:
    _fake_mt5 = MagicMock()
    for _n, _name in enumerate(("W1", "D1", "H12", "H4", "H2", "H1", "M30", "M15", "M5", "M1"), 1):
        setattr(_fake_mt5, f"TIMEFRAME_{_name}", _n)
    sys.modules["MetaTrader5"] = _fake_mt5

from windows_export import measure_spread as ms  # noqa: E402
from tools import spread_report  # noqa: E402

TICK = np.dtype([("time_msc", np.int64), ("bid", np.float64), ("ask", np.float64)])


def server_ms(text):
    """Una hora del servidor, en milisegundos como la da MetaTrader (hora del servidor escrita como UTC)."""
    return int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)


def ticks(*rows):
    return np.array([(server_ms(t), b, a) for t, b, a in rows], dtype=TICK)


def test_spread_points_drop_ticks_without_both_prices():
    t = ticks(("2026-10-28T01:02:00", 4061.66, 4061.75), ("2026-10-28T01:02:01", 0.0, 4061.80),
              ("2026-10-28T01:02:02", 4061.70, 4061.60))
    points, valid = ms.spread_points(t["bid"], t["ask"], 0.01)
    assert points.tolist() == [9] and valid.tolist() == [True, False, False]


def test_percentiles_by_nearest_rank():
    counts = {9: 90, 15: 9, 40: 1}
    assert [ms.percentile_from_counts(counts, p) for p in (50, 95, 99, 100)] == [9, 15, 15, 40]
    with pytest.raises(ValueError):
        ms.percentile_from_counts({}, 50)


def test_server_time_becomes_guatemala_time_with_the_us_rule():
    """UTC+3 hasta el 1 de noviembre y UTC+2 después: 01:02 del servidor el 28-10 son las 16:02 del 27-10 en Guatemala;
    18:00 del servidor el 3-11 son las 10:00."""
    t = ticks(("2026-10-28T01:02:00", 1, 1), ("2026-11-03T18:00:00", 1, 1))
    hours, dates, ambiguous = ms.gt_hours(t["time_msc"], 2, "us")
    assert hours.tolist() == [16, 10]
    assert [d.isoformat() for d in dates] == ["2026-10-27", "2026-11-03"]
    assert ambiguous.tolist() == [False, False]


class FakeMt5:
    """Lo que el script lee de MetaTrader: el `point` del activo y los ticks de cada ventana."""

    COPY_TICKS_INFO = 2

    def __init__(self, by_window):
        self.by_window = by_window
        self.asked = []

    def symbol_info(self, symbol):
        return SimpleNamespace(point=0.01)

    def copy_ticks_range(self, symbol, start, end, flags):
        self.asked.append((start, end))
        return self.by_window.get(start.replace(tzinfo=None))


def test_measure_counts_each_hour_and_each_day(monkeypatch):
    end = datetime(2026, 10, 29, 3, 0)
    fake = FakeMt5({datetime(2026, 10, 27, 3, 0): ticks(("2026-10-28T01:02:00", 4061.66, 4061.75),
                                                        ("2026-10-28T01:02:20", 4060.88, 4060.97),
                                                        ("2026-10-28T02:10:00", 4061.00, 4061.40)),
                    datetime(2026, 10, 28, 3, 0): ticks(("2026-10-28T10:00:00", 4050.00, 4050.10))})
    monkeypatch.setattr(ms, "mt5", fake)
    counts, point = ms.measure("XAUUSD", days=2, base_offset_hours=2, dst_rule="us", end_server=end)
    assert [(s.isoformat(), e.isoformat()) for s, e in fake.asked] == [
        ("2026-10-27T03:00:00+00:00", "2026-10-28T03:00:00+00:00"),
        ("2026-10-28T03:00:00+00:00", "2026-10-29T03:00:00+00:00")]
    assert sorted(d.isoformat() for d in counts.days) == ["2026-10-27", "2026-10-28"]
    assert counts.rows(point) == [
        {"hour_gt": 1, "ticks": 1, "p50": 0.1, "p95": 0.1, "p99": 0.1, "max": 0.1},
        {"hour_gt": 16, "ticks": 2, "p50": 0.09, "p95": 0.09, "p99": 0.09, "max": 0.09},
        {"hour_gt": 17, "ticks": 1, "p50": 0.4, "p95": 0.4, "p99": 0.4, "max": 0.4},
        {"hour_gt": "all", "ticks": 4, "p50": 0.09, "p95": 0.4, "p99": 0.4, "max": 0.4}]


def run_dir(tmp_path, days):
    run = tmp_path / "20261104T120000"
    run.mkdir(parents=True)
    (run / "meta.json").write_text(json.dumps({
        "run_id": run.name, "days": 14, "dst_rule": "us",
        "symbols": {"XAUUSD": {"point": 0.01, "days_with_ticks": [f"2026-10-{d:02d}" for d in range(1, days + 1)]}}}))
    # del 1 al 18 de octubre: 18 fechas, 11 días de mercado (sin el 1 ni el 18, ni los sábados y domingos)
    (run / "XAUUSD.csv").write_text("hour_gt,ticks,p50,p95,p99,max\n16,200,0.09,0.15,0.22,0.6\n"
                                    "all,200,0.09,0.15,0.22,0.6\n")
    return run


def test_the_report_gives_the_p99_cap_and_checks_ten_market_days(tmp_path):
    run = spread_report.read_run(str(run_dir(tmp_path, 18)))
    text = spread_report.report(run, today=date(2026, 11, 4))
    assert "| XAUUSD | 11 | 200 | 0.09 | 0.15 | 0.22 | 0.6 | cumple |" in text
    assert "`XAUUSD=0.22`" in text and "| 16:00 | 200 | 0.09 | 0.15 | 0.22 | 0.6 |" in text
    assert "No cumple" not in text
    short = spread_report.report(spread_report.read_run(str(run_dir(tmp_path / "b", 14))), today=date(2026, 11, 4))
    assert "**No cumple RF-56** (menos de 10 días de mercado): XAUUSD." in short


def test_full_market_days_drop_weekends_and_the_cut_edges():
    """Del miércoles 21-10 al miércoles 4-11: sin los dos miércoles cortados ni los fines de semana quedan 9 días."""
    days = [f"2026-10-{d}" for d in range(21, 32)] + ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"]
    assert spread_report.full_market_days(days) == [
        "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
        "2026-11-02", "2026-11-03"]


def test_the_latest_run_is_the_default(tmp_path):
    run_dir(tmp_path, 12)
    (tmp_path / "20261101T000000").mkdir()             # sin meta.json: una corrida cortada no cuenta
    assert spread_report.latest_run(str(tmp_path)).endswith("20261104T120000")
    assert spread_report.latest_run(str(tmp_path / "none")) is None
