"""
tests/test_p0_level_drift.py — la deriva de los niveles por etapa (spec 003, T72; RF-58), con DBs y análisis de prueba
en `tmp_path`: nunca las DBs reales.
"""
import sqlite3
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy.orm import Session

from tools import p0_level_drift as drift
from tools.database import init_db
from tools.execution_store import insert_event, insert_plan

POPULATION_START = datetime(2026, 10, 9, 17, 0)


def account_with_plans(path, plans=(), sent=()):
    session = Session(init_db(f"sqlite:///{path}", migrate_execution_schema=True))
    numbers = []
    for created in plans:
        numbers.append(insert_plan(session, account_key="000", trade_id=f"t-{created:%H%M}", kind="on_save",
                                   mode="suggest", created_at=created, anchor_at=created, saved_at=created,
                                   reason=None).plan_number)
    for k, at in enumerate(sent):
        insert_event(session, event_uid=f"bm-{k}", plan_number=numbers[0], trade_id="t", source="blast_master",
                     kind="sent", at_utc=at)
    session.close()
    return str(path)


def test_stage_starts_come_from_the_first_plan_and_the_first_order_sent(tmp_path):
    a = account_with_plans(tmp_path / "a.db", plans=[datetime(2026, 11, 10, 7, 0), datetime(2026, 11, 12, 8, 0)],
                           sent=[datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc)])
    b = account_with_plans(tmp_path / "b.db", plans=[datetime(2026, 11, 9, 6, 30)])
    old = tmp_path / "old.db"                                    # antes de la migración de T73: sin las tablas nuevas
    sqlite3.connect(old).execute("CREATE TABLE unified_department (id TEXT)").connection.close()
    assert drift.stage_starts([a, b, str(old), str(tmp_path / "missing.db")]) == (
        datetime(2026, 11, 9, 6, 30), datetime(2026, 11, 20, 8, 0))     # 14:00 UTC = 08:00 GT
    assert drift.stage_starts([str(old)]) == (None, None)


def test_the_period_of_an_analysis_is_by_its_anchor():
    s1, s2 = datetime(2026, 11, 9, 6, 30), datetime(2026, 11, 20, 8, 0)
    assert [drift.period_of(datetime(2026, 11, d, 7, 0), s1, s2) for d in (8, 9, 20, 21)] == [
        drift.BEFORE, drift.STAGE_1, drift.STAGE_1, drift.STAGE_2]
    assert drift.period_of(datetime(2026, 12, 1), None, None) == drift.BEFORE


def item(symbol, anchor, start, evp, si):
    return SimpleNamespace(symbol=symbol, anchor=datetime.fromisoformat(anchor), start_price=start, evp=evp, si=si)


def test_drift_rows_give_counts_and_median_distances_without_results():
    items = [item("XAUUSD", "2026-10-01 07:00", 4000, 4100, 3960),       # 2.5% y 1%: antes de la población
             item("XAUUSD", "2026-10-20 07:00", 4000, 4080, 3980),       # 2% y 0.5%
             item("XAUUSD", "2026-11-15 07:00", 4000, 4040, 3990)]       # Etapa 1: 1% y 0.25%
    rows = drift.drift_rows(items, stage_1=datetime(2026, 11, 9, 6, 30), stage_2=None,
                            population_start=POPULATION_START)
    assert [(r["period"], r["analyses"], r["in_population"], r["validation_pct"], r["invalidation_pct"], r["ratio"])
            for r in rows] == [(drift.BEFORE, 2, 1, 2.25, 0.75, 3.25), (drift.STAGE_1, 1, 1, 1.0, 0.25, 4.0),
                               (drift.STAGE_2, 0, 0, None, None, None)]
    text = drift.format_report(rows, stage_1=datetime(2026, 11, 9, 6, 30), stage_2=None)
    assert "Etapa 2: no empezó" in text and "aciertos" not in text


def test_results_by_period_count_only_resolved_opinions():
    case = lambda d, o2, s4s: SimpleNamespace(anchor=datetime(2026, 11, d, 7, 0), o2_dir=o2, s4s=s4s)  # noqa: E731
    cases = [case(8, 1, 1), case(8, -1, 1), case(8, 0, 1), case(15, 1, None), case(15, -1, -1), case(15, 1, 0)]
    assert drift.results_by_period(cases, stage_1=datetime(2026, 11, 9, 6, 30), stage_2=None) == {
        drift.BEFORE: (1, 2), drift.STAGE_1: (1, 2), drift.STAGE_2: (0, 0)}
