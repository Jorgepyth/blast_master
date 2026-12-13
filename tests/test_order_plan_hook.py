"""
tests/test_order_plan_hook.py — el plan de orden después de guardar un análisis (spec 003, T41, T42; RF-1, RF-15 a
RF-18, INV-1, INV-2).

El motor se reemplaza: estos tests miran qué hace el CLI en cada modo, no las reglas (ver
`tests/test_execution_engine_plan.py`).
"""
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

import cli.main as cli
import config.execution as execution_config
from core.execution_status import StageStatus
from tests.test_flow_new_analysis import _drive_wizard_to_review, in_memory_db  # noqa: F401 (fixture)
from tools import execution_engine as engine
from tools.execution_engine import PlanOutcome

TRADE = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"


def outcome(mode, reason=None):
    return PlanOutcome(mode=mode, reason=reason, plan_number=1000001, symbol="US500", direction="sell",
                       entry=Decimal("7686.00"), stop=Decimal("7726"), tp_a=Decimal("7646.00"), tp_b=Decimal("7640"),
                       unit=Decimal("40.00"), volume_total=Decimal("2.4"), volume_half=Decimal("1.2"),
                       balance=Decimal("10000.00"))


@pytest.fixture
def hook(monkeypatch):
    """El gancho con el motor reemplazado; `calls` anota con qué modo se calculó el plan."""
    calls = {}

    def use(mode, result_reason=None, stage_allows_auto=False):
        monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode=mode))
        ctx = MagicMock()
        monkeypatch.setattr(engine, "build_context", lambda key, db, cfg: calls.update(cfg_mode=cfg.mode) or ctx)
        monkeypatch.setattr(engine, "load_saved_analysis", lambda session, trade_id: "analysis")
        monkeypatch.setattr(engine, "plan_on_save",
                            lambda analysis, ctx_: outcome(calls["cfg_mode"], result_reason))
        monkeypatch.setattr(engine, "current_stage",
                            lambda: StageStatus(3 if stage_allows_auto else 0, (), stage_allows_auto))
        monkeypatch.setattr(cli, "active_account", lambda: ("001", "flight_account_000_us500.db"))
        screen = MagicMock(return_value="sent")
        monkeypatch.setattr(cli, "confirm_order_screen", screen)
        calls["screen"] = screen
        return calls
    return use


def test_off_does_nothing(monkeypatch):
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="off"))
    monkeypatch.setattr(engine, "build_context", MagicMock(side_effect=AssertionError("must not run")))
    assert cli.order_plan_after_save(TRADE) is False


def test_suggest_shows_the_plan_and_keeps_the_question(hook, capsys):
    calls = hook("suggest", "suggest_mode")
    assert cli.order_plan_after_save(TRADE) is False
    out = " ".join(capsys.readouterr().out.split())
    assert "Order plan 1000001 · US500 ▼ SELL · suggest mode" in out and "7686.00" in out      # U7: la escalera
    assert "Suggest mode: shown and recorded, never sent." in out
    calls["screen"].assert_not_called()


def test_confirm_replaces_the_question_with_the_confirmation(hook):
    calls = hook("confirm")
    assert cli.order_plan_after_save(TRADE) is True
    calls["screen"].assert_called_once()


def test_confirm_with_a_reason_shows_it_without_the_screen(hook, capsys):
    calls = hook("confirm", "level_already_touched")
    assert cli.order_plan_after_save(TRADE) is True
    out = " ".join(capsys.readouterr().out.split())
    assert "NOT SENT" in out and "✕ Target or stop already touched since the analysis" in out     # U7, variante 4
    assert "The analysis is saved. No order was sent." in out
    calls["screen"].assert_not_called()


def test_auto_before_stage_2_works_as_confirm(hook, capsys):
    calls = hook("auto")
    assert cli.order_plan_after_save(TRADE) is True
    assert calls["cfg_mode"] == "confirm"
    assert "working as confirm" in " ".join(capsys.readouterr().out.split())        # Rich corta las líneas
    calls["screen"].assert_called_once()


def test_auto_sends_and_tells(hook, capsys):
    calls = hook("auto", stage_allows_auto=True)
    assert cli.order_plan_after_save(TRADE) is True
    assert calls["cfg_mode"] == "auto"
    assert "Order sent to MetaTrader (plan 1000001)" in " ".join(capsys.readouterr().out.split())


def test_auto_retryable_reason_starts_the_worker(hook, capsys):
    hook("auto", "stale_data", stage_allows_auto=True)
    with patch("tools.execution_worker.start_worker") as start:
        assert cli.order_plan_after_save(TRADE) is True
    start.assert_called_once_with("001", TRADE)
    assert "retrying in the background" in " ".join(capsys.readouterr().out.split())


def test_a_failing_engine_never_undoes_the_save(hook, monkeypatch, capsys):
    hook("auto", stage_allows_auto=True)
    monkeypatch.setattr(engine, "build_context", MagicMock(side_effect=OSError("/mnt/c is not mounted")))
    assert cli.order_plan_after_save(TRADE) is False                 # la pregunta del Tactical Audit queda
    out = " ".join(capsys.readouterr().out.split())
    assert "Order plan not computed: /mnt/c is not mounted. The analysis is saved." in out


@patch("cli.main.order_plan_after_save", return_value=True)
@patch("cli.main.flow_pending_audits")
@patch("cli.main.handle_visual_lesson_assignment", return_value="nan")
@patch("cli.main.get_mandatory_int", return_value=2)
@patch("cli.main.get_mandatory_text", return_value="some thesis text")
@patch("InquirerPy.inquirer.text")
@patch("InquirerPy.inquirer.select")
def test_wizard_skips_the_tactical_audit_question_when_the_plan_replaces_it(
        mock_select, mock_text, mock_get_text, mock_get_int, mock_visual, mock_pending_audits, mock_hook,
        in_memory_db):  # noqa: F811
    answers = _drive_wizard_to_review("unused")[:-1]                  # sin la respuesta de la pregunta
    mock_select.return_value.execute.side_effect = answers
    mock_text.return_value.execute.return_value = ""
    with patch("builtins.input", return_value=""):
        cli.flow_new_analysis()
    mock_hook.assert_called_once()
    mock_pending_audits.assert_not_called()
    assert mock_select.return_value.execute.call_count == len(answers)


# --- T42: pantalla de confirmación ------------------------------------------------------------------------------------


@pytest.fixture
def screen(monkeypatch):
    now = datetime(2026, 11, 2, 12, 50, 0, tzinfo=timezone.utc)
    ctx = MagicMock()
    ctx.clock = lambda: now
    monkeypatch.setattr(engine, "confirmation_deadline", lambda analysis, cfg: now + timedelta(minutes=10, seconds=21))
    confirm = MagicMock(return_value=outcome("confirm"))
    decline = MagicMock()
    monkeypatch.setattr(engine, "confirm_plan", confirm)
    monkeypatch.setattr(engine, "decline_plan", decline)
    return ctx, confirm, decline


def answers(mock_select, *values):
    mock_select.return_value.execute.side_effect = list(values)


@patch("cli.main.get_mandatory_text")
@patch("InquirerPy.inquirer.select")
def test_confirm_with_anxiety_3_needs_no_justification(mock_select, mock_text, screen, capsys):
    ctx, confirm, _ = screen
    answers(mock_select, "confirm", 3)
    assert cli.confirm_order_screen("analysis", ctx, outcome("confirm")) == "sent"
    confirm.assert_called_once_with("analysis", ctx, anxiety_level=3, justification=None)
    mock_text.assert_not_called()
    out = " ".join(capsys.readouterr().out.split())
    assert "Expires 07:00 GT (10 min left)" in out                     # U7: la hora fija del vencimiento
    assert "✓ Sent · plan 1000001 · entry 7686.00 (unchanged) · TP1 7646.00 (unchanged) · lots 2.40 (unchanged)" in out


@patch("cli.main.get_mandatory_text", return_value="Revenge feeling after the stop, but the levels are clean")
@patch("InquirerPy.inquirer.select")
def test_confirm_with_anxiety_4_asks_the_justification_and_still_sends(mock_select, mock_text, screen):
    ctx, confirm, _ = screen
    answers(mock_select, "confirm", 4)
    assert cli.confirm_order_screen("analysis", ctx, outcome("confirm")) == "sent"
    mock_text.assert_called_once()
    confirm.assert_called_once_with("analysis", ctx, anxiety_level=4,
                                    justification="Revenge feeling after the stop, but the levels are clean")


@patch("InquirerPy.inquirer.select")
def test_decline(mock_select, screen):
    ctx, confirm, decline = screen
    answers(mock_select, "decline")
    assert cli.confirm_order_screen("analysis", ctx, outcome("confirm")) == "declined"
    decline.assert_called_once_with("analysis", ctx)
    confirm.assert_not_called()


@patch("InquirerPy.inquirer.select")
def test_stale_data_lets_the_operator_confirm_again(mock_select, screen):
    ctx, confirm, _ = screen
    confirm.side_effect = [outcome("confirm", "stale_data"), outcome("confirm")]
    answers(mock_select, "confirm", 2, "confirm", 2)
    assert cli.confirm_order_screen("analysis", ctx, outcome("confirm")) == "sent"
    assert confirm.call_count == 2


@patch("InquirerPy.inquirer.select")
def test_a_final_reason_ends_the_screen(mock_select, screen):
    ctx, confirm, _ = screen
    confirm.return_value = outcome("confirm", "level_already_touched")
    answers(mock_select, "confirm", 1)
    assert cli.confirm_order_screen("analysis", ctx, outcome("confirm")) == "level_already_touched"


def test_the_anxiety_choices_are_one_to_five():
    assert [c.value for c in cli.ANXIETY_CHOICES] == [1, 2, 3, 4, 5]


# --- T74b: la clave de la cuenta y los decimales del panel ------------------------------------------------------------

@pytest.mark.parametrize("session, sessions, expected", [
    (None, {"001": {"db_name": "flight_account_001_xauusd.db"}}, ("000", "flight_account_001_xauusd.db")),  # nueva
    (None, {"001": {"db_name": "flight_account_000_us500.db"}}, ("001", "flight_account_000_us500.db")),    # la real
    ({"id": "000", "db_name": "flight_account_001_xauusd.db"}, {}, ("000", "flight_account_001_xauusd.db")),
    ({"id": "009", "db_name": "flight_account_009_prueba.db"}, {}, ("009", "flight_account_009_prueba.db")),
])
def test_the_account_key_comes_from_the_database(monkeypatch, session, sessions, expected):
    """En una instalación nueva la entrada "001" apunta a la DB de oro, que en `REAL_ACCOUNTS` es "000": la clave sale
    del archivo. Una sesión de prueba se queda con su clave (sus planes son `test_session`)."""
    monkeypatch.setattr(cli, "ACTIVE_SESSION", session)
    monkeypatch.setattr(cli.FlightSessionManager, "load_sessions", staticmethod(lambda: sessions))
    monkeypatch.setattr("config.auto_resolution.REAL_ACCOUNTS", {"000": "flight_account_001_xauusd.db",
                                                                 "001": "flight_account_000_us500.db"})
    assert cli.active_account() == expected


def test_the_plan_panel_prints_prices_without_the_database_zeros():
    plan = replace(outcome("suggest", "suggest_mode"), entry=Decimal("4095.99000000"), stop=Decimal("4060.00000000"),
                   tp_a=Decimal("4131.98000000"), unit=Decimal("35.99000000"), volume_total=Decimal("0.02000000"))
    plan = replace(plan, tp_b=Decimal("4170.00000000"), volume_half=Decimal("0.01000000"),
                   contract_size=Decimal("100"))
    with cli.console.capture() as captured:
        cli.render_order_plan(plan)
    text = " ".join(captured.get().split())
    assert "4095.99" in text and "4060.00" in text and "1R = 35.99" in text and "0.02 lots = A 0.01 + B 0.01" in text
    assert not re.search(r"\.\d{3,}", text)           # ningún valor con los 8 decimales de la DB
