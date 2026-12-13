"""
Track B Paso 3 -- tests de tools/apply_historical_size_migration.py.

Corren contra una DB SQLite temporal (nunca .data/ real). Cubren:
  - solo se tocan filas approved=TRUE del CSV;
  - un asset con contract_size NO VERIFICADO migra size pero deja risk_usd NULL;
  - un asset VERIFICADO recalcula risk_usd via pnl_calculator;
  - ADD COLUMN idempotente;
  - las columnas de trazabilidad no son del modelo ORM -> se leen por SQL crudo.
"""
import csv
import datetime
from decimal import Decimal

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from tools.database import Base, UnifiedDepartment, TacticalAudit
from tools.apply_historical_size_migration import (
    add_traceability_columns,
    migrate,
    stamp_sin_match,
)

_NOW = "2026-09-03 12:00:00"


def _mk_db(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path/'t.db'}")
    Base.metadata.create_all(eng)
    return eng


def _add_trade(eng, tid, asset, entry, sl, tp, size=Decimal("1"), risk=Decimal("99")):
    _t = datetime.datetime(2026, 8, 1)
    with Session(eng) as s:
        s.add(UnifiedDepartment(
            id=tid, state="PENDING_AUDITS", asset=asset, created_at=_t, updated_at=_t,
            market_bias="Choppy / Neutral", calc_edge=Decimal("0.5"),
            p4_hierarchy="x", p1_timeframe="15m", p1_type="x", nodes_l1=1, nodes_l2=1,
            tactical_classification="x",
            long_prob=Decimal("0.5"), short_prob=Decimal("0.3"), no_trade_prob=Decimal("0.2")))
        s.add(TacticalAudit(id=tid, trade_id=tid, order_filled=True,
                            entry_price=entry, stop_loss=sl, take_profit=tp,
                            size=size, risk_usd=risk, created_at=_t))
        s.commit()


def _raw(eng, tid):
    """size_source/size_match_confidence/size_migrated_at + size/risk_usd por SQL crudo."""
    with eng.connect() as c:
        return c.execute(text(
            "SELECT size, risk_usd, size_source, size_match_confidence, size_migrated_at "
            "FROM tactical_audit WHERE id=:t"), {"t": tid}).one()._mapping


def _cols(eng):
    return {c["name"] for c in inspect(eng).get_columns("tactical_audit")}


def test_verified_recomputes_risk_unverified_nulls_it(tmp_path):
    eng = _mk_db(tmp_path)
    _add_trade(eng, "t-xau", "XAUUSDT.P", Decimal("2742.92"), Decimal("2734.92"), Decimal("2759.12"))
    _add_trade(eng, "t-btc", "BTCUSDT.P", Decimal("79000"), Decimal("78000"), Decimal("81000"))
    _add_trade(eng, "t-eth", "ETHUSDT.P", Decimal("3000"), Decimal("2900"), Decimal("3200"))
    approved = [
        {"trade_id": "t-eth", "candidato_volume": "0.05", "tier": "CANDIDATO_UNICO"},
        {"trade_id": "t-xau", "candidato_volume": "0.01", "tier": "CANDIDATO_UNICO"},
        {"trade_id": "t-btc", "candidato_volume": "0.05", "tier": "CANDIDATO_UNICO"},
    ]
    add_traceability_columns(eng, apply=True)
    migrate(eng, apply=True, approved_rows=approved, now=_NOW)

    xau = _raw(eng, "t-xau")
    assert Decimal(str(xau["size"])) == Decimal("0.01")
    assert Decimal(str(xau["risk_usd"])) == Decimal("8.00")     # 0.01 * 8.00 * 100
    assert xau["size_source"] == "migrated_mt5_report_v1"
    assert xau["size_match_confidence"] == "CANDIDATO_UNICO"
    assert xau["size_migrated_at"] == _NOW

    btc = _raw(eng, "t-btc")
    assert Decimal(str(btc["size"])) == Decimal("0.05")
    assert Decimal(str(btc["risk_usd"])) == Decimal("50.00")    # 0.05 * 1000 * 1 (verificado 2026-10-20)
    assert btc["size_source"] == "migrated_mt5_report_v1"

    eth = _raw(eng, "t-eth")
    assert eth["risk_usd"] is None                               # sin contract_size verificado -> NULL


def test_never_touches_a_row_not_in_approved(tmp_path):
    eng = _mk_db(tmp_path)
    _add_trade(eng, "t-keep", "XAUUSDT.P", Decimal("2742.92"), Decimal("2734.92"),
               Decimal("2759.12"), size=Decimal("1"), risk=Decimal("77"))
    add_traceability_columns(eng, apply=True)
    migrate(eng, apply=True, approved_rows=[], now=_NOW)
    keep = _raw(eng, "t-keep")
    assert Decimal(str(keep["size"])) == Decimal("1")
    assert Decimal(str(keep["risk_usd"])) == Decimal("77")
    assert keep["size_source"] is None


def test_dry_run_writes_nothing(tmp_path):
    eng = _mk_db(tmp_path)
    _add_trade(eng, "t-x", "XAUUSDT.P", Decimal("2742.92"), Decimal("2734.92"), Decimal("2759.12"))
    add_traceability_columns(eng, apply=False)  # dry-run: no ALTER
    acts = migrate(eng, apply=False,
                   approved_rows=[{"trade_id": "t-x", "candidato_volume": "0.01",
                                   "tier": "CANDIDATO_UNICO"}],
                   now=_NOW)
    assert acts and acts[0]["new_size"] == Decimal("0.01")
    # dry-run: la fila NO cambia (size intacto, trazabilidad sigue NULL).
    # (las 3 columnas de trazabilidad ya existen vía el modelo ORM desde
    # tools/database.py -- create_all las crea; el guard de add_traceability_columns
    # solo las agrega si faltan, p.ej. en una DB vieja).
    row = _raw(eng, "t-x")
    assert Decimal(str(row["size"])) == Decimal("1")
    assert row["size_source"] is None


def test_add_columns_idempotent(tmp_path):
    eng = _mk_db(tmp_path)
    add_traceability_columns(eng, apply=True)
    add_traceability_columns(eng, apply=True)  # 2a vez: no revienta
    assert {"size_source", "size_match_confidence", "size_migrated_at"} <= _cols(eng)


def test_migrate_idempotent_second_run_same_values(tmp_path):
    eng = _mk_db(tmp_path)
    _add_trade(eng, "t-x", "XAUUSDT.P", Decimal("2742.92"), Decimal("2734.92"), Decimal("2759.12"))
    approved = [{"trade_id": "t-x", "candidato_volume": "0.01", "tier": "CANDIDATO_UNICO"}]
    add_traceability_columns(eng, apply=True)
    migrate(eng, apply=True, approved_rows=approved, now=_NOW)
    migrate(eng, apply=True, approved_rows=approved, now="2026-09-04 09:00:00")
    row = _raw(eng, "t-x")
    assert Decimal(str(row["size"])) == Decimal("0.01")
    assert Decimal(str(row["risk_usd"])) == Decimal("8.00")


def test_stamp_sin_match_leaves_size(tmp_path, monkeypatch):
    import tools.apply_historical_size_migration as mod
    eng = _mk_db(tmp_path)
    _add_trade(eng, "sm-1", "XAUUSDT.P", Decimal("4000"), Decimal("4010"), Decimal("3980"),
               size=Decimal("1"))
    monkeypatch.setattr(mod, "SIN_MATCH_TRADE_IDS", ["sm-1", "not-here"])
    add_traceability_columns(eng, apply=True)
    stamped = stamp_sin_match(eng, apply=True, now=_NOW)
    assert [s["trade_id"] for s in stamped] == ["sm-1"]
    row = _raw(eng, "sm-1")
    assert Decimal(str(row["size"])) == Decimal("1")     # intacto
    assert row["size_source"] == "not_in_export"
    assert row["size_migrated_at"] == _NOW
