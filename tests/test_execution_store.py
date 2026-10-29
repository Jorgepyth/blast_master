"""
tests/test_execution_store.py — planes, eventos y registro de control de la spec 003 (T18, T34; RF-53, RF-54; plan.md
§2.3).

T18: el registro de control global, solo agregando y con candado, en `tmp_path`.
"""
import json
import multiprocessing
import os
from datetime import datetime, timedelta, timezone

import pytest

from tools.execution_store import (
    CONTROL_KILL_SWITCH,
    CONTROL_STAGE2_TEST,
    CONTROL_WEEKLY_PAUSE_LIFTED,
    append_control,
    control_log_path,
    read_control_log,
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
