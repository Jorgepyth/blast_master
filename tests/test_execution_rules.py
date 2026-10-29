"""
tests/test_execution_rules.py — reglas puras al enviar (spec 003, T20 a T29; plan.md §3.2 a §3.5).

T20: el toque de un nivel con velas de 1 minuto y la cobertura del intervalo (RF-6, plan §3.2). Ejemplo: la venta de
US500 de plan.md §2.4, validación 7640 e invalidación 7726, ancla 12:34:25 UTC, envío 12:45:24 UTC.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple

import pytest

from core.execution_rules import (
    BUY,
    REASON_LEVEL_ALREADY_TOUCHED,
    REASON_STALE_DATA,
    REASON_TOUCH_UNKNOWN,
    SELL,
    data_age_check,
    level_touch_reason,
)

UTC = timezone.utc


class Bar(NamedTuple):
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


ANCHOR = at("2026-11-02 12:34:25")
NOW = at("2026-11-02 12:45:24")


def bars(start="2026-11-02 12:34:00", end="2026-11-02 12:45:00", high="7700", low="7680", skip=(), special=None):
    """Una vela por minuto entre `start` y `end`, con el mismo máximo y mínimo; `skip` son minutos sin vela y `special`
    cambia el máximo o el mínimo de alguno."""
    out, minute = [], at(start)
    special = special or {}
    while minute <= at(end):
        text = minute.strftime("%H:%M")
        if text not in skip:
            h, l = special.get(text, (high, low))
            out.append(Bar(minute, Decimal(l), Decimal(h), Decimal(l), Decimal(l)))
        minute += timedelta(minutes=1)
    return out


def sell(candles, **kw):
    return level_touch_reason(SELL, Decimal("7640"), Decimal("7726"), ANCHOR, NOW, candles, **kw)


def buy(candles, **kw):
    """La compra de US500: validación 7770, invalidación 7680 (plan §3.1 y T9)."""
    return level_touch_reason(BUY, Decimal("7770"), Decimal("7680"), ANCHOR, NOW, candles, **kw)


def test_no_touch_full_coverage():
    assert sell(bars()) is None
    assert buy(bars(low="7690")) is None


@pytest.mark.parametrize("special", [
    {"12:40": ("7700", "7640")},       # venta: el mínimo llega a la validación
    {"12:40": ("7726", "7680")},       # venta: el máximo llega a la invalidación
    {"12:44": ("7726.5", "7690")},     # y la pasa
])
def test_touch_in_a_sell(special):
    assert sell(bars(special=special)) == REASON_LEVEL_ALREADY_TOUCHED


@pytest.mark.parametrize("special", [
    {"12:40": ("7770", "7690")},       # compra: el máximo llega a la validación
    {"12:40": ("7700", "7680")},       # compra: el mínimo llega a la invalidación
])
def test_touch_in_a_buy(special):
    assert buy(bars(low="7690", special=special)) == REASON_LEVEL_ALREADY_TOUCHED


def test_the_candle_that_contains_the_anchor_counts():
    """La vela de 12:34 abre antes del ancla (12:34:25) pero la contiene: su toque cuenta, por las dudas."""
    assert sell(bars(special={"12:34": ("7700", "7639")})) == REASON_LEVEL_ALREADY_TOUCHED


def test_candles_outside_the_window_do_not_count():
    early = bars(start="2026-11-02 12:30:00", special={"12:33": ("7700", "7600")})       # antes de la vela del ancla
    assert sell(early) is None


def test_one_missing_minute_is_tolerated():
    assert sell(bars(skip=("12:40",))) is None


def test_hole_of_two_minutes_during_open_market():
    assert sell(bars(skip=("12:40", "12:41"))) == REASON_TOUCH_UNKNOWN


def test_hole_while_the_market_is_closed_is_fine():
    closed = {at("2026-11-02 12:40:00"), at("2026-11-02 12:41:00"), at("2026-11-02 12:42:00")}
    assert sell(bars(skip=("12:40", "12:41", "12:42")), is_open=lambda m: m not in closed) is None


def test_a_touch_wins_over_missing_coverage():
    assert sell(bars(skip=("12:38", "12:39"), special={"12:42": ("7700", "7600")})) == REASON_LEVEL_ALREADY_TOUCHED


@pytest.mark.parametrize("start, end, expected", [
    ("2026-11-02 12:35:00", "2026-11-02 12:45:00", None),                  # primera vela a 35 s del ancla
    ("2026-11-02 12:36:00", "2026-11-02 12:45:00", REASON_TOUCH_UNKNOWN),  # a 1 min 35 s: faltan 12:34 y 12:35
    ("2026-11-02 12:34:00", "2026-11-02 12:43:00", None),                  # última vela a 2 min 24 s de ahora
    ("2026-11-02 12:34:00", "2026-11-02 12:42:00", REASON_TOUCH_UNKNOWN),  # a 3 min 24 s
    ("2026-11-02 12:34:00", "2026-11-02 12:44:00", None),                  # sin la vela del minuto que se forma
])
def test_coverage_at_both_ends(start, end, expected):
    assert sell(bars(start=start, end=end)) == expected


def test_no_candles_at_all():
    assert sell([]) == REASON_TOUCH_UNKNOWN


def test_late_start_while_closed_is_fine():
    """Ancla en la pausa diaria: el mercado abre a las 12:40; las velas empiezan ahí."""
    assert sell(bars(start="2026-11-02 12:40:00"), is_open=lambda m: m >= at("2026-11-02 12:40:00")) is None


@pytest.mark.parametrize("candles", [[], bars()])
def test_direction_must_be_buy_or_sell(candles):
    with pytest.raises(ValueError, match="direction"):
        level_touch_reason("long", Decimal("7640"), Decimal("7726"), ANCHOR, NOW, candles)


# --- T21: edad de los datos y relojes ---------------------------------------------------------------------------------

WRITTEN = at("2026-11-02 12:45:20")


def age(now_offset_s, windows_offset_s=0.0, written=WRITTEN):
    now = WRITTEN + timedelta(seconds=now_offset_s)
    return data_age_check(written, now, now - timedelta(seconds=windows_offset_s), max_age_s=60, max_skew_s=5)


@pytest.mark.parametrize("now_offset, windows_offset, reason, age_s, skew_s", [
    (10, 0.3, None, 10, 0.3),                         # todo en orden
    (60, 0, None, 60, 0),                             # 60 s justos todavía sirven
    (61, 0, REASON_STALE_DATA, 61, 0),                # plan §3.3: 61 s
    (-5, 0, None, -5, 0),
    (-6, 0, REASON_STALE_DATA, -6, 0),                # plan §3.3: −6 s, estado del futuro
    (10, 6, REASON_STALE_DATA, 10, 6),                # plan §3.3: desfase de 6 s
    (10, -6, REASON_STALE_DATA, 10, -6),
    (10, 5, None, 10, 5),
])
def test_data_age_and_clock_skew(now_offset, windows_offset, reason, age_s, skew_s):
    result = age(now_offset, windows_offset)
    assert (result.reason, result.age_s, result.skew_s) == (reason, age_s, skew_s)


def test_missing_times_are_stale():
    now = WRITTEN + timedelta(seconds=10)
    assert data_age_check(None, now, now, max_age_s=60, max_skew_s=5).reason == REASON_STALE_DATA
    assert data_age_check(WRITTEN, now, None, max_age_s=60, max_skew_s=5).reason == REASON_STALE_DATA


def test_limits_come_from_the_config():
    now = WRITTEN + timedelta(seconds=30)
    assert data_age_check(WRITTEN, now, now, max_age_s=20, max_skew_s=5).reason == REASON_STALE_DATA
