"""Backfill puntual -- corrige `size` de las filas SIN_MATCH (size_source='not_in_export')
confirmadas manualmente por George como 0.01 lotes.

Verifica contra una DB real (temp, esquema `init_db`) que el script:
  * corrige EXACTAMENTE `size` (-> 0.01) y trazabilidad (`size_source` ->
    'manual_correction', `size_migrated_at` poblado) de las filas objetivo,
  * no toca ningun campo monetario (`risk_usd`/`notional_size`/`capital_at_risk`/
    `pnl_and_cost`/`r_multiple`) ni ninguna otra fila (fila de control intacta),
  * aborta si una id objetivo no tiene `size_source == 'not_in_export'`.
"""
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from tools.database import init_db, UnifiedDepartment, TacticalAudit
from tools.backfill_sin_match_size_manual import TARGET_IDS as REAL_TARGET_IDS

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "backfill_sin_match_size_manual.py"

ID_LONG = REAL_TARGET_IDS[0]
ID_SHORT = REAL_TARGET_IDS[1]
ID_CONTROL = "cccccccc-0000-0000-0000-000000000000"


def _seed(db_path, *, target_size_source="not_in_export"):
    eng = init_db(f"sqlite:///{db_path}")
    with Session(eng) as s:
        for uid in (ID_LONG, ID_SHORT, ID_CONTROL):
            s.add(UnifiedDepartment(
                id=uid, asset="XAUUSDT.P", market_bias="Bullish", calc_edge=0.3,
                p4_hierarchy="Psych Level", p1_timeframe="5M", p1_type="1st_iteration",
                nodes_l1=1, nodes_l2=1, tactical_classification="Continuation_Pressure",
                long_prob=0.7, short_prob=0.2, no_trade_prob=0.1))
        # Long, size=1 (bug), SIN_MATCH -- valores monetarios ya "correctos" (ver plan)
        s.add(TacticalAudit(
            id=ID_LONG, trade_id=ID_LONG, order_filled=True, size=1.0,
            size_source=target_size_source,
            entry_price=4547.57, stop_loss=4531.42, take_profit=4581.03,
            closing_price=4581.03, trade_decision="Long",
            notional_size=4547.57, capital_at_risk=16.15, risk_usd=16.15,
            pnl_and_cost=33.46, r_multiple=2.071826625387))
        # Short, size=1 (bug), SIN_MATCH
        s.add(TacticalAudit(
            id=ID_SHORT, trade_id=ID_SHORT, order_filled=True, size=1.0,
            size_source=target_size_source,
            entry_price=4525.67, stop_loss=4538.49, take_profit=4496.79,
            closing_price=4525.0, trade_decision="Short",
            notional_size=4525.67, capital_at_risk=12.82, risk_usd=12.82,
            pnl_and_cost=0.67, r_multiple=0.0522620904836193))
        # control -- no debe cambiar (ya migrado por Track B, no es SIN_MATCH)
        s.add(TacticalAudit(
            id=ID_CONTROL, trade_id=ID_CONTROL, order_filled=True, size=0.01,
            size_source="migrated_mt5_report_v1", size_match_confidence="CANDIDATO_UNICO",
            entry_price=4000.0, stop_loss=3950.0, take_profit=4100.0,
            closing_price=4050.0, trade_decision="Long",
            notional_size=4000.0, capital_at_risk=50.0, risk_usd=50.0,
            pnl_and_cost=50.0, r_multiple=2.0))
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
        vals = {i: (_f(r.size), r.size_source, r.size_migrated_at,
                    _f(r.risk_usd), _f(r.notional_size), _f(r.capital_at_risk),
                    _f(r.pnl_and_cost), _f(r.r_multiple))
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


def test_confirm_fixes_size_and_traceability_only(tmp_path):
    db = tmp_path / "flight_account_001_xauusd.db"
    _seed(db)
    before = _rows(db)
    r = _run(tmp_path, "--confirm")
    assert r.returncode == 0, r.stderr
    v = _rows(db)

    for tid in (ID_LONG, ID_SHORT):
        size, source, migrated_at, risk, notional, capital, pnl_cost, r_mult = v[tid]
        assert size == pytest.approx(0.01)
        assert source == "manual_correction"
        assert migrated_at is not None
        # campos monetarios y r_multiple: SIN CAMBIOS respecto a lo sembrado
        b_size, b_source, b_migrated, b_risk, b_notional, b_capital, b_pnl, b_rmult = before[tid]
        assert risk == pytest.approx(b_risk)
        assert notional == pytest.approx(b_notional)
        assert capital == pytest.approx(b_capital)
        assert pnl_cost == pytest.approx(b_pnl)
        assert r_mult == pytest.approx(b_rmult)

    # control intacto en todos sus campos
    assert v[ID_CONTROL] == before[ID_CONTROL]

    assert list((tmp_path / "archives").glob("*.pre_sin_match_size_*"))
    assert "filas cambiadas: 2 (esperado 2) -> OK" in r.stdout


def test_aborts_on_row_not_sin_match(tmp_path):
    db = tmp_path / "flight_account_001_xauusd.db"
    _seed(db, target_size_source="migrated_mt5_report_v1")
    before = _rows(db)
    r = _run(tmp_path, "--confirm")
    assert r.returncode != 0
    combined = r.stdout + r.stderr
    assert "size_source" in combined and "ABORT" in combined
    assert _rows(db) == before  # nada escrito
    assert not list((tmp_path / "archives").glob("*.pre_sin_match_size_*"))  # ni backup
