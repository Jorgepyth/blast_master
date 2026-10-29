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
    REASON_LOT_BELOW_MINIMUM,
    REASON_NO_LEVELS,
    SELL,
    DirectionCheck,
    Sizing,
    Targets,
    check_direction_and_levels,
    compute_size,
    compute_targets,
    direction_for,
    entry_price_for,
    round_down_to_multiple,
    round_to_tick,
    shadow_limit_entry,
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


# --- T10: tamaño --------------------------------------------------------------------------------------------------

GOLD = dict(contract_size=Decimal("100"), commission_per_lot=Decimal("7"), min_volume=Decimal("0.01"),
            volume_step=Decimal("0.01"))
INDEX = dict(contract_size=Decimal("1"), commission_per_lot=Decimal("0"), min_volume=Decimal("0.1"),
             volume_step=Decimal("0.1"))


def test_plan_example_gold_wide_stop_is_below_the_minimum():
    """plan.md §3.1: unidad 50.12, riesgo por lote 50.12 × 100 + 7 = 5019; 100 / 5019 = 0.0199 → 0.00 →
    lot_below_minimum (el mínimo de blast_master es 0.02)."""
    sizing = compute_size(Decimal("4040.12"), Decimal("3990.00"), balance=Decimal("10000"), risk_pct=Decimal("1.0"),
                          **GOLD)
    assert sizing.risk_money == Decimal("100")
    assert sizing.risk_per_lot == Decimal("5019")
    assert sizing.volume_total == Decimal("0")
    assert sizing.reason == REASON_LOT_BELOW_MINIMUM


def test_plan_example_gold_tight_stop():
    """plan.md §3.1: unidad 20.12, riesgo por lote 2019; 100 / 2019 = 0.0495 → 0.04, mitades de 0.02."""
    sizing = compute_size(Decimal("4040.12"), Decimal("4020.00"), balance=Decimal("10000"), risk_pct=Decimal("1.0"),
                          **GOLD)
    assert sizing == Sizing(volume_total=Decimal("0.04"), volume_half=Decimal("0.02"), risk_per_lot=Decimal("2019"),
                            risk_money=Decimal("100"), reason=None)


def test_exact_multiple_is_kept_without_float_error():
    """0.06 lotes con paso de 0.02 se quedan en 0.06: con coma flotante, 0.06 / 0.02 da 2.9999… y bajaría a 0.04."""
    assert round_down_to_multiple(Decimal("0.06"), Decimal("0.02")) == Decimal("0.06")
    assert round_down_to_multiple(0.06, 0.02) == Decimal("0.06")
    sizing = compute_size(Decimal("4010"), Decimal("4000"), balance=Decimal("6000"), risk_pct=Decimal("1.0"),
                          contract_size=Decimal("100"), commission_per_lot=Decimal("0"), min_volume=Decimal("0.01"),
                          volume_step=Decimal("0.01"))
    assert (sizing.volume_total, sizing.volume_half) == (Decimal("0.06"), Decimal("0.03"))


def test_never_rounds_up():
    assert round_down_to_multiple(Decimal("0.0399"), Decimal("0.02")) == Decimal("0.02")


def test_index_sell():
    """US500, venta en 7686.0 con stop 7726 (unidad 40), contrato 1, sin comisión: 100 / 40 = 2.5 → múltiplo de 0.2 →
    2.4, mitades de 1.2."""
    sizing = compute_size(Decimal("7686.0"), Decimal("7726"), balance=Decimal("10000"), risk_pct=Decimal("1.0"), **INDEX)
    assert (sizing.volume_total, sizing.volume_half, sizing.reason) == (Decimal("2.4"), Decimal("1.2"), None)


def test_index_small_balance_is_below_the_minimum():
    sizing = compute_size(Decimal("7686.0"), Decimal("7726"), balance=Decimal("100"), risk_pct=Decimal("1.0"), **INDEX)
    assert sizing.reason == REASON_LOT_BELOW_MINIMUM


def test_stricter_risk_halves_the_size():
    sizing = compute_size(Decimal("4040.12"), Decimal("4020.00"), balance=Decimal("20000"), risk_pct=Decimal("0.5"),
                          **GOLD)
    assert sizing.volume_total == Decimal("0.04")


@pytest.mark.parametrize("overrides, match", [
    (dict(risk_pct=Decimal("1.5")), "1%"),
    (dict(risk_pct=Decimal("0")), "risk"),
    (dict(commission_per_lot=None), "commission"),
    (dict(commission_per_lot=Decimal("-1")), "commission"),
    (dict(balance=Decimal("0")), "balance"),
])
def test_size_refuses_bad_inputs(overrides, match):
    args = dict(balance=Decimal("10000"), risk_pct=Decimal("1.0"), **GOLD)
    args.update(overrides)
    with pytest.raises(ValueError, match=match):
        compute_size(Decimal("4040.12"), Decimal("4020.00"), **args)


# --- T11: entrada de la orden límite en paralelo ----------------------------------------------------------------------

@pytest.fixture
def structural_rr(monkeypatch):
    monkeypatch.setenv("STRUCTURAL_TARGET_RR", "2.2")


def test_spec_example_buy(structural_rr):
    """tasks.md T11: US500 al guardar en 7739.70, validación 7770, invalidación 7680. Entrada estructural
    (7770 + 2.2 × 7680) / 3.2 = 7708.125; mitad de camino (7739.70 + 7708.125) / 2 = 7723.9125 → tick 0.01 → 7723.91."""
    assert shadow_limit_entry(Decimal("7739.70"), 7770, 7680, tick_size=Decimal("0.01")) == Decimal("7723.91")


def test_sell_lands_between_the_price_and_the_structural_entry(structural_rr):
    """Venta de US500 al guardar en 7686.0, validación 7640, invalidación 7726: estructural 7699.125, mitad de camino
    7692.5625 → 7692.56, por encima del precio (una venta límite se llena si el precio sube)."""
    assert shadow_limit_entry(Decimal("7686.0"), 7640, 7726, tick_size=Decimal("0.01")) == Decimal("7692.56")


def test_uses_the_configured_structural_rr(monkeypatch):
    """La entrada estructural es la de `core.math_engine.calculate_structural_entry`, con su `STRUCTURAL_TARGET_RR`:
    con 1.0 es el punto medio entre los niveles (7725), y la entrada límite (7739.70 + 7725) / 2 = 7732.35."""
    monkeypatch.setenv("STRUCTURAL_TARGET_RR", "1.0")
    assert shadow_limit_entry(Decimal("7739.70"), 7770, 7680, tick_size=Decimal("0.01")) == Decimal("7732.35")


def test_accepts_floats_and_strings(structural_rr):
    assert shadow_limit_entry(7739.70, "7770", 7680.0, tick_size="0.01") == Decimal("7723.91")


@pytest.mark.parametrize("price, tick, expected", [
    (Decimal("7723.9125"), Decimal("0.01"), Decimal("7723.91")),
    (Decimal("7723.915"), Decimal("0.01"), Decimal("7723.92")),     # la mitad exacta sube
    (Decimal("4040.123"), Decimal("0.01"), Decimal("4040.12")),
    (Decimal("7723.9125"), Decimal("0.25"), Decimal("7724.00")),    # tick que no es potencia de 10
    (Decimal("108513.4"), Decimal("1"), Decimal("108513")),
])
def test_round_to_tick(price, tick, expected):
    assert round_to_tick(price, tick) == expected


@pytest.mark.parametrize("tick", [Decimal("0"), Decimal("-0.01")])
def test_tick_size_must_be_positive(structural_rr, tick):
    with pytest.raises(ValueError, match="tick"):
        shadow_limit_entry(Decimal("7739.70"), 7770, 7680, tick_size=tick)
