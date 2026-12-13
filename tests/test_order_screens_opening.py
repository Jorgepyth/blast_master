"""
tests/test_order_screens_opening.py — el panel de apertura por secciones (spec 003, sección O, U3; RF-40 a RF-42;
propuesta §6.1): los escenarios A, B y C, el texto de cada motivo de NOT SENT y lo técnico al pie. Verifican contenido y
orden, no el dibujo exacto.
"""
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

import cli.main as cli
from cli.order_screens import (
    KIND_CONFIG,
    KIND_FINAL,
    KIND_RETRY,
    KIND_RULE,
    KIND_YOURS,
    not_sent_text,
    opening_screen,
    render_text,
    technical_screen,
)
from core.execution_status import Alert
from tools.execution_engine import (
    SECTION_CLOSED,
    SECTION_NEEDS_YOU,
    SECTION_NOT_SENT,
    SECTION_OPEN,
    OpeningReport,
    PlanRow,
)

MANUAL = "manual intervention: reason needed"


def row(short, account, symbol, direction, plan, state, section, since, **kw):
    return PlanRow(account=account, symbol=symbol, direction=direction, trade_id=f"{short}-0000-4000-8000-0000000000",
                   plan_number=plan, state=state, section=section, urgent=section == SECTION_NEEDS_YOU,
                   since_gt=since, saved_gt=kw.pop("saved_gt", since), **kw)


def report(**kw):
    fields = dict(complete=True, account_login="53056544", checked_at_gt=datetime(2026, 12, 13, 7, 2),
                  status_age_s=3.0, day_pct=Decimal("-0.4"), week_pct=Decimal("-1.1"), daily_cap_pct=Decimal("3"),
                  weekly_cap_pct=Decimal("6"))
    fields.update(kw)
    return OpeningReport(**fields)


def screen(rep, width=160):
    renderable, drawn = opening_screen(rep, timeout_s=10, min_volumes={"XAUUSD": Decimal("0.01")})
    return " ".join(render_text(renderable, width=width).split()), drawn


def before(text, *parts):
    """Las partes aparecen en el texto, en ese orden."""
    positions = [text.index(p) for p in parts]
    return positions == sorted(positions)


def scenario_a():
    """La captura del usuario del 2026-12-13, reordenada (§6.1, escenario A)."""
    return report(offline=True, status_age_s=11520.0, day_pct=None, week_pct=None, rows=[
        row("a9bee595", "000", "XAUUSD", "buy", 20, MANUAL, SECTION_NEEDS_YOU, datetime(2026, 12, 11, 8, 14)),
        row("b4dc5caf", "001", "US500", "sell", 1000018, MANUAL, SECTION_NEEDS_YOU, datetime(2026, 12, 9, 7, 40)),
        row("b455bc82", "001", "US500", "sell", 1000023, "unreconciled", SECTION_NEEDS_YOU,
            datetime(2026, 12, 10, 13, 5)),
        row("c2d5d419", "002", "BTCUSD", "sell", 2000020, "order filled", SECTION_OPEN, datetime(2026, 12, 12, 9, 0),
            entry=Decimal("92410"), stop=Decimal("94050"), tp_a=Decimal("90770"), tp_b=Decimal("88100")),
        row("ec3272e6", "000", "XAUUSD", "buy", 23, "order filled", SECTION_OPEN, datetime(2026, 12, 12, 7, 0),
            entry=Decimal("4061.75"), stop=Decimal("4022.00"), tp_a=Decimal("4101.50"), tp_b=Decimal("4162.00"))],
        problems=[f"ea-20261201T1617{n:02d}Z-1: plan {998000000 + n} is not in account 998" for n in range(1, 56)])


def test_scenario_a_needs_you_first_oldest_first_and_technical_at_the_foot():
    text, drawn = screen(scenario_a())
    assert drawn
    assert "Orders · demo 53056544 · Sun 13-12 07:02 GT" in text
    assert "MT5 ● OFFLINE 3 h 12 min" in text and "Brakes ● off" in text
    assert "⚠ 3 need you ● 2 open ✕ 0 not sent ✓ 0 closed" in text
    assert "MetaTrader is offline with 2 open operations" in text
    assert before(text, "⚠ NEEDS YOU", "b4dc5caf · 1000018", "b455bc82 · 1000023", "a9bee595 · 20",
                  "● OPEN · last known", "000 XAUUSD ▲ BUY ec3272e6 · 23", "002 BTCUSD ▼ SELL c2d5d419 · 2000020")
    assert "closed, no match in account history (24 h)" in text and "touched by hand → reason needed" in text
    assert "09-12 07:40" in text and "4061.75 4022.00 4101.50 / 4162.00" in text
    assert "NOT SENT" not in text and "CLOSED" not in text                 # las secciones vacías no se dibujan
    assert "technical notice" not in text and "998" not in text           # los 55 avisos de prueba 998…: ocultos (U8)


def test_other_notices_are_grouped_at_the_foot_and_the_test_plans_are_left_out():
    rep = scenario_a()
    rep.problems += [f"ea-20261212T0900{n:02d}Z-1: plan {5000000 + n} is not in account 005" for n in range(1, 3)]
    text, _ = screen(rep)
    assert "2 technical notices: plan 005… is not in account 005 (2)." in text and cli_technical_hint() in text
    assert "5000001" not in text and "998" not in text                     # el detalle, solo con --technical


def test_the_quiet_line_does_not_count_the_test_plans():
    rep = report(rows=[], problems=["ea-x-1: plan 998000001 is not in account 998"])
    text, drawn = screen(rep)
    assert not drawn and "technical notice" not in text


def cli_technical_hint():
    return "Details: python cli/main.py orders status --technical"


def scenario_b():
    """§6.1, escenario B: nada urgente, con operaciones y planes recientes."""
    return report(rows=[
        row("c2d5d419", "002", "BTCUSD", "sell", 2000020, "1R reached & new SL set", SECTION_OPEN,
            datetime(2026, 12, 13, 6, 30), entry=Decimal("92410"), stop=Decimal("94050"), tp_a=Decimal("90770"),
            tp_b=Decimal("88100"), b_stop_at_entry=True, closed_profit={"A": Decimal("98.40")}),
        row("ec3272e6", "000", "XAUUSD", "buy", 23, "order filled", SECTION_OPEN, datetime(2026, 12, 13, 6, 10),
            entry=Decimal("4061.75"), stop=Decimal("4022.00"), tp_a=Decimal("4101.50"), tp_b=Decimal("4162.00")),
        row("77aa21b0", "003", "USTEC", None, 3000031, "not sent: choppy", SECTION_NOT_SENT,
            datetime(2026, 12, 13, 6, 40), reason="choppy"),
        row("3f0b91c2", "000", "XAUUSD", "sell", 26, "not sent: lot_below_minimum", SECTION_NOT_SENT,
            datetime(2026, 12, 13, 6, 58), reason="lot_below_minimum",
            detail="196.0000 USD at risk, 11000.00 USD per lot"),
        row("5e1c0a77", "001", "US500", "buy", 1000024, "not sent: spread_too_wide", SECTION_NOT_SENT,
            datetime(2026, 12, 13, 7, 5), reason="spread_too_wide", detail="spread 0.62, limit 0.50"),
        row("1b2c3d4e", "000", "XAUUSD", "buy", 22, "closed: target", SECTION_CLOSED, datetime(2026, 12, 13, 5, 0),
            closed_profit={"A": Decimal("79.50"), "B": Decimal("200.50")})])


def test_scenario_b_sections_in_order_with_the_reasons_in_words():
    text, drawn = screen(scenario_b())
    assert drawn and "MT5 ● online 3 s" in text and "Day −0.4% of −3% Week −1.1% of −6%" in text
    assert "⚠ 0 need you ● 2 open ✕ 3 not sent ✓ 1 closed" in text
    assert "NEEDS YOU" not in text and "last known" not in text
    assert before(text, "● OPEN", "000 XAUUSD", "002 BTCUSD", "✕ NOT SENT · last 24 h", "5e1c0a77", "3f0b91c2",
                  "77aa21b0", "✓ CLOSED · reconciling", "1b2c3d4e")           # por regla, al final de NOT SENT
    assert "TP1 hit · B at entry 92410.00 92410.00 — / 88100.00" in text   # el stop de B ya está en la entrada
    assert "Spread too wide: 0.62, cap 0.50" in text
    assert "Lot below minimum: the risk buys 0.018 lots, needs 0.02 (2 × 0.01)" in text
    assert "No order by rule: choppy" in text
    assert "A +79.50 · B +200.50 = +280.00 USD" in text
    assert "spread_too_wide" not in text and "technical notice" not in text


def test_scenario_c_is_one_line_without_enter():
    text, drawn = screen(report())
    assert not drawn
    assert text == "Orders: nothing open or pending · MT5 ● online 3 s · brakes ● off"


def test_scenario_c_offline_without_operations_stays_one_line():
    text, drawn = screen(report(offline=True, status_age_s=7200.0, problems=["status: unreadable file"]))
    assert not drawn and "MT5 ● OFFLINE 2 h 0 min" in text and "1 technical notice" in text


def test_brakes_and_alerts_go_to_needs_you():
    alert = Alert("missing_sl_tp", 23, "ec3272e6-0000-4000-8000-0000000000", "half A (ticket 1) has no stop",
                  "the program closes the position if it is not protected within PROTECTION_TIMEOUT_S (RF-29)")
    rep = report(brakes=["kill switch on"], alerts=[alert], rows=[
        row("ec3272e6", "000", "XAUUSD", "buy", 23, "missing SL/TP", SECTION_NEEDS_YOU, datetime(2026, 12, 13, 6, 0),
            alerts=("missing_sl_tp",))])
    text, _ = screen(rep)
    assert "⚠ 2 need you" in text and "Brakes ● kill switch on" in text
    assert before(text, "⚠ NEEDS YOU", "! kill switch on", "ec3272e6 · 23",
                  "no stop or target on the server: half A (ticket 1) has no stop", "→ the program closes")


@pytest.mark.parametrize("reason, detail, expected, kind", [
    ("stale_data", "status age 11520 s, clock skew 0 s", "MetaTrader data too old: 3 h 12 min (limit 60 s)",
     KIND_RETRY),
    ("spread_too_wide", "spread 0.62, limit 0.50", "Spread too wide: 0.62, cap 0.50", KIND_RETRY),
    ("broker_rejected", "TRADE_RETCODE_REJECT", "Rejected by the broker: TRADE_RETCODE_REJECT", KIND_RETRY),
    ("market_closed", None, "Market closed", KIND_FINAL),
    ("lot_below_minimum", "196.0000 USD at risk, 11000.00 USD per lot",
     "Lot below minimum: the risk buys 0.018 lots, needs 0.02 (2 × 0.01)", KIND_FINAL),
    ("max_exposure", "000/a, 001/b, 002/c", "Already 3 analyses open", KIND_FINAL),
    ("daily_loss_cap", "day -3.10%, week -4.00%", "Daily loss cap reached: −3.1%", KIND_FINAL),
    ("weekly_loss_cap", "day -1.00%, week -6.20%", "Weekly loss cap reached: −6.2%", KIND_FINAL),
    ("kill_switch", None, "Kill switch on", KIND_FINAL),
    ("level_already_touched", "from anchor ...", "Target or stop already touched since the analysis", KIND_FINAL),
    ("touch_unknown", None, "No 1-minute candles to check the levels", KIND_FINAL),
    ("instruction_expired", None, "MetaTrader never picked up the order", KIND_FINAL),
    ("send_failed", None, "The order could not be written to the channel", KIND_FINAL),
    ("already_processed", None, "Another plan of this analysis is already open", KIND_FINAL),
    ("confirmation_expired", None, "Not confirmed within 15 min", KIND_YOURS),
    ("declined_by_operator", None, "Declined by you", KIND_YOURS),
    ("contract_mismatch", "tick_size 0.01 != 0.001", "Asset or account not verified: tick_size 0.01 != 0.001",
     KIND_CONFIG),
    ("symbol_not_verified", None, "Asset or account not verified: symbol_not_verified", KIND_CONFIG),
    ("clock_not_verified", None, "Asset or account not verified: clock_not_verified", KIND_CONFIG),
    ("not_demo_account", "login 1 != 2", "Asset or account not verified: login 1 != 2", KIND_CONFIG),
    ("choppy", None, "No order by rule: choppy", KIND_RULE),
    ("no_levels", None, "No order by rule: no_levels", KIND_RULE),
    ("levels_contradict_direction", "entry 1", "No order by rule: levels_contradict_direction", KIND_RULE),
    ("backdated", None, "No order by rule: backdated", KIND_RULE),
    ("test_session", None, "No order by rule: test_session", KIND_RULE),
    ("suggest_mode", None, "No order by rule: suggest_mode", KIND_RULE),
])
def test_each_reason_of_the_table_in_words(reason, detail, expected, kind):
    assert not_sent_text(reason, detail, min_volume=Decimal("0.01")) == (expected, kind)


def test_technical_screen_has_every_code_and_notice():
    rep = scenario_a()
    rep.lines = ["000 XAUUSD a9bee595 plan 20: manual intervention: reason needed"]
    text = " ".join(render_text(technical_screen(rep), width=160).split())
    assert "000 XAUUSD a9bee595 plan 20: manual intervention: reason needed" in text
    assert "Technical notices (55)" in text and "plan 998000055 is not in account 998" in text


# --- el menú sale igual (RF-42, INV-2) --------------------------------------------------------------------------------


class _MenuReached(Exception):
    pass


@pytest.mark.parametrize("outcome", ["timed_out", "failed"])
def test_the_menu_appears_with_the_check_timed_out_or_failed(monkeypatch, outcome):
    from dataclasses import replace
    import config.execution as execution_config
    order = []
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr(cli.state, "refresh_metrics", MagicMock())
    monkeypatch.setattr(cli, "auto_export_in_background", MagicMock())
    monkeypatch.setattr(cli, "active_account", lambda: ("001", "flight_account_000_us500.db"))
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="confirm"))
    late = scenario_b()
    late.complete = False
    monkeypatch.setattr("tools.execution_engine.run_opening_check",
                        (lambda make, timeout_s: order.append("check") or late) if outcome == "timed_out"
                        else MagicMock(side_effect=OSError("/mnt/c is not mounted")))

    def layout(_state):
        order.append("menu")
        raise _MenuReached
    monkeypatch.setattr(cli, "build_persistent_layout", layout)
    with patch("builtins.input", return_value="") as enter, pytest.raises(_MenuReached):
        cli.start.callback()
    assert order == (["check", "menu"] if outcome == "timed_out" else ["menu"])
    assert enter.call_count == (1 if outcome == "timed_out" else 0)
