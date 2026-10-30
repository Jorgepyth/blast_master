"""
tests/test_execution_reconcile.py — eventos del programa a `order_event`, conciliación y Tactical Audit (spec 003, T40,
T49, T50; RF-37, RF-43 a RF-47).

T40: eventos de dos cuentas del diario y una ingesta repetida, con el programa falso en `tmp_path`.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from tests.fakes.fake_ea import FakeEA
from tools.database import init_db
from tools.execution_channel import FileChannel
from tools.execution_reconcile import ingest_events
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


def test_unreadable_lines_are_reported(setup, tmp_path):
    ea, channel, data, _ = setup
    folder = tmp_path / "channel" / "events"
    folder.mkdir(parents=True)
    (folder / "20261102.log").write_text("at=bad|uid=x|kind=filled\n", encoding="ascii")
    result = ingest_events(channel, ACCOUNTS, data_dir=str(data))
    assert result.inserted == 0 and "bad_line" in result.problems[0]
