"""
tests/test_execution_reconcile.py — eventos del programa a `order_event`, conciliación y Tactical Audit (spec 003, T40,
T49, T50; RF-37, RF-43 a RF-47).

T40: eventos de dos cuentas del diario y una ingesta repetida, con el programa falso en `tmp_path`.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping, NamedTuple, Optional
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

import cli.main as cli
from config.execution import magic_for
from tests.fakes.fake_ea import FakeEA
from tools.database import OrderEvent, TacticalAudit, UnifiedDepartment, init_db
from tools.execution_channel import FileChannel
from tools.execution_reconcile import half_results, ingest_events, reconcile_operation, update_demo_auto_judgement
from tools.execution_store import insert_plan

UTC = timezone.utc
ACCOUNTS = {"000": "flight_account_001_xauusd.db", "001": "flight_account_000_us500.db"}
XAU = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"
US500 = "c01c9e93-1111-2222-3333-444444444444"


def plan(session, account_key, trade_id):
    saved = datetime(2026, 11, 2, 6, 45, 21)
    return insert_plan(session, account_key=account_key, trade_id=trade_id, kind="on_save", mode="auto",
                       created_at=saved, anchor_at=saved, saved_at=saved, reason=None).plan_number


@pytest.fixture
def setup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    sessions = {key: Session(init_db(f"sqlite:///{data / name}")) for key, name in ACCOUNTS.items()}
    xau_plan, us_plan = plan(sessions["000"], "000", XAU), plan(sessions["001"], "001", US500)
    clock = {"now": datetime(2026, 11, 2, 12, 46, 1, tzinfo=UTC)}
    ea = FakeEA(str(tmp_path / "channel"), clock=lambda: clock["now"])
    return ea, FileChannel(str(tmp_path / "channel")), data, (xau_plan, us_plan)


def events_in(data, filename):
    con = sqlite3.connect(data / filename)
    rows = con.execute("SELECT plan_number, trade_id, source, kind, half, payload FROM order_event ORDER BY id").fetchall()
    con.close()
    return rows


def test_events_of_two_accounts_go_to_their_own_db(setup):
    ea, channel, data, (xau_plan, us_plan) = setup
    assert (xau_plan, us_plan) == (1, 1000001)
    ea.emit("placed", plan=xau_plan)
    ea.emit("filled", plan=xau_plan, half="A", ticket=11, price="4040.12", volume="0.02", deal_reason="expert")
    ea.emit("filled", plan=us_plan, half="B", ticket=12, price="7686.00", volume="1.2", deal_reason="expert")
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert (result.inserted, result.repeated, result.problems) == (3, 0, [])
    xau = events_in(data, ACCOUNTS["000"])
    assert [(r[0], r[1], r[2], r[3], r[4]) for r in xau] == [(1, XAU, "ea", "placed", None),
                                                              (1, XAU, "ea", "filled", "A")]
    assert json.loads(xau[1][5]) == {"ticket": "11", "price": "4040.12", "volume": "0.02", "deal_reason": "expert"}
    assert [(r[0], r[1], r[3]) for r in events_in(data, ACCOUNTS["001"])] == [(1000001, US500, "filled")]


def test_repeated_ingestion_adds_nothing(setup):
    ea, channel, data, (xau_plan, _) = setup
    ea.emit("placed", plan=xau_plan)
    ingest_events(channel, ACCOUNTS, data_dir=str(data))
    ea.emit("filled", plan=xau_plan, half="A", price="4040.12")
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert (result.inserted, result.repeated) == (1, 1)
    assert len(events_in(data, ACCOUNTS["000"])) == 2


def test_events_that_cannot_be_placed_are_reported(setup):
    ea, channel, data, _ = setup
    ea.emit("manual_intervention", action="close")                     # sin plan
    ea.emit("filled", plan=2000001, half="A")                           # cuenta 002, fuera de la lista
    ea.emit("filled", plan=1000099, half="A")                           # plan que no existe en la cuenta 001
    ea.emit("filled", plan=1, half="A", complete=False)                 # línea a medias: todavía no
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert result.inserted == 0 and result.pending_lines == 1
    assert [p.split(": ", 1)[1] for p in result.problems] == [
        "event without plan (manual_intervention)", "plan 2000001 is not in account 002",
        "plan 1000099 is not in account 001"]
    assert events_in(data, ACCOUNTS["000"]) == [] and events_in(data, ACCOUNTS["001"]) == []


def test_a_close_without_its_half_is_rejected(setup):
    """Revisión M4: un cierre sin mitad no entra (su resultado no se puede asignar); el de su mitad, sí."""
    ea, channel, data, (_, us_plan) = setup
    ea.emit("stop_out", plan=us_plan, price="7740.00", profit="-16.80")
    ea.emit("manual_intervention", plan=us_plan, action="close", price="7741.00")
    ea.emit("manual_intervention", plan=us_plan, half="A", action="modify")   # no es un cierre: entra
    ea.emit("stop_out", plan=us_plan, half="B", price="7740.00", profit="-8.40")
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert result.inserted == 2
    assert [p.split(": ", 1)[1] for p in result.problems] == [
        "stop_out without its half (plan 1000001)", "manual_intervention without its half (plan 1000001)"]
    assert [(r[3], r[4]) for r in events_in(data, ACCOUNTS["001"])] == [("manual_intervention", "A"), ("stop_out", "B")]


def test_unreadable_lines_are_reported(setup, tmp_path):
    ea, channel, data, _ = setup
    folder = tmp_path / "channel" / "events"
    folder.mkdir(parents=True)
    (folder / "20261102.log").write_text("at=bad|uid=x|kind=filled\n", encoding="ascii")
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert result.inserted == 0 and "bad_line" in result.problems[0]


# --- T49: conciliación y fila demo_auto -------------------------------------------------------------------------------


class Ev(NamedTuple):
    plan_number: int
    kind: str
    at_utc: datetime
    half: Optional[str] = None
    payload: Mapping[str, Any] = {}


class Deal(NamedTuple):
    ticket: int
    entry: str
    magic: int
    volume: Decimal
    price: Decimal
    profit: Decimal = Decimal("0")
    commission: Decimal = Decimal("0")
    swap: Decimal = Decimal("0")
    position_id: Optional[int] = None


PLAN = {"plan_number": 1000001, "trade_id": US500, "direction": "sell", "symbol": "US500", "stop": 7726,
        "tp_b": 7640, "unit": 40, "volume_total": 2.4, "balance_used": 10000}


def at(minutes):
    return datetime(2026, 11, 2, 12, 46, tzinfo=UTC) + timedelta(minutes=minutes)


def fill(half, price="7686.00", volume="1.2"):
    return Ev(1000001, "filled", at(0), half, {"price": price, "volume": volume, "commission": "0"})


def close(kind, half, price, profit, minutes=60):
    return Ev(1000001, kind, at(minutes), half, {"price": price, "profit": profit, "commission": "0", "swap": "0"})


BOTH = [fill("A"), fill("B"), close("first_target", "A", "7646.00", "48.00", 20),
        close("final_target", "B", "7640.00", "55.20", 60)]


def deals_for(half, entry, exit_, profit, volume="1.2"):
    magic = magic_for(1000001, half)
    return [Deal(1, "in", magic, Decimal(volume), Decimal(entry)),
            Deal(2, "out", magic, Decimal(volume), Decimal(exit_), profit=Decimal(profit))]


BOTH_DEALS = deals_for("A", "7686.00", "7646.00", "48.00") + deals_for("B", "7686.00", "7640.00", "55.20")


@pytest.fixture
def account(tmp_path):
    session = Session(init_db(f"sqlite:///{tmp_path / 'flight_account_000_us500.db'}"))
    session.add(UnifiedDepartment(
        id=US500, asset="US500", market_bias="Bearish", calc_edge=-0.3, p4_hierarchy="x", p1_timeframe="x",
        p1_type="x", nodes_l1=0, nodes_l2=0, tactical_classification="x", long_prob=0.2, short_prob=0.6,
        no_trade_prob=0.2))
    session.commit()
    return session


def demo_rows(session):
    return session.query(TacticalAudit).filter(TacticalAudit.origin == "demo_auto").all()


def run(session, events, deals, minutes=120):
    return reconcile_operation(session, PLAN, events, deals, now_utc=at(minutes), unreconciled_after_h=24)


def test_two_halves_reconciled_make_one_demo_auto_row(account):
    assert run(account, BOTH, BOTH_DEALS).status == "reconciled"
    (row,) = demo_rows(account)
    assert (row.trade_id, row.order_plan_number, row.order_filled, row.size_source, row.trade_decision) == (
        US500, 1000001, True, "demo_auto", "Short")
    assert (float(row.entry_price), float(row.size), float(row.stop_loss), float(row.take_profit)) == (
        7686.0, 2.4, 7726.0, 7640.0)
    assert float(row.closing_price) == 7643.0                            # (7646 × 1.2 + 7640 × 1.2) / 2.4
    assert (float(row.r_multiple), float(row.pnl_and_cost), float(row.risk_usd)) == (1.075, 103.2, 96.0)
    assert row.entry_time == datetime(2026, 11, 2, 6, 46) and row.exit_time == datetime(2026, 11, 2, 7, 46)
    assert row.lesson_learned is None and row.primary_emotion is None   # el juicio queda vacío (RF-47)
    assert [e.kind for e in account.query(OrderEvent)] == ["reconciled"]


def test_one_half_only(account):
    events = [fill("B"), close("final_target", "B", "7640.00", "55.20")]
    assert run(account, events, deals_for("B", "7686.00", "7640.00", "55.20")).status == "reconciled"
    (row,) = demo_rows(account)
    assert (float(row.size), float(row.r_multiple)) == (1.2, 0.575)     # 55.2 / 96


def test_a_price_difference_is_flagged_once_and_makes_no_row(account):
    deals = deals_for("A", "7686.00", "7646.00", "48.00") + deals_for("B", "7686.00", "7641.00", "54.00")
    result = run(account, BOTH, deals)
    assert result.status == "reconcile_mismatch" and "half B exit: events 7640.00, account 7641.00" in result.differences
    run(account, BOTH, deals)
    assert demo_rows(account) == []
    (event,) = account.query(OrderEvent).all()
    assert event.kind == "reconcile_mismatch" and "half B exit" in event.payload


def test_repeated_reconciliation_does_not_duplicate(account):
    run(account, BOTH, BOTH_DEALS)
    run(account, BOTH, BOTH_DEALS)
    assert len(demo_rows(account)) == 1
    assert [e.kind for e in account.query(OrderEvent)] == ["reconciled"]


def test_open_operation_is_not_reconciled(account):
    assert run(account, BOTH[:3], BOTH_DEALS) is None
    assert half_results(BOTH[:3]) is None and demo_rows(account) == []


def test_without_deals_after_24_hours(account):
    assert run(account, BOTH, [], minutes=60 * 26).status == "unreconciled"
    assert demo_rows(account) == []


def test_the_confirmation_anxiety_goes_to_the_row(account):
    confirmed = Ev(1000001, "confirmed", at(-1), None, {"anxiety_level": 4, "justification": "news in 30 min"})
    run(account, [confirmed] + BOTH, BOTH_DEALS)
    (row,) = demo_rows(account)
    assert (row.anxiety_level, row.emotional_gate_override_reason) == (4, "news in 30 min")


def test_stop_out_closes_both_halves(account):
    """Revisión M4: un `stop_out` de las dos mitades son dos eventos, cada uno con su resultado; no se duplica."""
    stop_out = {"price": "7740.00", "profit": "-8.40", "commission": "0", "swap": "0"}
    events = [fill("A"), fill("B"), Ev(1000001, "stop_out", at(30), "A", stop_out),
              Ev(1000001, "stop_out", at(30), "B", stop_out)]
    halves = half_results(events)
    assert [(h.half, h.exit, h.profit) for h in halves] == [("A", Decimal("7740.00"), Decimal("-8.40")),
                                                           ("B", Decimal("7740.00"), Decimal("-8.40"))]


def test_a_close_without_its_half_is_never_spread_over_both(account):
    events = [fill("A"), fill("B"), Ev(1000001, "stop_out", at(30), None, {"price": "7740.00", "profit": "-16.80"})]
    assert half_results(events) is None                       # las dos siguen abiertas: nada que conciliar


# --- T50: juicio de una operación automática --------------------------------------------------------------------------


def reconciled_row(session):
    run(session, BOTH, BOTH_DEALS)
    (row,) = demo_rows(session)
    return row


def test_edit_the_lesson_of_an_automatic_operation_without_new_rows(account):
    row = reconciled_row(account)
    before = account.query(TacticalAudit).count()
    update_demo_auto_judgement(account, row.id, lesson_learned="Took the full target; B ran to 7640 as planned",
                               primary_emotion="Equanimity", emotions=["consistency"])
    assert account.query(TacticalAudit).count() == before
    edited = account.get(TacticalAudit, row.id)
    assert (edited.lesson_learned, edited.primary_emotion, edited.emotions) == (
        "Took the full target; B ran to 7640 as planned", "Equanimity", ["consistency"])
    assert float(edited.r_multiple) == 1.075                             # la ejecución no cambia


@pytest.mark.parametrize("fields", [dict(entry_price=1.0), dict(r_multiple=2.0), dict(g1_trend_15m=True)])
def test_execution_fields_are_written_only_by_reconciliation(account, fields):
    row = reconciled_row(account)
    with pytest.raises(ValueError, match="only judgement fields"):
        update_demo_auto_judgement(account, row.id, **fields)


def test_manual_rows_are_not_edited_here(account):
    account.add(TacticalAudit(id="manual-1", trade_id=US500, order_filled=True))
    account.commit()
    with pytest.raises(ValueError, match="not an automatic"):
        update_demo_auto_judgement(account, "manual-1", lesson_learned="x")


def test_the_judgement_screen(account, monkeypatch):
    row = reconciled_row(account)
    monkeypatch.setattr(cli, "get_active_engine", lambda: account.get_bind())
    with patch("InquirerPy.inquirer.select") as select, patch("InquirerPy.inquirer.text") as text, \
            patch("InquirerPy.inquirer.checkbox") as checkbox:
        select.return_value.execute.side_effect = [row.id, "Grounded Confidence"]
        text.return_value.execute.return_value = "Let the program manage it; no interference"
        checkbox.return_value.execute.return_value = ["consistency", "statistical thinking"]
        assert cli.flow_judge_automatic_operation() == row.id
    account.expire_all()
    edited = account.get(TacticalAudit, row.id)
    assert (edited.lesson_learned, edited.primary_emotion, edited.emotions) == (
        "Let the program manage it; no interference", "Grounded Confidence", ["consistency", "statistical thinking"])
    assert account.query(TacticalAudit).count() == 1


def test_the_judgement_screen_without_automatic_operations(account, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_active_engine", lambda: account.get_bind())
    assert cli.flow_judge_automatic_operation() is None
    assert "No automatic operations" in capsys.readouterr().out
