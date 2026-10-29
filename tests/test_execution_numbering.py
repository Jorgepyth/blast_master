"""
tests/test_execution_numbering.py — número de plan y número mágico de las posiciones (spec 003, T7; RF-35; plan.md
§2.5).

`plan_number` = índice de la cuenta × 1 000 000 + `id` del plan en su DB; número mágico = `MAGIC_BASE` + plan × 10 +
mitad (1 = A, 2 = B). Una posición es propia si su número mágico está entre `MAGIC_BASE` y `MAGIC_BASE + 10^10`.
"""
import pytest

from config.execution import (
    MAGIC_BASE,
    ExecutionConfigError,
    account_key_of,
    decode_magic,
    is_own_magic,
    magic_for,
    plan_number_for,
)


def test_plan_example():
    assert plan_number_for("001", 42) == 1000042
    assert magic_for(1000042, "A") == 300310000421
    assert magic_for(1000042, "B") == 300310000422
    assert decode_magic(300310000421) == (1000042, "A")
    assert decode_magic(300310000422) == (1000042, "B")
    assert account_key_of(1000042) == "001"


@pytest.mark.parametrize("account_key, local_id, expected", [
    ("000", 1, 1),
    ("000", 999999, 999999),
    ("003", 7, 3000007),
    ("999", 999999, 999999999),
])
def test_plan_number_for(account_key, local_id, expected):
    assert plan_number_for(account_key, local_id) == expected
    assert account_key_of(expected) == account_key


@pytest.mark.parametrize("account_key, local_id", [
    ("001", 0),
    ("001", 1000000),
    ("1000", 1),
    ("abc", 1),
    ("-01", 1),
    ("", 1),
])
def test_plan_number_out_of_range(account_key, local_id):
    with pytest.raises(ExecutionConfigError):
        plan_number_for(account_key, local_id)


def test_half_must_be_a_or_b():
    with pytest.raises(ExecutionConfigError, match="half"):
        magic_for(1000042, "C")


@pytest.mark.parametrize("plan_number", [0, 1000000000])
def test_magic_for_rejects_plan_numbers_out_of_range(plan_number):
    with pytest.raises(ExecutionConfigError):
        magic_for(plan_number, "A")


def test_own_range_edges():
    assert not is_own_magic(MAGIC_BASE - 1)
    assert is_own_magic(MAGIC_BASE)
    assert is_own_magic(MAGIC_BASE + 10 ** 10 - 1)
    assert not is_own_magic(MAGIC_BASE + 10 ** 10)
    assert not is_own_magic(0)


def test_largest_plan_fits_in_the_own_range():
    biggest = magic_for(plan_number_for("999", 999999), "B")
    assert is_own_magic(biggest)
    assert decode_magic(biggest) == (999999999, "B")


@pytest.mark.parametrize("magic", [
    MAGIC_BASE,                 # mitad 0
    MAGIC_BASE + 10000420 + 3,  # mitad 3
    MAGIC_BASE - 1,             # fuera del rango
    MAGIC_BASE + 10 ** 10,      # fuera del rango
])
def test_decode_rejects_foreign_or_malformed_numbers(magic):
    with pytest.raises(ExecutionConfigError):
        decode_magic(magic)


@pytest.mark.parametrize("account_key, local_id, half", [("000", 1, "A"), ("002", 123456, "B"), ("010", 5, "A")])
def test_round_trip(account_key, local_id, half):
    plan = plan_number_for(account_key, local_id)
    assert decode_magic(magic_for(plan, half)) == (plan, half)
