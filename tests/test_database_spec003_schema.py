"""
tests/test_database_spec003_schema.py — tablas nuevas de la spec 003 en cada DB de cuenta (T4 a T6; RF-1, RF-37,
RF-46, RF-49, RF-50, NFR-1, INV-7, INV-8; plan.md §2.1, §2.2, T1 a T3, T14).

`order_plan` solo acepta inserciones (dos triggers abortan UPDATE y DELETE) y no tiene clave foránea hacia
`unified_department`: purgar un análisis no toca sus planes (RF-49). Una DB `:memory:` creada con `create_all` no
ejercita la creación sobre una DB que ya existe, así que hay también un caso con un archivo en `tmp_path`. Sobre una DB
que ya existe, el esquema lo agrega solo la migración de T73 (`migrate_execution_schema=True`, revisión A2).
"""
import sqlite3
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, exc, inspect, text
from sqlalchemy.orm import sessionmaker

from tools.database import Base, OrderEvent, OrderPlan, ShadowSignal, TacticalAudit, UnifiedDepartment, init_db

ORDER_PLAN_COLUMNS = {
    "id", "plan_number", "trade_id", "account_key", "kind", "mode", "created_at", "anchor_at", "saved_at", "symbol",
    "direction", "entry_ref", "stop", "tp_a", "tp_b", "unit", "volume_total", "volume_half", "balance_used",
    "risk_pct", "commission_per_lot", "spread_at_calc", "reason", "caps_snapshot", "shadow_limit_entry",
    "detail", "validation_price", "invalidation_price",
}
SPEC003_TABLES = ("order_plan", "order_event", "shadow_signal")
SAVED = datetime(2026, 11, 2, 6, 45, 21)


def _unified(trade_id):
    return UnifiedDepartment(
        id=trade_id, state="PENDING_AUDITS", asset="US500", market_bias="Bearish", calc_edge=-0.5,
        p4_hierarchy="x", p1_timeframe="15M", p1_type="x", nodes_l1=1, nodes_l2=1, tactical_classification="x",
        long_prob=0.2, short_prob=0.7, no_trade_prob=0.1, created_at=SAVED, edge_validation_price=7640.0,
        structural_invalidation=7726.0, mark_price=7686.3)


def _plan(trade_id="a1", plan_number=1000001, **fields):
    values = dict(
        plan_number=plan_number, trade_id=trade_id, account_key="001", kind="on_save", mode="suggest",
        created_at=SAVED, anchor_at=datetime(2026, 11, 2, 6, 34, 25), saved_at=SAVED, symbol="US500",
        direction="sell", entry_ref=Decimal("7686.0"), stop=Decimal("7726.0"), tp_a=Decimal("7646.0"),
        tp_b=Decimal("7640.0"), unit=Decimal("40.0"), volume_total=Decimal("0.2"), volume_half=Decimal("0.1"),
        balance_used=Decimal("10000"), risk_pct=Decimal("1.0"), commission_per_lot=Decimal("0"),
        spread_at_calc=Decimal("0.5"), reason="suggest_mode",
        caps_snapshot='{"day_pct": -1.2, "week_pct": -2.0, "exposed": 1}', shadow_limit_entry=Decimal("7701.6"))
    values.update(fields)
    return OrderPlan(**values)


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        yield s
    engine.dispose()


def test_order_plan_columns(session):
    columns = {c["name"] for c in inspect(session.bind).get_columns("order_plan")}
    assert columns == ORDER_PLAN_COLUMNS


def test_order_plan_insert_and_read_back(session):
    session.add(_plan())
    session.commit()
    row = session.execute(text("SELECT plan_number, trade_id, direction, reason FROM order_plan")).one()
    assert tuple(row) == (1000001, "a1", "sell", "suggest_mode")


def test_order_plan_without_order_keeps_empty_prices(session):
    session.add(_plan(direction=None, entry_ref=None, stop=None, tp_a=None, tp_b=None, unit=None,
                      volume_total=None, volume_half=None, reason="choppy"))
    session.commit()
    assert session.execute(text("SELECT reason, entry_ref FROM order_plan")).one() == ("choppy", None)


def test_order_plan_number_is_unique(session):
    session.add(_plan(plan_number=1000001))
    session.commit()
    session.add(_plan(plan_number=1000001, kind="on_confirm"))
    with pytest.raises(exc.IntegrityError):
        session.commit()


def test_order_plan_rejects_update(session):
    session.add(_plan())
    session.commit()
    with pytest.raises(exc.IntegrityError, match="append-only"):
        session.execute(text("UPDATE order_plan SET reason = 'x'"))


def test_order_plan_rejects_delete(session):
    session.add(_plan())
    session.commit()
    with pytest.raises(exc.IntegrityError, match="append-only"):
        session.execute(text("DELETE FROM order_plan"))


def test_deleting_the_analysis_keeps_its_plans(session):
    """Sin clave foránea: la purga en cascada (`cli/main.py:5898-5906`) no alcanza a los planes (RF-49)."""
    assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    session.add(_unified("a1"))
    session.add(_plan(trade_id="a1"))
    session.commit()
    session.execute(text("DELETE FROM unified_department WHERE id = 'a1'"))
    session.commit()
    assert session.execute(text("SELECT trade_id FROM order_plan")).scalar() == "a1"
    assert inspect(session.bind).get_foreign_keys("order_plan") == []


def test_init_db_adds_order_plan_to_an_existing_database(tmp_path):
    path = tmp_path / "account.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE order_plan"))
    engine.dispose()
    assert "order_plan" not in {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}

    init_db(f"sqlite:///{path}", migrate_execution_schema=True).dispose()

    con = sqlite3.connect(path)
    triggers = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert {"order_plan_no_update", "order_plan_no_delete"} <= triggers
    con.close()


# --- T5: order_event y shadow_signal --------------------------------------------------------------------------------

ORDER_EVENT_COLUMNS = {"id", "event_uid", "plan_number", "trade_id", "source", "kind", "at_utc", "half", "payload"}
SHADOW_SIGNAL_COLUMNS = {"id", "trade_id", "kind", "row_type", "created_at", "payload"}


def _event(event_uid="ea-20261102T124601123Z-000123", **fields):
    values = dict(event_uid=event_uid, plan_number=1000042, trade_id="a1", source="ea", kind="filled",
                  at_utc=datetime(2026, 11, 2, 12, 46, 1), half="A",
                  payload='{"ticket": 9876543, "price": 7685.8, "volume": 0.1, "deal_reason": "expert"}')
    values.update(fields)
    return OrderEvent(**values)


def _signal(**fields):
    values = dict(trade_id="a1", kind="limit_midpoint_4h", row_type="signal", created_at=SAVED,
                  payload='{"direction": "sell", "entry": 7701.6}')
    values.update(fields)
    return ShadowSignal(**values)


@pytest.mark.parametrize("table, expected", [("order_event", ORDER_EVENT_COLUMNS),
                                             ("shadow_signal", SHADOW_SIGNAL_COLUMNS)])
def test_t5_columns(session, table, expected):
    assert {c["name"] for c in inspect(session.bind).get_columns(table)} == expected


def test_order_event_insert_and_blast_master_event_without_half(session):
    session.add(_event())
    session.add(_event(event_uid="bm-3f0b6c2e", source="blast_master", kind="sent", half=None, payload="{}"))
    session.commit()
    rows = session.execute(text("SELECT source, kind, half FROM order_event ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [("ea", "filled", "A"), ("blast_master", "sent", None)]


def test_order_event_uid_cannot_repeat(session):
    session.add(_event())
    session.commit()
    session.add(_event(kind="placed"))
    with pytest.raises(exc.IntegrityError):
        session.commit()


def test_shadow_signal_insert_signal_and_result(session):
    session.add(_signal())
    session.add(_signal(row_type="result", payload='{"result_units": 1.02, "status": "filled"}'))
    session.commit()
    assert session.execute(text("SELECT count(*) FROM shadow_signal")).scalar() == 2


@pytest.mark.parametrize("table, make", [("order_event", _event), ("shadow_signal", _signal)])
@pytest.mark.parametrize("statement", ["UPDATE {table} SET kind = 'x'", "DELETE FROM {table}"])
def test_t5_tables_are_append_only(session, table, make, statement):
    session.add(make())
    session.commit()
    with pytest.raises(exc.IntegrityError, match="append-only"):
        session.execute(text(statement.format(table=table)))


@pytest.mark.parametrize("table", ["order_event", "shadow_signal"])
def test_t5_tables_have_no_foreign_key(session, table):
    assert inspect(session.bind).get_foreign_keys(table) == []


def test_init_db_adds_t5_tables_to_an_existing_database(tmp_path):
    path = tmp_path / "account.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE order_event"))
        conn.execute(text("DROP TABLE shadow_signal"))
    engine.dispose()

    init_db(f"sqlite:///{path}").dispose()

    con = sqlite3.connect(path)
    triggers = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    assert {"order_event_no_update", "order_event_no_delete", "shadow_signal_no_update",
            "shadow_signal_no_delete"} <= triggers
    con.close()


# --- T6: origen y número de plan en tactical_audit ------------------------------------------------------------------

def _account_db_with_todays_schema(path):
    """Una DB como las reales de hoy: un análisis y una ejecución manual, sin las tablas de la spec 003 ni `origin` ni
    `order_plan_number`. La usan también los tests de la guarda del esquema (revisión A2)."""
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        s.add(_unified("a1"))
        s.add(TacticalAudit(id="x1", trade_id="a1", entry_price=7686.0))
        s.commit()
    with engine.begin() as conn:
        for table in SPEC003_TABLES:
            conn.execute(text(f"DROP TABLE {table}"))
        conn.execute(text("ALTER TABLE tactical_audit DROP COLUMN origin"))
        conn.execute(text("ALTER TABLE tactical_audit DROP COLUMN order_plan_number"))
    engine.dispose()


def test_init_db_adds_origin_and_existing_rows_read_manual(tmp_path):
    path = tmp_path / "account.db"
    _account_db_with_todays_schema(path)
    columns = {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(tactical_audit)")}
    assert "origin" not in columns and "order_plan_number" not in columns

    init_db(f"sqlite:///{path}", migrate_execution_schema=True).dispose()

    con = sqlite3.connect(path)
    assert con.execute("SELECT id, origin, order_plan_number, entry_price FROM tactical_audit").fetchall() == [
        ("x1", "manual", None, 7686.0)]
    con.close()


def test_init_db_twice_is_harmless(tmp_path):
    path = tmp_path / "account.db"
    _account_db_with_todays_schema(path)
    init_db(f"sqlite:///{path}", migrate_execution_schema=True).dispose()
    init_db(f"sqlite:///{path}").dispose()
    assert sqlite3.connect(path).execute("SELECT origin FROM tactical_audit").fetchall() == [("manual",)]


def test_new_manual_execution_defaults_to_manual(session):
    session.add(_unified("a1"))
    session.add(TacticalAudit(id="x1", trade_id="a1"))
    session.commit()
    assert session.execute(text("SELECT origin, order_plan_number FROM tactical_audit")).one() == ("manual", None)


def test_demo_execution_keeps_origin_and_plan_number(session):
    session.add(_unified("a1"))
    session.add(TacticalAudit(id="x1", trade_id="a1", origin="demo_auto", order_plan_number=1000042))
    session.commit()
    assert session.execute(text("SELECT origin, order_plan_number FROM tactical_audit")).one() == ("demo_auto",
                                                                                                 1000042)
