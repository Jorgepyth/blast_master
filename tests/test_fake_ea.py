"""
tests/test_fake_ea.py — el programa automático falso (spec 003, T19; NFR-2) contra el canal real de blast_master.

Ida y vuelta: blast_master escribe la orden, el programa la atiende y blast_master lee `placed` y `filled`. Además, las
órdenes que el programa no coloca y los pedidos.
"""
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Mapping, NamedTuple

import pytest

from config.execution import load_execution_config
from tests.fakes.fake_ea import IGNORE, REJECT, FakeEA, Script, candles_from
from tools.execution_channel import Deal, FileChannel, Instruction
from tools.execution_reconcile import half_results

UTC = timezone.utc
CFG = load_execution_config({})


class Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


def instruction(plan=1000042, **change):
    fields = dict(plan_number=plan, trade_id="4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11", account_login="1234544",
                  symbol="US500", side="sell", volume_half=Decimal("0.1"), stop=Decimal("7726.00"),
                  tp_a=Decimal("7646.00"), tp_b=Decimal("7640.00"), level_validation=Decimal("7640.00"),
                  level_invalidation=Decimal("7726.00"), anchor_utc=at("2026-11-02 12:34:25"),
                  saved_utc=at("2026-11-02 12:45:21"), risk_pct=Decimal("1.0"), balance_used=Decimal("10000.00"),
                  caps_checked_utc=at("2026-11-02 12:45:23"), spread_max_price=Decimal("1.0"),
                  spread_max_pct_of_risk=Decimal("10"), max_exposed_analyses=3, risk_cap_tolerance=Decimal("0.05"),
                  commission_per_lot=Decimal("0"), contract_size=Decimal("1"), volume_min=Decimal("0.1"),
                  volume_step=Decimal("0.1"), protection_timeout_s=10)
    fields.update(change)
    return Instruction(**fields)


@pytest.fixture
def setup(tmp_path):
    clock = Clock(at("2026-11-02 12:45:20"))
    ea = FakeEA(str(tmp_path), clock=clock)
    ea.write_status()
    return FileChannel(str(tmp_path)), ea, clock


def kinds(channel):
    return [(e.kind, e.plan_number, e.half, e.fields.get("reason")) for e in channel.read_events().events]


def test_order_placed_filled_round_trip(setup, tmp_path):
    channel, ea, clock = setup
    assert channel.read_status().balance == Decimal("10000.00")
    clock.now = at("2026-11-02 12:45:24")
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    clock.advance(1)
    assert ea.process_instructions() == [1000042]
    events = channel.read_events().events
    assert [(e.kind, e.plan_number, e.half) for e in events] == [
        ("placed", 1000042, None), ("filled", 1000042, "A"), ("filled", 1000042, "B")]
    filled_a = events[1].fields
    assert (filled_a["price"], filled_a["volume"], filled_a["deal_reason"]) == ("7686.00", "0.1", "expert")
    assert events[1].fields["ticket"] != events[2].fields["ticket"]
    assert not (tmp_path / "instructions" / "1000042.txt").exists()
    assert (tmp_path / "processing" / "1000042.txt").exists()          # la marca de procesada


def test_buy_fills_at_the_ask_and_scripted_slippage(setup):
    channel, ea, clock = setup
    ea.scripts[1000043] = Script(fill_price=Decimal("7686.80"))
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    channel.write_instruction(instruction(1000043, side="buy", stop=Decimal("7640"), tp_a=Decimal("7726"),
                                          tp_b=Decimal("7726")), written_utc=clock(), cfg=CFG)
    ea.process_instructions()
    prices = {(e.plan_number, e.half): e.fields["price"] for e in channel.read_events().events if e.kind == "filled"}
    assert prices == {(1000042, "A"): "7686.00", (1000042, "B"): "7686.00", (1000043, "A"): "7686.80",
                      (1000043, "B"): "7686.80"}


class Stored(NamedTuple):
    """Un evento como lo guarda la ingesta, para `half_results`."""
    kind: str
    half: str
    at_utc: datetime
    payload: Mapping[str, Any]


def test_a_partial_fill_keeps_what_was_filled(setup):
    """RF-32 (T66): el probador no llena una parte; el programa simulado sí, con los nombres del real. La ingesta y el
    resultado usan el volumen llenado."""
    channel, ea, clock = setup
    ea.scripts[1000042] = Script(fill_volume=Decimal("0.06"))
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    ea.process_instructions()
    fills = [e for e in channel.read_events().events if e.kind == "filled"]
    assert [(e.half, e.fields["volume"], e.fields["requested_volume"]) for e in fills] == [
        ("A", "0.06", "0.1"), ("B", "0.06", "0.1")]
    stored = [Stored("filled", e.half, clock(), e.fields) for e in fills]
    closes = [Stored("final_target", h, clock(), {"price": "7640.00", "profit": "2.76"}) for h in ("A", "B")]
    assert [h.volume for h in half_results(stored + closes)] == [Decimal("0.06"), Decimal("0.06")]


def test_broker_rejects_both_halves(setup):
    channel, ea, clock = setup
    ea.scripts[1000042] = Script(outcome=REJECT, reject_reason="TRADE_RETCODE_NO_MONEY")
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    assert ea.process_instructions() == []
    assert kinds(channel) == [("rejected", 1000042, "A", "TRADE_RETCODE_NO_MONEY"),
                              ("rejected", 1000042, "B", "TRADE_RETCODE_NO_MONEY")]


def test_program_offline_leaves_the_order(setup, tmp_path):
    channel, ea, clock = setup
    ea.scripts[1000042] = Script(outcome=IGNORE)
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    ea.process_instructions()
    assert kinds(channel) == [] and (tmp_path / "instructions" / "1000042.txt").exists()


def test_expired_order_is_not_placed(setup):
    channel, ea, clock = setup
    channel.write_instruction(instruction(), written_utc=at("2026-11-02 12:45:24"), cfg=CFG)
    clock.now = at("2026-11-02 12:46:24")                               # vence a las 12:46:24
    ea.process_instructions()
    assert kinds(channel) == [("not_placed", 1000042, None, "instruction_expired")]


def test_kill_switch_blocks_a_written_order(setup):
    channel, ea, clock = setup
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    channel.set_kill_switch(True, at_utc=clock(), by="cli")
    ea.process_instructions()
    assert kinds(channel) == [("not_placed", 1000042, None, "kill_switch")]


def test_already_processed_and_other_account(setup):
    channel, ea, clock = setup
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    ea.process_instructions()
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)            # la misma orden otra vez
    channel.write_instruction(instruction(1000044, account_login="999"), written_utc=clock(), cfg=CFG)
    ea.process_instructions()
    assert kinds(channel)[3:] == [("not_placed", 1000042, None, "already_processed"),
                                  ("not_placed", 1000044, None, "not_demo_account")]


def test_unreadable_order_is_refused_with_its_code(setup, tmp_path):
    channel, ea, clock = setup
    channel.write_instruction(instruction(), written_utc=clock(), cfg=CFG)
    path = tmp_path / "instructions" / "1000042.txt"
    path.write_bytes(path.read_bytes().replace(b"volume_half=0.1", b"volume_half=9.9"))
    ea.process_instructions()
    assert kinds(channel) == [("not_placed", 1000042, None, "bad_checksum")]


def test_requests_through_the_fake(setup):
    channel, ea, clock = setup
    ea.candles["US500"] = candles_from([("2026-11-02T12:34:00Z", "7690.1", "7691", "7689.5", "7690.8"),
                                        ("2026-11-02T12:35:00Z", "7690.8", "7692.25", "7690", "7692"),
                                        ("2026-11-02T12:50:00Z", "7692", "7693", "7691", "7692.5")])
    ea.deals = [Deal(ticket=1, time=at("2026-11-02 10:00:00"), type="balance", profit=Decimal("10000"))]
    candles = channel.request_candles("US500", at("2026-11-02 12:34:00"), at("2026-11-02 12:45:20"), timeout_s=5,
                                      clock=clock, sleep=ea.as_sleep(clock.advance))
    assert [c.time for c in candles] == [at("2026-11-02 12:34:00"), at("2026-11-02 12:35:00")]
    deals = channel.request_deals(at("2026-11-02 06:00:00"), timeout_s=5, clock=clock, sleep=ea.as_sleep(clock.advance))
    assert deals == ea.deals


def test_partial_event_line_waits(setup):
    channel, ea, clock = setup
    ea.emit("placed", plan=1000042)
    ea.emit("filled", plan=1000042, half="A", complete=False)
    read = channel.read_events()
    assert [e.kind for e in read.events] == ["placed"] and read.pending == 1


def test_status_overrides_and_missing_keys(setup):
    channel, ea, clock = setup
    ea.write_status(account_trade_mode="real", US500__bid=None)
    status = channel.read_status()
    assert status.account_trade_mode == "real" and status.symbols["US500"].bid is None
