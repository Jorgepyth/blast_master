"""
tools/trade_preview.py: el trade hipotético de las Reglas 1+2 y de mercado + Regla 2 (spec 003 §4). Funciones puras: las
velas son listas hechas a mano. Largo con S = 1500, EVP = 1600, SI = 1400: E = 1462.5, entrada de las Reglas 1+2 =
1481.25 (límite), riesgo 81.25, +1R en 1562.5.
"""
from datetime import datetime, timedelta

import pytest

from tools import trade_preview as tp

T0 = datetime(2026, 10, 20, 10, 5)
S, EVP, SI = 1500.0, 1600.0, 1400.0
ENTRY, RISK = 1481.25, 81.25


def _bars(*hl, step_min=1, start=T0):
    return [tp.Bar(start + timedelta(minutes=step_min * i), h, lo) for i, (h, lo) in enumerate(hl)]


def _sim(bars, mode=tp.MODE_RULES_12, direction=1, s=S, evp=EVP, si=SI, **kw):
    return tp.simulate(direction, s, evp, si, bars, T0, mode, **kw)


def test_rules_1_2_places_a_limit_at_the_midpoint_between_the_price_and_the_structural_entry():
    r = _sim(_bars((1510, 1470)))
    assert r["order_type"] == "limit" and r["entry"] == pytest.approx(ENTRY)
    assert r["risk"] == pytest.approx(RISK) and r["tp1"] == pytest.approx(ENTRY + RISK) and r["split"] is True


def test_filled_then_both_halves_reach_the_target_after_tp1():
    bars = _bars((1510, 1470),      # llena la límite
                 (1520, 1490),
                 (1565, 1500),      # +1R: mitad A
                 (1600, 1560))      # validación: mitad B
    r = _sim(bars)
    assert r["status"] == tp.STATUS_CLOSED and r["exit_kind"] == tp.EXIT_TP1_TARGET
    assert r["r"] == pytest.approx(0.5 + 0.5 * (EVP - ENTRY) / RISK)
    assert r["fill_time"] == bars[0].time and r["tp1_time"] == bars[2].time and r["exit_time"] == bars[3].time


def test_after_tp1_the_stop_of_half_b_is_the_entry_and_it_starts_on_the_next_candle():
    # La vela de +1R también baja a la entrada: no cuenta (el breakeven rige desde la vela siguiente)
    bars = _bars((1510, 1470), (1565, 1470), (1590, 1500), (1590, 1481))
    r = _sim(bars)
    assert r["exit_kind"] == tp.EXIT_TP1_BREAKEVEN and r["r"] == pytest.approx(0.5)
    assert r["exit_time"] == bars[3].time


def test_the_stop_wins_a_candle_that_touches_it_together_with_the_target():
    r = _sim(_bars((1510, 1470), (1620, 1390)))
    assert r["exit_kind"] == tp.EXIT_STOP and r["r"] == -1.0


def test_a_fill_candle_that_also_touches_the_stop_is_a_loss():
    r = _sim(_bars((1510, 1395)))
    assert r["status"] == tp.STATUS_CLOSED and r["r"] == -1.0 and r["fill_time"] == T0


def test_the_limit_is_cancelled_if_price_touches_the_target_first_or_in_the_same_candle():
    assert _sim(_bars((1610, 1495)))["status"] == tp.STATUS_CANCELLED
    assert _sim(_bars((1610, 1470)))["status"] == tp.STATUS_CANCELLED      # llena y toca la EVP en la misma vela


def test_the_limit_expires_after_4_hours_and_is_pending_before_that():
    bars = _bars(*[(1520, 1490)] * 6, step_min=60)                         # 6 h sin llegar a 1481.25
    assert _sim(bars)["status"] == tp.STATUS_EXPIRED
    assert _sim(bars, expiry_hours=None)["status"] == tp.STATUS_PENDING
    assert _sim(bars[:3])["status"] == tp.STATUS_PENDING                   # el banco no llega a las 4 h
    late = bars[:5] + [tp.Bar(bars[5].time, 1520, 1470)]                    # llenaría a las 5 h: ya venció
    assert _sim(late)["status"] == tp.STATUS_EXPIRED


def test_price_at_or_below_the_structural_entry_goes_to_market_in_rules_1_2():
    r = _sim(_bars((1470, 1440)), s=1450.0)
    assert r["order_type"] == "market" and r["entry"] == 1450.0 and r["fill_time"] == T0


def test_market_order_enters_at_the_price_and_recomputes_the_risk():
    bars = _bars((1510, 1495), (1560, 1500), (1600, 1520))                  # +1R = 1600 queda en la EVP: sin parcial
    r = _sim(bars, mode=tp.MODE_MARKET)
    assert r["order_type"] == "market" and r["entry"] == S and r["risk"] == pytest.approx(100.0)
    assert r["split"] is False and r["tp1"] is None
    assert r["exit_kind"] == tp.EXIT_TARGET and r["r"] == pytest.approx(1.0)


def test_market_order_with_partial_close_and_breakeven():
    r = _sim(_bars((1520, 1495), (1605, 1500)), mode=tp.MODE_MARKET, evp=1700.0)
    assert r["split"] is True and r["tp1"] == pytest.approx(1600.0)
    assert r["tp1_time"] is not None and r["status"] == tp.STATUS_OPEN and r["r_realized"] == 0.5


def test_not_sent_when_the_price_already_touched_a_level():
    assert _sim(_bars((1700, 1690)), s=1650.0)["status"] == tp.STATUS_NOT_SENT
    assert _sim(_bars((1390, 1380)), s=1395.0, mode=tp.MODE_MARKET)["status"] == tp.STATUS_NOT_SENT


def test_a_short_mirrors_the_long():
    # Espejo en torno a 1500: precio 1500, validación 1400, invalidación 1600. Entrada límite 1518.75.
    bars = _bars((1530, 1490), (1510, 1437.5), (1500, 1400))
    r = _sim(bars, direction=-1, evp=1400.0, si=1600.0)
    assert r["order_type"] == "limit" and r["entry"] == pytest.approx(1518.75)
    assert r["status"] == tp.STATUS_CLOSED and r["exit_kind"] == tp.EXIT_TP1_TARGET
    assert r["r"] == pytest.approx(0.5 + 0.5 * (1518.75 - 1400) / 81.25)
    assert r["tp1"] == pytest.approx(1518.75 - 81.25) and r["stop"] == 1600.0


def test_open_trade_without_milestones_and_missing_data():
    assert _sim(_bars((1510, 1470), (1520, 1490)))["status"] == tp.STATUS_OPEN
    assert _sim([])["status"] == tp.STATUS_NO_DATA
    assert tp.simulate(0, S, EVP, SI, _bars((1, 1)), T0, tp.MODE_MARKET)["status"] == tp.STATUS_NO_DATA


def test_serialize_turns_times_into_milliseconds_and_adds_the_sentence():
    r = _sim(_bars((1510, 1470), (1520, 1490), (1565, 1500), (1600, 1560)))
    out = tp.serialize(r, lambda d: int(d.timestamp()))
    assert out["fill_time"] == int(T0.timestamp()) and isinstance(out["exit_time"], int)
    assert out["text"] == "Mitad A en +1R y mitad B en la validación"
