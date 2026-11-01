"""
tests/test_report_origin.py — el origen de cada ejecución en los reportes (spec 003, T51; RF-46, D37).

Los totales en dinero salen también por origen (`manual` o `demo_auto`), y las filas de antes se leen como manual.
"""
import datetime
import sqlite3

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.analytics_engine import compute_trade_kpis_extended
from tools.database import EfficiencyAudit, TacticalAudit, UnifiedDepartment, init_db
from tools.report_data import load_report_data


def executions():
    return pd.DataFrame({
        "origin": ["manual", "manual", "demo_auto", "demo_auto"],
        "order_filled": [True, True, True, True],
        "pnl_and_cost": [50.0, -20.0, 103.2, -98.9],
        "r_multiple": [1.0, -0.4, 1.075, -1.03],
        "entry_time": pd.to_datetime(["2026-11-02 07:00", "2026-11-03 07:00", "2026-11-04 07:00", "2026-11-05 07:00"]),
        "exit_time": pd.to_datetime(["2026-11-02 09:00", "2026-11-03 09:00", "2026-11-04 09:00", "2026-11-05 09:00"]),
    })


def test_money_totals_by_origin():
    kpis, curve, segments = compute_trade_kpis_extended(executions())
    by_origin = segments["origin"].set_index("origin")
    assert round(float(by_origin.loc["manual", "pnl_sum"]), 2) == 30.0
    assert round(float(by_origin.loc["demo_auto", "pnl_sum"]), 2) == 4.3
    assert int(by_origin.loc["manual", "trades"]) == 2 and int(by_origin.loc["demo_auto", "trades"]) == 2


def _seed(engine, origin):
    with Session(engine) as session:
        session.add(UnifiedDepartment(
            id=f"t-{origin}", asset="XAUUSD", market_bias="Bullish", calc_edge=0.5, p4_hierarchy="x",
            p1_timeframe="15M", p1_type="x", nodes_l1=1, nodes_l2=1, tactical_classification="x", long_prob=0.8,
            short_prob=0.2, no_trade_prob=0.0))
        session.add(EfficiencyAudit(id=f"t-{origin}", bias_a="BOS", resolution_type="Confirmed (A equal to B)",
                                    real_bias_b="BOS", specific_bias_compliance="Valid"))
        session.add(TacticalAudit(trade_id=f"t-{origin}", origin=origin, order_filled=True, r_multiple=1.0,
                                  pnl_and_cost=10.0, entry_time=datetime.datetime(2026, 11, 2, 7),
                                  exit_time=datetime.datetime(2026, 11, 2, 9)))
        session.commit()


def test_report_data_carries_the_origin(tmp_path):
    engine = init_db(f"sqlite:///{tmp_path / 'x.db'}")
    _seed(engine, "manual")
    _seed(engine, "demo_auto")
    data = load_report_data(engine)
    assert sorted(data.merged["origin"]) == ["demo_auto", "manual"]
    assert sorted(data.tactical_df["origin"]) == ["demo_auto", "manual"]


def test_a_db_without_the_origin_column_reads_as_manual(tmp_path):
    path = tmp_path / "old.db"
    engine = init_db(f"sqlite:///{path}")
    _seed(engine, "manual")
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE tactical_audit DROP COLUMN origin")
    con.commit()
    con.close()
    data = load_report_data(create_engine(f"sqlite:///{path}"))
    assert list(data.tactical_df["origin"]) == ["manual"] and list(data.merged["origin"]) == ["manual"]
