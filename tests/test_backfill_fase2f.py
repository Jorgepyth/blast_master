"""Fase 2f -- backfill puntual de las 2 filas del wizard 100x mal en cuenta 001.

Verifica contra una DB real (temp, esquema `init_db`) que el script:
  * corrige EXACTAMENTE notional_size / capital_at_risk / pnl_and_cost de las 2 ids,
  * no toca ninguna otra fila (fila de control intacta),
  * aborta si una id objetivo tiene size_source != NULL (fila migrada Track B).
"""
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from tools.database import init_db, UnifiedDepartment, TacticalAudit

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "backfill_fase2f_notional_capital_pnl.py"

ID_LONG = "894cd7c9-612a-429b-8564-871e6a278ff6"
ID_SHORT = "bd5723b7-40b7-40b5-a760-d83f8f1d58ba"
ID_CONTROL = "cccccccc-0000-0000-0000-000000000000"


def _seed(db_path, *, long_size_source=None):
    eng = init_db(f"sqlite:///{db_path}")
    with Session(eng) as s:
        for uid in (ID_LONG, ID_SHORT, ID_CONTROL):
            s.add(UnifiedDepartment(
                id=uid, asset="XAUUSDT.P", market_bias="Bullish", calc_edge=0.3,
                p4_hierarchy="Psych Level", p1_timeframe="5M", p1_type="1st_iteration",
                nodes_l1=1, nodes_l2=1, tactical_classification="Continuation_Pressure",
                long_prob=0.7, short_prob=0.2, no_trade_prob=0.1))
        # 894cd7c9 -- Long, cerró en el stop; valores PRE-fix (sin contract_size)
        s.add(TacticalAudit(
            id=ID_LONG, trade_id=ID_LONG, order_filled=True, size=0.01,
            size_source=long_size_source,
            entry_price=4433.919, stop_loss=4401.112, take_profit=4500.0,
            closing_price=4401.112, trade_decision="Long",
            notional_size=44.33919, capital_at_risk=0.32807, risk_usd=32.807,
            pnl_and_cost=-1.18807))
        # bd5723b7 -- Short, sin closing_price; valores PRE-fix
        s.add(TacticalAudit(
            id=ID_SHORT, trade_id=ID_SHORT, order_filled=True, size=0.01,
            size_source=None,
            entry_price=4363.142, stop_loss=4377.79, take_profit=4332.499,
            closing_price=None, trade_decision="Short",
            notional_size=43.63142, capital_at_risk=0.14648, risk_usd=14.648,
            pnl_and_cost=None))
        # control -- no debe cambiar
        s.add(TacticalAudit(
            id=ID_CONTROL, trade_id=ID_CONTROL, order_filled=True, size=1.0,
            entry_price=4000.0, stop_loss=3950.0, take_profit=4100.0,
            closing_price=4050.0, trade_decision="Long",
            notional_size=4000.0, capital_at_risk=50.0, risk_usd=50.0,
            pnl_and_cost=50.0))
        s.commit()
    eng.dispose()


def _run(data_dir, *extra):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--data-dir", str(data_dir), *extra],
        capture_output=True, text=True)


def _rows(db_path):
    eng = init_db(f"sqlite:///{db_path}")
    with Session(eng) as s:
        out = {t.id: t for t in s.query(TacticalAudit).all()}
        _f = lambda x: None if x is None else float(x)
        vals = {i: (_f(r.notional_size), _f(r.capital_at_risk),
                    _f(r.pnl_and_cost), _f(r.risk_usd))
                for i, r in out.items()}
    eng.dispose()
    return vals


def test_dry_run_writes_nothing(tmp_path):
    db = tmp_path / "flight_account_001_xauusd.db"
    _seed(db)
    before = _rows(db)
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    assert "DRY-RUN" in r.stdout and "nada escrito" in r.stdout
    assert _rows(db) == before


def test_confirm_fixes_exactly_the_two_rows(tmp_path):
    db = tmp_path / "flight_account_001_xauusd.db"
    _seed(db)
    r = _run(tmp_path, "--confirm")
    assert r.returncode == 0, r.stderr
    v = _rows(db)
    # 894cd7c9 -> valores correctos exactos
    assert v[ID_LONG] == pytest.approx((4433.919, 32.807, -32.807, 32.807))
    # bd5723b7 -> notional/capital corregidos; pnl_and_cost sigue NULL
    assert v[ID_SHORT][0] == pytest.approx(4363.142)
    assert v[ID_SHORT][1] == pytest.approx(14.648)
    assert v[ID_SHORT][2] is None
    assert v[ID_SHORT][3] == pytest.approx(14.648)
    # control intacto
    assert v[ID_CONTROL] == pytest.approx((4000.0, 50.0, 50.0, 50.0))
    # backup creado
    assert list((tmp_path / "archives").glob("*.pre_fase2f_*"))
    assert "filas cambiadas: 2 (esperado 2) -> OK" in r.stdout


def test_aborts_on_migrated_row(tmp_path):
    db = tmp_path / "flight_account_001_xauusd.db"
    _seed(db, long_size_source="migrated_mt5_report_v1")
    before = _rows(db)
    r = _run(tmp_path, "--confirm")
    assert r.returncode != 0
    combined = r.stdout + r.stderr
    assert "size_source" in combined and "ABORT" in combined
    assert _rows(db) == before  # nada escrito
    assert not list((tmp_path / "archives").glob("*.pre_fase2f_*"))  # ni backup
