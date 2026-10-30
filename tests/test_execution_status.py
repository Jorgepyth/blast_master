"""
tests/test_execution_status.py — estado de cada análisis desde sus planes y eventos (spec 003, T30 a T32; RF-40 a RF-42;
plan.md §3.6).

T30: un test por cada estado de la tabla de RF-40. Ejemplo: la venta de US500 de plan.md §2.4, guardada a las
12:45:21 UTC.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, NamedTuple, Optional

import pytest

from config.execution import load_execution_config
from core.execution_status import (
    LABEL_1R_NOT_MOVED,
    LABEL_1R_SET,
    LABEL_BREAKEVEN_MISSED,
    LABEL_CLOSED_BREAKEVEN,
    LABEL_CLOSED_MANUAL,
    LABEL_CLOSED_PROTECTION,
    LABEL_CLOSED_STOP,
    LABEL_CLOSED_TARGET,
    LABEL_DAILY_CAP,
    LABEL_FILLED,
    LABEL_INCOMPLETE,
    LABEL_KILL_SWITCH,
    LABEL_MANUAL,
    LABEL_MISSING_PROTECTION,
    LABEL_SENT,
    LABEL_SET,
    LABEL_STOP_OUT,
    LABEL_UNRECONCILED,
    LABEL_WEEKLY_CAP,
    PlanRecord,
    analysis_state,
    brake_lines,
    program_offline,
)

UTC = timezone.utc
CFG = load_execution_config({})
SAVED = datetime(2026, 11, 2, 12, 45, 21, tzinfo=UTC)
TRADE = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"


class Ev(NamedTuple):
    plan_number: int
    kind: str
    at_utc: datetime
    half: Optional[str] = None
    payload: Mapping[str, Any] = {}


def plan(number=1000042, mode="auto", reason=None):
    return PlanRecord(plan_number=number, trade_id=TRADE, mode=mode, reason=reason, saved_utc=SAVED)


def t(seconds):
    return SAVED + timedelta(seconds=seconds)


def ev(kind, seconds, half=None, plan_number=1000042, **payload):
    return Ev(plan_number, kind, t(seconds), half, payload)


FILLED_BOTH = [ev("sent", 3), ev("placed", 5), ev("filled", 5, "A"), ev("filled", 5, "B")]


def state(events, plans=None, now=600, **kw):
    return analysis_state(plans or [plan()], events, now_utc=t(now), cfg=CFG, **kw)


# --- antes de enviar --------------------------------------------------------------------------------------------------

def test_awaiting_confirmation_with_minutes_left():
    result = state([], [plan(mode="confirm")], now=10 * 60 + 30)  # quedan 4 min 30 s: se redondea hacia arriba
    assert (result.label, result.exposed) == ("awaiting confirmation (5 min left)", False)


def test_awaiting_confirmation_after_a_retryable_reason():
    result = state([], [plan(mode="confirm"), plan(1000043, mode="confirm", reason="stale_data")], now=60)
    assert result.label == "awaiting confirmation (14 min left): last stale_data"


def test_auto_mode_waiting_to_send():
    assert state([], [plan(reason="spread_too_wide")], now=120).label == "awaiting send (13 min left): last spread_too_wide"


def test_confirmation_window_over():
    assert state([], [plan(mode="confirm")], now=15 * 60 + 1).label == "not sent: confirmation_expired"


@pytest.mark.parametrize("kind", ["confirmation_expired", "declined_by_operator"])
def test_closed_by_the_operator_or_the_window(kind):
    result = state([ev(kind, 30)], [plan(mode="confirm")], now=60)
    assert result.label == f"not sent: {kind}"


@pytest.mark.parametrize("reason", ["suggest_mode", "choppy", "level_already_touched", "max_exposure", "backdated"])
def test_not_sent_with_its_reason(reason):
    assert state([], [plan(mode="suggest", reason=reason)]).label == f"not sent: {reason}"


def test_retryable_reason_after_the_window():
    assert state([], [plan(reason="stale_data")], now=16 * 60).label == "not sent: stale_data"


# --- enviada ----------------------------------------------------------------------------------------------------------

def test_order_sent():
    result = state([ev("sent", 3)], now=30)
    assert (result.label, result.exposed) == (LABEL_SENT, True)


def test_order_sent_without_answer_expires():
    """60 s de edad máxima + 10 s del intervalo del estado: a los 74 s del envío, sin respuesta ni transacción."""
    result = state([ev("sent", 3)], now=3 + 71)
    assert (result.label, result.exposed) == ("not sent: instruction_expired", False)


def test_order_sent_without_event_but_with_a_deal_stays_sent():
    assert state([ev("sent", 3)], now=3 + 71, has_position_or_deal=True).label == LABEL_SENT


def test_order_set():
    result = state([ev("sent", 3), ev("placed", 5)])
    assert (result.label, result.exposed) == (LABEL_SET, True)


@pytest.mark.parametrize("reason", ["kill_switch", "instruction_expired", "not_demo_account"])
def test_program_refused(reason):
    assert state([ev("sent", 3), ev("not_placed", 4, reason=reason)]).label == f"not sent: {reason}"


def test_broker_rejected_both_halves():
    events = [ev("sent", 3), ev("rejected", 4, "A"), ev("rejected", 4, "B")]
    assert state(events).label == "not sent: broker_rejected"


def test_retry_after_the_rejection_waits_for_its_own_send():
    events = [ev("sent", 3), ev("rejected", 4, "A"), ev("rejected", 4, "B")]
    plans = [plan(), plan(1000043, reason=None)]
    assert state(events, plans, now=60).label.startswith("awaiting send")
    retried = state(events + [ev("sent", 70, plan_number=1000043)], plans, now=80)
    assert (retried.label, retried.plan_number) == (LABEL_SENT, 1000043)


# --- abierta ----------------------------------------------------------------------------------------------------------

def test_order_filled():
    result = state(FILLED_BOTH)
    assert (result.label, result.exposed, result.closed) == (LABEL_FILLED, True, False)


def test_first_target_and_stop_moved():
    events = FILLED_BOTH + [ev("first_target", 300, "A"), ev("sl_to_entry", 301, "B")]
    assert state(events).label == LABEL_1R_SET


def test_first_target_but_stop_not_moved():
    assert state(FILLED_BOTH + [ev("first_target", 300, "A")]).label == LABEL_1R_NOT_MOVED


def test_incomplete_one_half_only():
    events = [ev("sent", 3), ev("placed", 5), ev("filled", 5, "B"), ev("rejected", 5, "A")]
    result = state(events)
    assert (result.label, result.exposed) == (LABEL_INCOMPLETE, True)


def test_missing_protection():
    result = state(FILLED_BOTH, missing_protection=True)
    assert (result.label, result.exposed) == (LABEL_MISSING_PROTECTION, True)


def test_manual_intervention_needs_a_reason():
    events = FILLED_BOTH + [ev("manual_intervention", 200, "B", action="modify")]
    result = state(events)
    assert (result.label, result.needs_reason, result.exposed) == (LABEL_MANUAL, True, True)
    answered = state(events + [ev("manual_reason", 250, reason="moved the stop by mistake")])
    assert (answered.label, answered.needs_reason) == (LABEL_FILLED, False)


# --- cerrada ----------------------------------------------------------------------------------------------------------

def test_closed_target():
    events = FILLED_BOTH + [ev("first_target", 300, "A"), ev("sl_to_entry", 301, "B"), ev("final_target", 900, "B")]
    result = state(events, now=1000)
    assert (result.label, result.closed, result.exposed, result.closed_at_utc) == (LABEL_CLOSED_TARGET, True, False,
                                                                                  t(900))


def test_closed_target_without_partial():
    events = FILLED_BOTH + [ev("final_target", 900, "A"), ev("final_target", 900, "B")]
    assert state(events, now=1000).label == LABEL_CLOSED_TARGET


def test_closed_stop():
    events = FILLED_BOTH + [ev("stop", 400, "A"), ev("stop", 400, "B")]
    assert state(events, now=1000).label == LABEL_CLOSED_STOP


def test_closed_breakeven():
    events = FILLED_BOTH + [ev("first_target", 300, "A"), ev("sl_to_entry", 301, "B"), ev("stop", 700, "B")]
    assert state(events, now=1000).label == LABEL_CLOSED_BREAKEVEN


def test_breakeven_missed():
    events = FILLED_BOTH + [ev("first_target", 300, "A"), ev("breakeven_missed", 302, "B")]
    assert state(events, now=1000).label == LABEL_BREAKEVEN_MISSED


def test_stop_out_closes_every_half():
    result = state(FILLED_BOTH + [ev("stop_out", 500)], now=1000)
    assert (result.label, result.closed) == (LABEL_STOP_OUT, True)


def test_closed_by_hand_after_the_reason():
    events = FILLED_BOTH + [ev("manual_intervention", 500, action="close"), ev("manual_reason", 520, reason="news")]
    assert state(events, now=1000).label == LABEL_CLOSED_MANUAL


def test_protection_failed():
    events = [ev("sent", 3), ev("placed", 5), ev("filled", 5, "A"), ev("filled", 5, "B"),
              ev("protection_failed", 16, "A"), ev("protection_failed", 16, "B")]
    assert state(events, now=60).label == LABEL_CLOSED_PROTECTION


def test_unreconciled_after_24_hours():
    events = FILLED_BOTH + [ev("stop", 400, "A"), ev("stop", 400, "B")]
    assert state(events, now=400 + 24 * 3600 + 1, reconciled=False).label == LABEL_UNRECONCILED
    assert state(events, now=400 + 3600, reconciled=False).label == LABEL_CLOSED_STOP      # todavía dentro de las 24 h
    assert state(events, now=400 + 48 * 3600, reconciled=True).label == LABEL_CLOSED_STOP


# --- líneas aparte ----------------------------------------------------------------------------------------------------

def test_program_offline():
    assert program_offline(t(0), t(61), CFG)
    assert not program_offline(t(0), t(60), CFG)
    assert program_offline(None, t(0), CFG)


@pytest.mark.parametrize("kill, caps, lines", [
    (True, None, [LABEL_KILL_SWITCH]),
    (False, "daily_loss_cap", [LABEL_DAILY_CAP]),
    (True, "weekly_loss_cap", [LABEL_KILL_SWITCH, LABEL_WEEKLY_CAP]),
    (False, None, []),
])
def test_brake_lines(kill, caps, lines):
    assert brake_lines(kill_switch_on=kill, caps_reason=caps) == lines


def test_needs_a_plan():
    with pytest.raises(ValueError):
        analysis_state([], [], now_utc=t(0), cfg=CFG)
