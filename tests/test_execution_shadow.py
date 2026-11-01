"""
tests/test_execution_shadow.py — registros en paralelo (spec 003, T53 a T55; RF-50 a RF-52).

T53: la orden límite en paralelo con velas de prueba. Compra de ejemplo: entrada límite 100, stop 90, precio de
validación 130 (unidad 10, primer objetivo 110); velas de 1 hora desde el guardado a las 12:00.
"""
from datetime import datetime, timedelta
from typing import NamedTuple

import pytest

from tools.execution_shadow import (
    CANCELLED_TARGET,
    EXPIRED,
    FILLED,
    OPEN,
    PENDING,
    manage,
    simulate_limit,
)

START = datetime(2026, 11, 2, 12, 0)


class B(NamedTuple):
    time: datetime
    end: datetime
    high: float
    low: float


def path(*hl, start=START, step_h=1):
    return [B(start + timedelta(hours=i * step_h), start + timedelta(hours=(i + 1) * step_h), h, l)
            for i, (h, l) in enumerate(hl)]


def buy(bars, expiry_h=4.0):
    return simulate_limit("buy", 100.0, 90.0, 130.0, bars, start=START, expiry_h=expiry_h)


def test_filled_then_first_target_then_validation():
    """Baja a 100 (llena), sube a 110 (la A sale a +1) y a 130 (la B a +3): 0.5 + 1.5 = +2.0."""
    result = buy(path((105, 100), (111, 104), (131, 112)))
    assert (result.status, result.R) == (FILLED, 2.0)
    assert (result.fill_time, result.exit_time) == (START, START + timedelta(hours=2))


def test_half_b_back_to_entry():
    result = buy(path((105, 100), (111, 104), (108, 99)))
    assert (result.status, result.R) == (FILLED, 0.5)


def test_stopped_out():
    assert buy(path((105, 100), (101, 89))).R == -1.0


def test_fill_and_stop_in_the_same_candle():
    assert (buy(path((105, 88))).status, buy(path((105, 88))).R) == (FILLED, -1.0)


def test_cancelled_when_the_target_comes_first():
    assert buy(path((120, 104), (131, 110), (105, 95))).status == CANCELLED_TARGET


def test_target_and_fill_in_the_same_candle_counts_as_cancelled():
    assert buy(path((131, 99))).status == CANCELLED_TARGET


def test_expires_after_4_hours_without_fill():
    bars = path((105, 101), (106, 102), (107, 103), (106, 102), (104, 99), (111, 104), (131, 112))
    assert buy(bars, expiry_h=4.0).status == EXPIRED
    without_expiry = buy(bars, expiry_h=None)                          # la versión sin vencimiento se llena a las 4 h
    assert (without_expiry.status, without_expiry.R, without_expiry.fill_time) == (FILLED, 2.0,
                                                                                  START + timedelta(hours=4))


def test_pending_when_the_bank_does_not_cover_the_expiry_yet():
    assert buy(path((105, 101), (106, 102))).status == PENDING


def test_open_when_filled_but_unresolved():
    assert buy(path((105, 100), (108, 99.5))).status == OPEN


def test_candles_before_the_save_do_not_count():
    early = path((105, 99), start=START - timedelta(hours=1))           # tocó 100 antes de guardar
    assert buy(early + path((105, 101))).status == PENDING


def test_sell_is_the_mirror():
    """Venta de US500: entrada límite 7692.56, stop 7726, validación 7640 (unidad 33.44, primer objetivo 7659.12)."""
    bars = path((7693.0, 7680.0), (7690.0, 7659.0), (7660.0, 7639.0))
    result = simulate_limit("sell", 7692.56, 7726.0, 7640.0, bars, start=START, expiry_h=4.0)
    assert result.status == FILLED and result.R == pytest.approx(0.5 + 0.5 * 52.56 / 33.44)


def test_first_target_beyond_validation_exits_everything_at_validation():
    """Unidad 10 y validación a +5: el objetivo llega antes que la unidad, sale todo a +0.5."""
    assert manage(100.0, 90.0, 105.0, [(106.0, 101.0)]) == (0.5, 0)


def test_direction_must_be_buy_or_sell():
    with pytest.raises(ValueError, match="direction"):
        simulate_limit("long", 100.0, 90.0, 130.0, [], start=START, expiry_h=4.0)
