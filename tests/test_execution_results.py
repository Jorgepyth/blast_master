"""
tests/test_execution_results.py — resultado combinado y conciliación (spec 003, T33; RF-44, RF-45; plan.md §3.8).

Ejemplo: la venta de US500 de plan.md §2.4 a 7686.0, stop 7726.0 (unidad 40), primer objetivo 7646.0, precio de
validación 7640.0; 2.4 lotes, mitades de 1.2; contrato 1; balance usado 10 000.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple, Optional

import pytest

from config.execution import magic_for
from core.execution_results import (
    PENDING,
    RECONCILE_MISMATCH,
    RECONCILED,
    UNRECONCILED,
    HalfResult,
    combined_result,
    reconcile,
)

UTC = timezone.utc
CLOSED = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)
PLAN = 1000042


def half(name, entry, exit_, volume="1.2", commission="0", swap="0"):
    entry, exit_, volume = Decimal(entry), Decimal(exit_), Decimal(volume)
    return HalfResult(name, entry, exit_, volume, profit=(entry - exit_) * volume, commission=Decimal(commission),
                      swap=Decimal(swap), closed_at_utc=CLOSED)


def result(halves):
    return combined_result(halves, side="sell", planned_unit=Decimal("40"), planned_volume_total=Decimal("2.4"),
                           balance_used=Decimal("10000"))


def test_two_halves():
    """A en el primer objetivo (+40 × 1.2 = 48) y B en el precio de validación (+46 × 1.2 = 55.2): 103.2 / 96."""
    combined = result([half("A", "7686.0", "7646.0"), half("B", "7686.0", "7640.0")])
    assert combined.units == Decimal("1.075")
    assert (combined.net_money, combined.pct_balance) == (Decimal("103.2"), Decimal("1.032"))


def test_one_half_alone_at_its_first_target_is_half_a_unit():
    assert result([half("A", "7686.0", "7646.0")]).units == Decimal("0.5")


def test_slippage_enters_through_the_real_prices():
    """Llenadas a 7685.0 (1 punto peor en una venta): A sale a 7645.0 (+40) y B a 7640.0 (+45): 102 / 96."""
    combined = result([half("A", "7685.0", "7645.0"), half("B", "7685.0", "7640.0")])
    assert combined.units == Decimal("1.0625")


def test_stop_and_costs():
    combined = result([half("A", "7686.0", "7726.0", commission="-1.2"), half("B", "7686.0", "7726.0",
                                                                               commission="-1.2", swap="-0.5")])
    assert combined.units == Decimal("-1")
    assert combined.net_money == Decimal("-98.9")                      # −96 − 2.4 − 0.5


def test_buy_sign():
    halves = [HalfResult("A", Decimal("100"), Decimal("110"), Decimal("1"), profit=Decimal("10"),
                         commission=Decimal("0"), swap=Decimal("0"), closed_at_utc=CLOSED)]
    assert combined_result(halves, side="buy", planned_unit=Decimal("10"), planned_volume_total=Decimal("2"),
                           balance_used=Decimal("1000")).units == Decimal("0.5")


@pytest.mark.parametrize("kw", [dict(side="long"), dict(planned_unit=Decimal("0"))])
def test_bad_inputs(kw):
    args = dict(side="sell", planned_unit=Decimal("40"), planned_volume_total=Decimal("2.4"),
                balance_used=Decimal("10000"))
    args.update(kw)
    with pytest.raises(ValueError):
        combined_result([half("A", "7686.0", "7646.0")], **args)


# --- conciliación -----------------------------------------------------------------------------------------------------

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


def deals_for(name, entry, exit_, volume="1.2", in_commission="-1.8", out_commission="-1.8", swap="0",
             out_magic=None):
    """`out_magic`: el magic de la transacción de salida, si es distinto del de entrada (un cierre a mano en la
    terminal deja magic=0 ahí, 2026-12-04)."""
    magic = magic_for(PLAN, name)
    entry, exit_, volume = Decimal(entry), Decimal(exit_), Decimal(volume)
    position = 1 if name == "A" else 2
    return [Deal(1 if name == "A" else 2, "in", magic, volume, entry, commission=Decimal(in_commission),
                position_id=position),
            Deal(3 if name == "A" else 4, "out", magic if out_magic is None else out_magic, volume, exit_,
                profit=(entry - exit_) * volume, commission=Decimal(out_commission), swap=Decimal(swap),
                position_id=position)]


HALVES = [half("A", "7686.0", "7646.0", commission="-3.6"), half("B", "7686.0", "7640.0", commission="-3.6")]
DEALS = deals_for("A", "7686.0", "7646.0") + deals_for("B", "7686.0", "7640.0")


def rec(halves, deals, hours_after_close=1):
    return reconcile(PLAN, halves, deals, now_utc=CLOSED + timedelta(hours=hours_after_close), unreconciled_after_h=24)


def test_reconciled():
    assert rec(HALVES, DEALS).status == RECONCILED


def test_a_commission_difference_is_flagged():
    deals = deals_for("A", "7686.0", "7646.0", out_commission="-2.04") + deals_for("B", "7686.0", "7640.0")
    result_ = rec(HALVES, deals)
    assert result_.status == RECONCILE_MISMATCH
    assert result_.differences == ("half A commission: events -3.6, account -3.84",)


def test_exit_price_difference_is_flagged():
    deals = deals_for("A", "7686.0", "7646.0") + deals_for("B", "7686.0", "7641.0")
    differences = rec(HALVES, deals).differences
    assert any(d.startswith("half B exit") for d in differences) and any(d.startswith("half B profit")
                                                                         for d in differences)


def test_partial_closes_are_averaged():
    magic = magic_for(PLAN, "B")
    deals = deals_for("A", "7686.0", "7646.0") + [
        Deal(2, "in", magic, Decimal("1.2"), Decimal("7686.0"), commission=Decimal("-1.8")),
        Deal(5, "out", magic, Decimal("0.6"), Decimal("7642.0"), profit=Decimal("26.4"), commission=Decimal("-0.9")),
        Deal(6, "out", magic, Decimal("0.6"), Decimal("7638.0"), profit=Decimal("28.8"), commission=Decimal("-0.9"))]
    assert rec(HALVES, deals).status == RECONCILED


def test_no_deals_yet_is_pending_then_unreconciled_after_24_hours():
    assert rec(HALVES, DEALS[:2], hours_after_close=23).status == PENDING
    assert rec(HALVES, DEALS[:2], hours_after_close=25).status == UNRECONCILED


def test_deals_of_other_plans_do_not_count():
    other = [d._replace(magic=magic_for(1000043, "A")) for d in DEALS]
    assert rec(HALVES, other, hours_after_close=25).status == UNRECONCILED


def test_a_half_closed_by_hand_in_the_terminal_still_reconciles():
    """2026-12-04: hallazgo real sobre BTCUSD (plan 2000012) — una mitad cerrada a mano en la terminal deja su
    transacción de salida con magic=0 (no el de la mitad), así que buscarla solo por magic la deja 'missing' para
    siempre (unreconciled). Se reconoce por compartir la posición (position_id) con la transacción de entrada."""
    deals = deals_for("A", "7686.0", "7646.0") + deals_for("B", "7686.0", "7640.0", out_magic=0)
    assert rec(HALVES, deals).status == RECONCILED


def test_a_zero_magic_close_of_a_different_position_does_not_count():
    """El magic=0 de un cierre a mano no se usa como comodín: solo cuenta si además compartió la posición de la
    entrada de esa mitad."""
    deals = deals_for("A", "7686.0", "7646.0") + [
        Deal(2, "in", magic_for(PLAN, "B"), Decimal("1.2"), Decimal("7686.0"), commission=Decimal("-1.8"),
             position_id=2),
        Deal(9, "out", 0, Decimal("1.2"), Decimal("7640.0"), profit=Decimal("55.2"), commission=Decimal("-1.8"),
            position_id=999)]
    assert rec(HALVES, deals, hours_after_close=25).status == UNRECONCILED


def test_deals_without_position_id_still_work_as_before():
    """Compatibilidad: un `Deal` sin `position_id` (el valor por defecto, `None`) se comporta como antes de este
    hallazgo — se concilia solo por magic."""
    deals = [d._replace(position_id=None) for d in DEALS]
    assert rec(HALVES, deals).status == RECONCILED
