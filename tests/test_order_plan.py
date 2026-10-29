"""
tests/test_order_plan.py — cálculo puro del plan de orden (spec 003, T8 a T11; RF-4, RF-5, RF-8 a RF-11, RF-50; plan.md
§3.1).

T8: dirección desde el edge manual y niveles respecto de la entrada. Ejemplos con niveles de análisis reales de US500:
una compra (validación 7770, invalidación 7680) y una venta (validación 7640, invalidación 7726).
"""
from decimal import Decimal

import pytest

from core.order_plan import (
    BUY,
    REASON_CHOPPY,
    REASON_LEVELS_CONTRADICT,
    REASON_NO_LEVELS,
    SELL,
    DirectionCheck,
    Targets,
    check_direction_and_levels,
    compute_targets,
    direction_for,
    entry_price_for,
)


# --- T8: dirección y niveles ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("bias, expected", [("Bullish", BUY), ("Bearish", SELL), ("Choppy / Neutral", None)])
def test_direction_for(bias, expected):
    assert direction_for(bias) == expected


@pytest.mark.parametrize("bias", [None, "", "Neutral", "bullish"])
def test_unknown_bias_is_an_error_not_choppy(bias):
    with pytest.raises(ValueError, match="market bias"):
        direction_for(bias)


def test_valid_buy():
    assert check_direction_and_levels("Bullish", 7770, 7680, Decimal("7739.70")) == DirectionCheck(BUY, None)


def test_valid_sell():
    assert check_direction_and_levels("Bearish", 7640, 7726, Decimal("7686.0")) == DirectionCheck(SELL, None)


def test_choppy_has_no_order_even_with_levels():
    assert check_direction_and_levels("Choppy / Neutral", 7770, 7680, Decimal("7739.70")) == DirectionCheck(
        None, REASON_CHOPPY)


@pytest.mark.parametrize("validation, invalidation", [(None, 7680), (7770, None), (None, None)])
def test_missing_level(validation, invalidation):
    assert check_direction_and_levels("Bullish", validation, invalidation, Decimal("7739.70")) == DirectionCheck(
        BUY, REASON_NO_LEVELS)


@pytest.mark.parametrize("bias, validation, invalidation, entry", [
    ("Bullish", 7700, 7680, Decimal("7739.70")),   # compra con el objetivo por debajo de la entrada
    ("Bullish", 7680, 7770, Decimal("7739.70")),   # niveles invertidos
    ("Bearish", 7700, 7726, Decimal("7686.0")),    # venta con el objetivo por encima de la entrada
    ("Bearish", 7640, 7660, Decimal("7686.0")),    # venta con el stop por debajo de la entrada
    ("Bullish", 7739.70, 7680, Decimal("7739.70")),  # objetivo igual a la entrada
])
def test_levels_contradict_direction(bias, validation, invalidation, entry):
    check = check_direction_and_levels(bias, validation, invalidation, entry)
    assert check.reason == REASON_LEVELS_CONTRADICT


@pytest.mark.parametrize("bias, validation, invalidation, entry", [
    ("Bullish", 7770, 7680, Decimal("7680")),   # compra con la entrada igual al stop: unidad de riesgo 0
    ("Bearish", 7640, 7726, Decimal("7726")),   # venta con la entrada igual al stop
])
def test_entry_equal_to_stop_contradicts(bias, validation, invalidation, entry):
    assert check_direction_and_levels(bias, validation, invalidation, entry).reason == REASON_LEVELS_CONTRADICT


def test_levels_accept_floats_strings_and_decimals_alike():
    a = check_direction_and_levels("Bullish", 7770.0, "7680", Decimal("7739.70"))
    b = check_direction_and_levels("Bullish", Decimal("7770"), 7680, "7739.70")
    assert a == b == DirectionCheck(BUY, None)


def test_entry_is_required():
    with pytest.raises(ValueError, match="entry"):
        check_direction_and_levels("Bullish", 7770, 7680, None)


# --- T9: entrada, unidad de riesgo y objetivos ----------------------------------------------------------------------

def test_entry_is_the_ask_for_a_buy_and_the_bid_for_a_sell():
    assert entry_price_for(BUY, bid="4039.90", ask="4040.12") == Decimal("4040.12")
    assert entry_price_for(SELL, bid="7686.0", ask="7686.5") == Decimal("7686.0")


@pytest.mark.parametrize("direction", [None, "long", ""])
def test_entry_needs_a_direction(direction):
    with pytest.raises(ValueError, match="direction"):
        entry_price_for(direction, bid="1", ask="2")


def test_plan_example_gold_buy_wide_stop():
    """plan.md §3.1: compra de oro al precio de compra 4040.12, stop 3990.00, objetivo 4120.00."""
    assert compute_targets(BUY, Decimal("4040.12"), Decimal("4120.00"), Decimal("3990.00")) == Targets(
        entry=Decimal("4040.12"), stop=Decimal("3990.00"), unit=Decimal("50.12"),
        tp_a=Decimal("4090.24"), tp_b=Decimal("4120.00"), partial=True)


def test_plan_example_gold_buy_tight_stop():
    targets = compute_targets(BUY, Decimal("4040.12"), Decimal("4120.00"), Decimal("4020.00"))
    assert (targets.unit, targets.tp_a, targets.tp_b, targets.partial) == (
        Decimal("20.12"), Decimal("4060.24"), Decimal("4120.00"), True)


def test_sell_targets_go_down():
    """Venta de US500 al precio de venta 7686.0, stop 7726, objetivo 7640: primer objetivo 7646."""
    assert compute_targets(SELL, Decimal("7686.0"), Decimal("7640"), Decimal("7726")) == Targets(
        entry=Decimal("7686.0"), stop=Decimal("7726"), unit=Decimal("40.0"),
        tp_a=Decimal("7646.0"), tp_b=Decimal("7640"), partial=True)


def test_first_target_beyond_validation_sends_both_halves_to_validation():
    """RF-9: compra de US500 en 7739.70, stop 7680, objetivo 7770. El primer objetivo sería 7799.40, más allá de 7770,
    así que las dos mitades van a 7770, sin cierre parcial."""
    targets = compute_targets(BUY, Decimal("7739.70"), Decimal("7770"), Decimal("7680"))
    assert (targets.unit, targets.tp_a, targets.tp_b, targets.partial) == (
        Decimal("59.70"), Decimal("7770"), Decimal("7770"), False)


def test_first_target_beyond_validation_in_a_sell():
    targets = compute_targets(SELL, Decimal("7686.0"), Decimal("7660"), Decimal("7726"))
    assert (targets.tp_a, targets.tp_b, targets.partial) == (Decimal("7660"), Decimal("7660"), False)


def test_first_target_exactly_at_validation_needs_no_partial():
    targets = compute_targets(BUY, Decimal("100"), Decimal("110"), Decimal("90"))
    assert (targets.tp_a, targets.tp_b, targets.partial) == (Decimal("110"), Decimal("110"), False)


def test_targets_refuse_levels_that_t8_rejects():
    with pytest.raises(ValueError, match="levels"):
        compute_targets(BUY, Decimal("7680"), Decimal("7770"), Decimal("7680"))
