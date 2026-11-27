"""
tests/test_ea_scenarios.py — las órdenes de prueba del probador de estrategias (spec 003, T62 a T66): solo en la carpeta
del probador, nunca en la de una cuenta.
"""
import os
from datetime import datetime, timezone
from decimal import Decimal

from tests.fakes.fake_ea import FakeEA
from tools.ea_scenarios import results, write_t62, write_t63, write_t64, write_t65, write_t66, write_t76d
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
    assert (valid["account_login"], valid["stop"], valid["level_validation"], valid["expires_utc"],
            valid["protection_timeout_s"]) == ("53056544", "4003", "4143", "2026-10-29T01:00:00Z", "10")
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


def test_the_t63_order_replaces_the_previous_run(tmp_path):
    """T63: una sola orden válida, la que el programa coloca en el probador; la corrida anterior se borra."""
    write_t62(str(tmp_path), start=START, price=Decimal("4062"), login="53056544", kill_switch=True)
    assert write_t63(str(tmp_path), start=START, price=Decimal("4062"), login="53056544") == [
        "999000011 valid: buy 0.01 + 0.01, stop 4022, targets 4102 / 4162"]
    assert files_under(tmp_path) == ["BlastMaster/tester/instructions/999000011.txt"]
    order = channel_in(str(tmp_path)).read_message("instructions/999000011")
    assert (order["side"], order["volume_half"], order["stop"], order["tp_a"], order["tp_b"]) == (
        "buy", "0.01", "4022", "4102", "4162")


def test_the_t64_order_has_its_first_target_next_to_the_price(tmp_path):
    """T64: el primer objetivo a 0.10 del precio, para que la mitad A se cierre enseguida y se gestione la B."""
    write_t63(str(tmp_path), start=START, price=Decimal("4062"), login="53056544")
    assert write_t64(str(tmp_path), start=START, price=Decimal("4062"), login="53056544") == [
        "999000021 valid: buy 0.01 + 0.01, stop 4022, targets 4062.10 / 4162"]
    assert files_under(tmp_path) == ["BlastMaster/tester/instructions/999000021.txt"]
    order = channel_in(str(tmp_path)).read_message("instructions/999000021")
    assert (order["stop"], order["tp_a"], order["tp_b"]) == ("4022", "4062.10", "4162")


def test_the_t65_order_has_its_stop_at_six_and_a_quarter(tmp_path):
    """T65: una unidad de 6 desde la entrada de 4061.75, para que el precio llegue a una unidad antes que al stop."""
    assert write_t65(str(tmp_path), start=START, price=Decimal("4062"), login="53056544") == [
        "999000031 valid: buy 0.01 + 0.01, stop 4055.75, targets 4102 / 4162"]
    assert files_under(tmp_path) == ["BlastMaster/tester/instructions/999000031.txt"]


def test_the_t66_orders_put_the_rejection_first(tmp_path):
    """T66: el rechazo va primero (después, tres análisis con posiciones llegarían al máximo de exposición), y en una
    venta la validación queda abajo y la invalidación arriba."""
    assert write_t66(str(tmp_path), start=START, price=Decimal("4062"), login="53056544") == [
        "999000041 valid: buy 0.01 + 0.01, stop 4022, targets 4102 / 4162",
        "999000042 valid: buy 0.01 + 0.01, stop 4022, targets 4062.10 / 4162",
        "999000043 valid: sell 0.01 + 0.01, stop 4102, targets 4061.30 / 4061",
        "999000044 valid: sell 0.01 + 0.01, stop 4062.70, targets 4058 / 4050"]
    sell = channel_in(str(tmp_path)).read_message("instructions/999000044")
    assert (sell["side"], sell["level_validation"], sell["level_invalidation"]) == ("sell", "4050", "4062.70")
    assert write_t66(str(tmp_path), start=START, price=Decimal("4062"), login="53056544", breakeven_missed=True) == [
        "999000042 valid: buy 0.01 + 0.01, stop 4022, targets 4062.10 / 4162"]
    assert files_under(tmp_path) == ["BlastMaster/tester/instructions/999000042.txt"]


def test_the_t76d_plans_are_two_attempts_at_the_same_analysis(tmp_path):
    """T76d: dos planes con distinto número y el mismo `trade_id`; el programa los trata como un solo caso."""
    assert write_t76d(str(tmp_path), start=START, price=Decimal("4062"), login="53056544") == [
        "999000051 valid: buy 0.01 + 0.01, same analysis (tester-t76d-same-analysis)",
        "999000052 valid: buy 0.01 + 0.01, same analysis (tester-t76d-same-analysis)"]
    channel = channel_in(str(tmp_path))
    first, second = (channel.read_message(f"instructions/{n}") for n in (999000051, 999000052))
    assert first["trade_id"] == second["trade_id"] == "tester-t76d-same-analysis"
    assert first["plan_number"] != second["plan_number"]
