"""
tests/test_ea_tester_events.py — las líneas reales que escribió el programa de MetaTrader en el probador, leídas por
blast_master (spec 003, T66; RF-31 a RF-33, RF-37, RF-43).

Las dos corridas de T66 del 2026-11-03 (XAUUSD M1 del 28-10, órdenes de prueba de `tools/ea_scenarios.py`, sin datos del
diario), copiadas tal cual de `Common/Files/BlastMaster/tester/events/20261028.log`. Prueban que la ingesta de T40, el
resultado por mitad y el estado de RF-40 entienden lo que escribe el programa real, no solo el simulado:
- corrida 1: 999000041 rechazada por el broker en las dos mitades; 999000042 primer objetivo, stop de B a la entrada y
  B cerrada por ese stop; 999000043 primer objetivo y objetivo final; 999000044 stop de las dos;
- corrida 2: 999000042 primer objetivo y `breakeven_missed`.
Los cierres del broker llevan un uid fijo (`ea-deal-<transacción>`): una ingesta repetida no los duplica.
"""
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, NamedTuple, Optional

from sqlalchemy.orm import Session

from config.execution import load_execution_config
from core.execution_status import PlanRecord, analysis_state
from tools.database import OrderEvent, init_db
from tools.execution_channel import FileChannel
from tools.execution_reconcile import half_results, ingest_events
from tools.execution_store import insert_plan

RUN_1 = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351875-1|plan=999000041|half=A|kind=rejected|reason=TRADE_RETCODE_INVALID_VOLUME|detail=Invalid volume
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351875-2|plan=999000041|half=B|kind=rejected|reason=TRADE_RETCODE_INVALID_VOLUME|detail=Invalid volume
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-3|plan=999000042|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-4|plan=999000042|half=A|kind=filled|ticket=2|deal=2|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4062.10|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-5|plan=999000042|half=B|kind=filled|ticket=3|deal=3|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4162.00|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-6|plan=999000043|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-7|plan=999000043|half=A|kind=filled|ticket=4|deal=4|price=4061.66|volume=0.01|commission=0.00|requested=4061.66|risk=40.34|sl=4102.00|tp=4061.30|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-8|plan=999000043|half=B|kind=filled|ticket=5|deal=5|price=4061.66|volume=0.01|commission=0.00|requested=4061.66|risk=40.34|sl=4102.00|tp=4061.00|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-9|plan=999000044|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351890-10|plan=999000044|half=A|kind=filled|ticket=6|deal=6|price=4061.66|volume=0.01|commission=0.00|requested=4061.66|risk=1.04|sl=4062.70|tp=4058.00|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3351906-11|plan=999000044|half=B|kind=filled|ticket=7|deal=7|price=4061.66|volume=0.01|commission=0.00|requested=4061.66|risk=1.04|sl=4062.70|tp=4050.00|deal_reason=expert
at=2026-10-28T01:02:20Z|uid=ea-deal-8|plan=999000043|half=A|kind=first_target|ticket=4|deal=8|price=4061.30|volume=0.01|profit=0.36|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:02:20Z|uid=ea-deal-9|plan=999000043|half=B|kind=final_target|ticket=5|deal=9|price=4061.00|volume=0.01|profit=0.66|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:02:40Z|uid=ea-20261028T010240Z-3351921-12|plan=999000042|half=B|kind=sl_to_entry|ticket=3|sl=4061.75|price=4062.19|trigger=first_target at 2026-10-28T01:02:40
at=2026-10-28T01:02:40Z|uid=ea-deal-10|plan=999000042|half=A|kind=first_target|ticket=2|deal=10|price=4062.10|volume=0.01|profit=0.35|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:03:40Z|uid=ea-deal-11|plan=999000042|half=B|kind=stop|ticket=3|deal=11|price=4061.75|volume=0.01|profit=0.00|commission=0.00|swap=0.00|deal_reason=sl
at=2026-10-28T01:20:40Z|uid=ea-deal-12|plan=999000044|half=A|kind=stop|ticket=6|deal=12|price=4062.70|volume=0.01|profit=-1.04|commission=0.00|swap=0.00|deal_reason=sl
at=2026-10-28T01:20:40Z|uid=ea-deal-13|plan=999000044|half=B|kind=stop|ticket=7|deal=13|price=4062.70|volume=0.01|profit=-1.04|commission=0.00|swap=0.00|deal_reason=sl"""

RUN_2 = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3416640-1|plan=999000042|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3416640-2|plan=999000042|half=A|kind=filled|ticket=2|deal=2|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4062.10|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-3416656-3|plan=999000042|half=B|kind=filled|ticket=3|deal=3|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4162.00|deal_reason=expert
at=2026-10-28T01:02:40Z|uid=ea-deal-4|plan=999000042|half=A|kind=first_target|ticket=2|deal=4|price=4062.10|volume=0.01|profit=0.35|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:05:40Z|uid=ea-20261028T010540Z-3416671-4|plan=999000042|half=B|kind=breakeven_missed|ticket=3|deal=5|price=4060.54|volume=0.01|profit=-1.21|commission=0.00|swap=0.00|deal_reason=expert|detail=price 4060.54 already past the entry 4061.75 (first_target at 2026-10-28T01:02:40)"""

ACCOUNT = {"999": "flight_account_999_tester.db"}
CFG = load_execution_config({"EXECUTION_MODE": "auto", "COMMISSION_PER_LOT": "XAUUSD=0", "SPREAD_MAX_PRICE": "XAUUSD=1.0"})
AFTER = datetime(2026, 10, 29, tzinfo=timezone.utc)


class Ev(NamedTuple):
    plan_number: Optional[int]
    kind: str
    half: Optional[str]
    at_utc: datetime
    payload: Mapping[str, Any]


def ingested(tmp_path, lines):
    """Las líneas en el canal y los planes 999000001 a 999000044 en una cuenta de prueba; devuelve la ingesta y la
    sesión."""
    channel = tmp_path / "channel"
    (channel / "events").mkdir(parents=True)
    (channel / "events" / "20261028.log").write_text(lines + "\n", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    session = Session(init_db(f"sqlite:///{data / ACCOUNT['999']}", migrate_execution_schema=True))
    saved = datetime(2026, 10, 27, 18, 59)
    for n in range(1, 53):
        insert_plan(session, account_key="999", trade_id=f"tester-t66-{n}", kind="on_save", mode="auto",
                    created_at=saved, anchor_at=saved, saved_at=saved, reason=None)
    result = ingest_events(FileChannel(str(channel)), ACCOUNT, data_dir=str(data), sessions={"999": session})
    return result, session


def events_of(session, plan):
    rows = session.query(OrderEvent).filter(OrderEvent.plan_number == plan).all()
    return [Ev(r.plan_number, r.kind, r.half, r.at_utc.replace(tzinfo=timezone.utc), json.loads(r.payload))
            for r in rows]


def state_of(session, plan):
    record = PlanRecord(plan_number=plan, trade_id=f"tester-t66-{plan % 1000}", mode="auto", reason=None,
                        saved_utc=datetime(2026, 10, 28, 0, 59, tzinfo=timezone.utc))
    return analysis_state([record], events_of(session, plan), now_utc=AFTER, cfg=CFG, has_position_or_deal=True)


def results_of(session, plan):
    return [(h.half, h.entry, h.exit, h.profit) for h in half_results(events_of(session, plan))]


def test_every_line_of_the_program_is_read(tmp_path):
    result, _ = ingested(tmp_path, RUN_1)
    assert (result.inserted, result.repeated, result.problems, result.pending_lines) == (18, 0, [], 0)
    again = ingest_events(FileChannel(str(tmp_path / "channel")), ACCOUNT, data_dir=str(tmp_path / "data"))
    assert (again.inserted, again.repeated) == (0, 18)


def test_each_case_has_its_state_and_its_results(tmp_path):
    _, session = ingested(tmp_path, RUN_1)
    assert {p: state_of(session, p).label for p in (999000041, 999000042, 999000043, 999000044)} == {
        999000041: "not sent: broker_rejected", 999000042: "closed: breakeven", 999000043: "closed: target",
        999000044: "closed: stop"}
    assert results_of(session, 999000042) == [("A", Decimal("4061.75"), Decimal("4062.10"), Decimal("0.35")),
                                              ("B", Decimal("4061.75"), Decimal("4061.75"), Decimal("0.00"))]
    assert results_of(session, 999000043) == [("A", Decimal("4061.66"), Decimal("4061.30"), Decimal("0.36")),
                                              ("B", Decimal("4061.66"), Decimal("4061.00"), Decimal("0.66"))]
    assert results_of(session, 999000044) == [("A", Decimal("4061.66"), Decimal("4062.70"), Decimal("-1.04")),
                                              ("B", Decimal("4061.66"), Decimal("4062.70"), Decimal("-1.04"))]


def test_a_close_carries_the_time_of_its_deal(tmp_path):
    """Un cierre del broker va con la hora de su transacción, no con la de la vuelta en que el programa lo vio."""
    _, session = ingested(tmp_path, RUN_1)
    stops = [e for e in events_of(session, 999000044) if e.kind == "stop"]
    assert [(e.half, e.at_utc, e.payload["deal_reason"]) for e in stops] == [
        ("A", datetime(2026, 10, 28, 1, 20, 40, tzinfo=timezone.utc), "sl"),
        ("B", datetime(2026, 10, 28, 1, 20, 40, tzinfo=timezone.utc), "sl")]


def test_breakeven_missed_is_read(tmp_path):
    result, session = ingested(tmp_path, RUN_2)
    assert (result.inserted, result.problems) == (5, [])
    assert state_of(session, 999000042).label == "breakeven missed: half B closed at market"
    assert results_of(session, 999000042) == [("A", Decimal("4061.75"), Decimal("4062.10"), Decimal("0.35")),
                                              ("B", Decimal("4061.75"), Decimal("4060.54"), Decimal("-1.21"))]


# --- T76a a T76d: las cinco corridas del probador del 2026-11-27 (versión 1.11 del programa) -------------------------

RUN_QUEUE = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-87567015-1|plan=999000021|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-deal-2|plan=999000021|half=A|kind=filled|ticket=2|deal=2|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4062.10|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-deal-3|plan=999000021|half=B|kind=filled|ticket=3|deal=3|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4162.00|deal_reason=expert
at=2026-10-28T01:02:40Z|uid=ea-20261028T010240Z-87567031-2|plan=999000021|half=B|kind=sl_to_entry|ticket=3|sl=4061.75|price=4062.19|trigger=first_target at 2026-10-28T01:02:40
at=2026-10-28T01:02:40Z|uid=ea-deal-4|plan=999000021|half=A|kind=first_target|ticket=2|deal=4|price=4062.10|volume=0.01|profit=0.35|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:03:40Z|uid=ea-deal-5|plan=999000021|half=B|kind=stop|ticket=3|deal=5|price=4061.75|volume=0.01|profit=0.00|commission=0.00|swap=0.00|deal_reason=sl"""

RUN_HISTORY = """at=2026-10-28T01:02:00Z|uid=ea-deal-3|plan=999000021|half=B|kind=filled|ticket=3|deal=3|price=4061.75|volume=0.01|commission=0.00|deal_reason=expert|detail=announced again from the history
at=2026-10-28T01:02:00Z|uid=ea-deal-2|plan=999000021|half=A|kind=filled|ticket=2|deal=2|price=4061.75|volume=0.01|commission=0.00|deal_reason=expert|detail=announced again from the history
at=2026-10-28T01:02:40Z|uid=ea-20261028T010240Z-87958234-2|plan=999000021|half=B|kind=sl_to_entry|ticket=3|sl=4061.75|price=4062.19|trigger=first_target at 2026-10-28T01:02:40
at=2026-10-28T01:02:40Z|uid=ea-deal-4|plan=999000021|half=A|kind=first_target|ticket=2|deal=4|price=4062.10|volume=0.01|profit=0.35|commission=0.00|swap=0.00|deal_reason=tp
at=2026-10-28T01:03:40Z|uid=ea-deal-5|plan=999000021|half=B|kind=stop|ticket=3|deal=5|price=4061.75|volume=0.01|profit=0.00|commission=0.00|swap=0.00|deal_reason=sl"""

RUN_NO_CANDLES = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-88030171-1|plan=999000021|kind=not_placed|reason=touch_unknown|detail=no 1-minute candles since the anchor (CopyRates returned -1, error 0)"""

RUN_KILL_SWITCH = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-88099437-1|plan=999000021|kind=not_placed|reason=kill_switch|detail=the program's InpKillSwitch input is on"""

RUN_DUPLICATE = """at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-88171531-1|plan=999000051|kind=placed
at=2026-10-28T01:02:00Z|uid=ea-deal-2|plan=999000051|half=A|kind=filled|ticket=2|deal=2|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4102.00|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-deal-3|plan=999000051|half=B|kind=filled|ticket=3|deal=3|price=4061.75|volume=0.01|commission=0.00|requested=4061.75|risk=39.75|sl=4022.00|tp=4162.00|deal_reason=expert
at=2026-10-28T01:02:00Z|uid=ea-20261028T010200Z-88171531-2|plan=999000052|kind=not_placed|reason=already_processed|detail=open position with magic 310290000511 (plan 999000051 of the same analysis)"""


def test_a_lost_event_comes_back_with_its_fixed_id_and_enters_once(tmp_path):
    """T76a: la corrida de la cola y la del historial son la misma operación. Los `filled` y los cierres llevan el uid
    de su transacción, así que al leer las dos corridas entran una sola vez; solo `sl_to_entry`, que no sale de una
    transacción, tiene un uid distinto en cada corrida."""
    result, session = ingested(tmp_path, RUN_QUEUE)
    assert (result.inserted, result.repeated, result.problems) == (6, 0, [])
    (tmp_path / "channel" / "events" / "20261029.log").write_text(RUN_HISTORY + "\n", encoding="utf-8")
    again = ingest_events(FileChannel(str(tmp_path / "channel")), ACCOUNT, data_dir=str(tmp_path / "data"),
                          sessions={"999": session})
    assert (again.inserted, again.repeated) == (1, 6)          # el lector descarta el uid repetido entre archivos; solo
    # entra el sl_to_entry de la segunda corrida, y los 6 de la primera ya estaban
    kinds = sorted(e.kind for e in events_of(session, 999000021))
    assert kinds == ["filled", "filled", "first_target", "placed", "sl_to_entry", "sl_to_entry", "stop"]
    assert results_of(session, 999000021) == [("A", Decimal("4061.75"), Decimal("4062.10"), Decimal("0.35")),
                                              ("B", Decimal("4061.75"), Decimal("4061.75"), Decimal("0.00"))]


def test_the_history_run_lost_only_placed():
    """La cola descartada pierde `placed` (no sale de una transacción) y lo demás reaparece desde el historial."""
    kinds = [dict(p.split("=", 1) for p in line.split("|") if "=" in p)["kind"] for line in RUN_HISTORY.split("\n")]
    assert sorted(kinds) == ["filled", "filled", "first_target", "sl_to_entry", "stop"]
    assert RUN_HISTORY.count("announced again from the history") == 2


def test_the_refusals_of_the_new_checks_are_read(tmp_path):
    """T76b, T76c y T76d: `touch_unknown`, `kill_switch` y `already_processed` por duplicado del mismo análisis."""
    for name, lines, plan, label in (("candles", RUN_NO_CANDLES, 999000021, "not sent: touch_unknown"),
                                     ("kill", RUN_KILL_SWITCH, 999000021, "not sent: kill_switch"),
                                     ("duplicate", RUN_DUPLICATE, 999000052, "not sent: already_processed")):
        folder = tmp_path / name
        folder.mkdir()
        result, session = ingested(folder, lines)
        assert result.problems == []
        assert state_of(session, plan).label == label
    assert state_of(session, 999000051).label == "order filled"      # el primer plan del mismo análisis sí se colocó
