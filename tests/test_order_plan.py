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
    check_direction_and_levels,
    direction_for,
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
