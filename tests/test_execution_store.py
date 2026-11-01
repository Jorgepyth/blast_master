"""
tests/test_execution_store.py — planes, eventos y registro de control de la spec 003 (T18, T34; RF-53, RF-54; plan.md
§2.3).

T18: el registro de control global, solo agregando y con candado, en `tmp_path`.
T34: planes y eventos de dos DBs de cuenta en `tmp_path`, y la suma entre cuentas.
"""
import json
import multiprocessing
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from config.execution import load_execution_config
from tools.database import init_db
from tools.execution_store import (
    CONTROL_KILL_SWITCH,
    CONTROL_STAGE2_TEST,
    CONTROL_WEEKLY_PAUSE_LIFTED,
    append_control,
    closed_trades,
    control_log_path,
    exposed_analyses,
    insert_event,
    insert_plan,
    plan_record,
    read_accounts,
    read_control_log,
    sent_plan_numbers,
)

# plan.md §2.3
PLAN_LINES = [
    {"at": "2026-11-05T09:12:00", "kind": "weekly_pause_lifted", "reason": "Revisé las 4 pérdidas: noticias de la Fed",
     "valid_until": "2026-11-09T00:00:00"},
    {"at": "2026-11-05T09:20:00", "kind": "kill_switch", "state": "on", "by": "cli"},
    {"at": "2026-11-06T10:00:00", "kind": "stage2_test", "name": "mt5_restart_with_open_trade",
     "notes": "B movió el stop al volver"},
]


def write_plan_example(data_dir):
    append_control(CONTROL_WEEKLY_PAUSE_LIFTED, at=datetime(2026, 11, 5, 9, 12), data_dir=data_dir,
                   reason="Revisé las 4 pérdidas: noticias de la Fed", valid_until=datetime(2026, 11, 9))
    append_control(CONTROL_KILL_SWITCH, at=datetime(2026, 11, 5, 9, 20), data_dir=data_dir, state="on", by="cli")
    append_control(CONTROL_STAGE2_TEST, at=datetime(2026, 11, 6, 10, 0), data_dir=data_dir,
                   name="mt5_restart_with_open_trade", notes="B movió el stop al volver")


def test_writes_the_plan_example(tmp_path):
    write_plan_example(str(tmp_path))
    path = tmp_path / "execution" / "control_log.jsonl"
    assert control_log_path(str(tmp_path)) == str(path)
    assert [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] == PLAN_LINES
    assert read_control_log(str(tmp_path)) == PLAN_LINES


def test_kill_switch_on_then_off_is_two_lines(tmp_path):
    append_control(CONTROL_KILL_SWITCH, at=datetime(2026, 11, 5, 9, 20), data_dir=str(tmp_path), state="on", by="cli")
    append_control(CONTROL_KILL_SWITCH, at=datetime(2026, 11, 5, 10, 0), data_dir=str(tmp_path), state="off",
                   by="menu")
    assert [(e["state"], e["by"]) for e in read_control_log(str(tmp_path))] == [("on", "cli"), ("off", "menu")]


def test_only_appends(tmp_path):
    write_plan_example(str(tmp_path))
    before = (tmp_path / "execution" / "control_log.jsonl").read_text(encoding="utf-8")
    append_control(CONTROL_KILL_SWITCH, at=datetime(2026, 11, 6, 11, 0), data_dir=str(tmp_path), state="off",
                   by="cli")
    after = (tmp_path / "execution" / "control_log.jsonl").read_text(encoding="utf-8")
    assert after.startswith(before) and after.count("\n") == 4


def test_a_cut_line_stays_alone_and_is_skipped(tmp_path):
    path = tmp_path / "execution" / "control_log.jsonl"
    path.parent.mkdir()
    path.write_text('{"at": "2026-11-05T09:20:00", "kind": "kill_switch", "sta', encoding="utf-8")
    assert read_control_log(str(tmp_path)) == []                       # todavía sin terminar
    append_control(CONTROL_KILL_SWITCH, at=datetime(2026, 11, 5, 9, 21), data_dir=str(tmp_path), state="on", by="cli")
    assert read_control_log(str(tmp_path)) == [{"at": "2026-11-05T09:21:00", "kind": "kill_switch", "state": "on",
                                                "by": "cli"}]


def test_unknown_kinds_and_lines_are_skipped(tmp_path):
    path = tmp_path / "execution" / "control_log.jsonl"
    path.parent.mkdir()
    path.write_text('[1, 2]\n{"kind": "other"}\n\n{"at": "2026-11-05T09:20:00", "kind": "kill_switch"}\n',
                    encoding="utf-8")
    assert read_control_log(str(tmp_path)) == [{"at": "2026-11-05T09:20:00", "kind": "kill_switch"}]


def test_no_log_yet(tmp_path):
    assert read_control_log(str(tmp_path)) == []


@pytest.mark.parametrize("kind, at, fields, match", [
    ("other", datetime(2026, 11, 5, 9, 20), {}, "kind"),
    (CONTROL_KILL_SWITCH, datetime(2026, 11, 5, 9, 20, tzinfo=timezone.utc), {}, "without a zone"),
    (CONTROL_WEEKLY_PAUSE_LIFTED, datetime(2026, 11, 5, 9, 20),
     {"valid_until": datetime(2026, 11, 9, tzinfo=timezone(timedelta(hours=-6)))}, "valid_until"),
])
def test_refuses_bad_entries(tmp_path, kind, at, fields, match):
    with pytest.raises(ValueError, match=match):
        append_control(kind, at=at, data_dir=str(tmp_path), **fields)
    assert not (tmp_path / "execution").exists()


def _append_many(data_dir, worker, count):
    for n in range(count):
        append_control(CONTROL_STAGE2_TEST, at=datetime(2026, 11, 6, 10, 0), data_dir=data_dir, name=f"w{worker}",
                       notes="x" * 2000 + str(n))


def test_concurrent_writers_never_mix_lines(tmp_path):
    """El candado: cuatro procesos agregando a la vez dejan 4 × 25 líneas enteras."""
    ctx = multiprocessing.get_context("fork")
    workers = [ctx.Process(target=_append_many, args=(str(tmp_path), w, 25)) for w in range(4)]
    for p in workers:
        p.start()
    for p in workers:
        p.join(30)
        assert p.exitcode == 0
    entries = read_control_log(str(tmp_path))
    assert len(entries) == 100
    assert sorted(e["name"] for e in entries) == sorted(f"w{w}" for w in range(4) for _ in range(25))
    assert len((tmp_path / "execution" / "control_log.jsonl").read_text(encoding="utf-8").splitlines()) == 100


# --- T34: planes y eventos de cada cuenta -----------------------------------------------------------------------------

CFG = load_execution_config({})
UTC = timezone.utc
XAU = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"
US500 = "c01c9e93-1111-2222-3333-444444444444"
SAVED_GT = datetime(2026, 11, 2, 6, 45, 21)                  # 12:45:21 UTC


def account_db(tmp_path, filename):
    engine = init_db(f"sqlite:///{tmp_path / filename}")
    return engine


def plan_columns(trade_id, **change):
    columns = dict(trade_id=trade_id, kind="on_save", mode="auto", created_at=SAVED_GT, anchor_at=SAVED_GT,
                   saved_at=SAVED_GT, symbol="US500", direction="sell", entry_ref=Decimal("7686.0"),
                   stop=Decimal("7726.0"), tp_a=Decimal("7646.0"), tp_b=Decimal("7640.0"), unit=Decimal("40"),
                   volume_total=Decimal("2.4"), volume_half=Decimal("1.2"), balance_used=Decimal("10000"),
                   risk_pct=Decimal("1.0"), commission_per_lot=Decimal("0"), spread_at_calc=Decimal("0.5"),
                   reason=None, caps_snapshot="{}", shadow_limit_entry=Decimal("7692.56"))
    columns.update(change)
    return columns


def at_utc(seconds):
    return datetime(2026, 11, 2, 12, 45, 21, tzinfo=UTC) + timedelta(seconds=seconds)


def test_plan_numbers_follow_the_account(tmp_path):
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session:
        first = insert_plan(session, account_key="001", **plan_columns(US500))
        second = insert_plan(session, account_key="001", **plan_columns(US500, kind="retry"))
        assert (first.id, first.plan_number, second.plan_number) == (1, 1000001, 1000002)


def test_plans_are_append_only(tmp_path):
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session:
        insert_plan(session, account_key="001", **plan_columns(US500))
    con = sqlite3.connect(tmp_path / "flight_account_000_us500.db")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        con.execute("UPDATE order_plan SET reason = 'x'")
    con.close()


def test_plan_times_must_be_local_without_zone(tmp_path):
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session, pytest.raises(ValueError, match="Guatemala"):
        insert_plan(session, account_key="001", **plan_columns(US500, saved_at=SAVED_GT.replace(tzinfo=UTC)))


def test_events_are_not_repeated(tmp_path):
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session:
        plan = insert_plan(session, account_key="001", **plan_columns(US500))
        args = dict(plan_number=plan.plan_number, trade_id=US500, source="ea", kind="filled", at_utc=at_utc(5),
                    half="A", payload={"price": "7686.0", "volume": "1.2", "commission": "0"})
        assert insert_event(session, event_uid="ea-1", **args) is True
        assert insert_event(session, event_uid="ea-1", **args) is False
    rows = read_accounts({"001": "flight_account_000_us500.db"}, data_dir=str(tmp_path))["001"]
    (event,) = rows.events
    assert (event.kind, event.half, event.at_utc, event.payload["price"]) == ("filled", "A", at_utc(5), "7686.0")


def test_plan_record_converts_guatemala_to_utc(tmp_path):
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session:
        insert_plan(session, account_key="001", **plan_columns(US500))
    (row,) = read_accounts({"001": "flight_account_000_us500.db"}, data_dir=str(tmp_path))["001"].plans
    assert plan_record(row).saved_utc == datetime(2026, 11, 2, 12, 45, 21, tzinfo=UTC)


def two_accounts(tmp_path):
    """US500 (cuenta 001) con una operación abierta y oro (cuenta 000) con una cerrada en −96."""
    us = account_db(tmp_path, "flight_account_000_us500.db")
    xau = account_db(tmp_path, "flight_account_001_xauusd.db")
    with Session(us) as session:
        plan = insert_plan(session, account_key="001", **plan_columns(US500))
        for uid, kind, half, seconds in (("u1", "sent", None, 3), ("u2", "placed", None, 5), ("u3", "filled", "A", 5),
                                         ("u4", "filled", "B", 5)):
            insert_event(session, event_uid=uid, plan_number=plan.plan_number, trade_id=US500,
                         source="blast_master" if kind == "sent" else "ea", kind=kind, at_utc=at_utc(seconds),
                         half=half)
    with Session(xau) as session:
        plan = insert_plan(session, account_key="000", **plan_columns(XAU, symbol="XAUUSD"))
        events = [("x1", "sent", None, 3, {}), ("x2", "placed", None, 5, {}),
                  ("x3", "filled", "A", 5, {"commission": "-1.2"}), ("x4", "filled", "B", 5, {"commission": "-1.2"}),
                  ("x5", "stop", "A", 600, {"profit": "-48", "commission": "-1.2", "swap": "0"}),
                  ("x6", "stop", "B", 600, {"profit": "-48", "commission": "-1.2", "swap": "-0.4"})]
        for uid, kind, half, seconds, payload in events:
            insert_event(session, event_uid=uid, plan_number=plan.plan_number, trade_id=XAU, source="ea", kind=kind,
                         at_utc=at_utc(seconds), half=half, payload=payload)
    return {"000": "flight_account_001_xauusd.db", "001": "flight_account_000_us500.db"}


def test_reads_and_sums_two_accounts(tmp_path):
    accounts = two_accounts(tmp_path)
    rows = read_accounts(accounts, data_dir=str(tmp_path))
    assert [len(rows[k].plans) for k in ("000", "001")] == [1, 1]
    assert rows["000"].plans[0]["plan_number"] == 1 and rows["001"].plans[0]["plan_number"] == 1000001
    now = at_utc(900)
    assert exposed_analyses(rows, now_utc=now, cfg=CFG) == [("001", US500)]
    (trade,) = closed_trades(rows, now_utc=now, cfg=CFG)
    assert (trade.plan_number, trade.close_times_utc, trade.net) == (1, (at_utc(600),), Decimal("-101.2"))


def test_accounts_without_the_new_tables_or_files(tmp_path):
    con = sqlite3.connect(tmp_path / "flight_account_003_us100.db")      # una DB vieja, sin las tablas nuevas
    con.execute("CREATE TABLE unified_department (id TEXT)")
    con.close()
    rows = read_accounts({"003": "flight_account_003_us100.db", "002": "missing.db"}, data_dir=str(tmp_path))
    assert list(rows) == ["003"] and rows["003"].plans == [] and rows["003"].events == []


def test_reading_never_writes(tmp_path):
    accounts = two_accounts(tmp_path)
    before = {f: (tmp_path / f).read_bytes() for f in accounts.values()}
    read_accounts(accounts, data_dir=str(tmp_path))
    assert {f: (tmp_path / f).read_bytes() for f in accounts.values()} == before


def test_a_plan_with_program_events_counts_as_sent_for_the_purge(tmp_path):
    """Revisión M1: el bloqueo de la purga (RF-49) también ve un plan con eventos del programa sin `sent`."""
    engine = account_db(tmp_path, "flight_account_000_us500.db")
    with Session(engine) as session:
        first = insert_plan(session, account_key="001", **plan_columns(US500))
        second = insert_plan(session, account_key="001", **plan_columns(US500))
        insert_event(session, event_uid="ea-1", plan_number=second.plan_number, trade_id=US500, source="ea",
                     kind="filled", at_utc=at_utc(5), half="A")
        assert sent_plan_numbers(session, US500) == [second.plan_number]
        insert_event(session, event_uid="bm-1", plan_number=first.plan_number, trade_id=US500, source="blast_master",
                     kind="sent", at_utc=at_utc(3))
        assert sent_plan_numbers(session, US500) == [first.plan_number, second.plan_number]
