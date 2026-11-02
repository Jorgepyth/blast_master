"""
tests/test_ea_scenarios.py — las órdenes de prueba del probador de estrategias (spec 003, T62): solo en la carpeta del
probador, nunca en la de una cuenta.
"""
import os
from datetime import datetime, timezone
from decimal import Decimal

from tests.fakes.fake_ea import FakeEA
from tools.ea_scenarios import results, write_t62
from tools.ea_scenarios import tester_channel as channel_in  # pytest no lo toma por un test
from tools.execution_channel import FileChannel

START = datetime(2026, 10, 28, 1, 0, tzinfo=timezone.utc)


def files_under(root):
    return sorted(os.path.relpath(os.path.join(d, f), root) for d, _, fs in os.walk(root) for f in fs)


def test_writes_the_four_orders_only_in_the_tester_folder(tmp_path):
    lines = write_t62(str(tmp_path), start=START, price=Decimal("4043"), login="53056544")
    assert lines == ["999000001 valid", "999000002 expired", "999000003 already processed", "999000004 other account"]
    assert files_under(tmp_path) == [
        "BlastMaster/tester/instructions/999000001.txt", "BlastMaster/tester/instructions/999000002.txt",
        "BlastMaster/tester/instructions/999000003.txt", "BlastMaster/tester/instructions/999000004.txt",
        "BlastMaster/tester/processing/999000003.txt"]
    channel = channel_in(str(tmp_path))
    valid, expired = channel.read_message("instructions/999000001"), channel.read_message("instructions/999000002")
    assert (valid["account_login"], valid["stop"], valid["level_validation"], valid["expires_utc"]) == (
        "53056544", "4003", "4143", "2026-10-29T01:00:00Z")
    assert expired["expires_utc"] == "2026-10-27T01:01:00Z"
    assert channel.read_message("instructions/999000004")["account_login"] == "12345678"


def test_the_kill_switch_run_clears_the_previous_one(tmp_path):
    write_t62(str(tmp_path), start=START, price=Decimal("4043"), login="53056544")
    FakeEA(channel_in(str(tmp_path)).root, clock=lambda: START).emit("not_placed", plan=999000002,
                                                                         reason="instruction_expired")
    write_t62(str(tmp_path), start=START, price=Decimal("4043"), login="53056544", kill_switch=True)
    assert files_under(tmp_path) == ["BlastMaster/tester/instructions/999000005.txt",
                                     "BlastMaster/tester/kill_switch.flag"]


def test_results_lists_the_events_of_the_program(tmp_path):
    write_t62(str(tmp_path), start=START, price=Decimal("4043"), login="53056544")
    ea = FakeEA(channel_in(str(tmp_path)).root, clock=lambda: START)
    ea.emit("not_placed", plan=999000002, reason="instruction_expired", detail="expired at 2026-10-27T01:01:00Z")
    ea.emit("not_placed", plan=999000001, reason="placement_disabled")
    assert results(str(tmp_path)) == ["999000001 not_placed placement_disabled",
                                      "999000002 not_placed instruction_expired expired at 2026-10-27T01:01:00Z"]


def test_an_account_folder_is_never_used(tmp_path):
    assert channel_in(str(tmp_path)).root.endswith(os.path.join("BlastMaster", "tester"))
    assert not FileChannel(channel_in(str(tmp_path)).root).kill_switch_on()
