"""
tests/test_order_retry.py — el reintento a mano en modo `confirm` (spec 003; RF-19, RF-21, RF-33; D18, D21, D39).

Antes, en `confirm`, un plan que no salía al guardar (por ejemplo `stale_data`, con el estado de MetaTrader de hace 11
minutos) solo decía "No order was sent": no había forma de reintentar dentro de los 15 minutos, aunque la spec lo pide.
Ahora la pantalla ofrece "Retry now" / "Continue without order", y `orders retry` (o "[R]" en el menú Orders) reintenta
después. El motor (`manual_retry_refusal`, `replan_for_confirmation`, `retryable_analyses`) se prueba con el programa
falso; el CLI, con el motor reemplazado.
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

import cli.main as cli
from tests.fakes.fake_ea import REJECT, Script
from tests.test_execution_engine_plan import ANALYSIS, TRADE, ingest, later, save_analysis, world  # noqa: F401
from tests.test_order_plan_hook import outcome
from tools import execution_engine as engine
from tools.execution_engine import (confirm_plan, manual_retry_refusal, plan_on_save, replan_for_confirmation,
                                    retryable_analyses)

UTC = timezone.utc


# --- Motor ------------------------------------------------------------------------------------------------------------

def stale_on_save(world):  # noqa: F811
    """`confirm`, guardado a las 12:45:21 UTC con el estado de 12:45:20 visto a las 12:47: `stale_data`."""
    ctx, ea = world(mode="confirm")
    world.clock.now = datetime(2026, 11, 2, 12, 47, 0, tzinfo=UTC)
    assert plan_on_save(ANALYSIS, ctx).reason == "stale_data"
    return ctx, ea


def test_stale_data_on_save_can_be_retried_and_then_confirmed(world):  # noqa: F811
    ctx, ea = stale_on_save(world)
    assert manual_retry_refusal(ANALYSIS, ctx) is None
    later(world, ea, 50)                                                  # el programa vuelve a escribir su estado
    retried = replan_for_confirmation(ANALYSIS, ctx)
    assert retried.reason is None and world.events() == []               # recalcular no envía
    sent = confirm_plan(ANALYSIS, ctx, anxiety_level=2)
    assert sent.reason is None
    assert [(p["kind"], p["reason"]) for p in world.plans()] == [
        ("on_save", "stale_data"), ("retry", None), ("on_confirm", None)]
    assert [e["kind"] for e in world.events()] == ["confirmed", "sent"]


def test_a_retry_that_is_still_stale_can_be_retried_again(world):  # noqa: F811
    ctx, _ = stale_on_save(world)
    assert replan_for_confirmation(ANALYSIS, ctx).reason == "stale_data"
    assert manual_retry_refusal(ANALYSIS, ctx) is None
    assert [p["kind"] for p in world.plans()] == ["on_save", "retry"]


def test_no_retry_after_the_window(world):  # noqa: F811
    ctx, _ = stale_on_save(world)
    world.clock.now = datetime(2026, 11, 2, 13, 0, 21, tzinfo=UTC)       # guardado 12:45:21 + 15 min
    assert manual_retry_refusal(ANALYSIS, ctx) == "the 15-minute window closed at 07:00 GT"
    with pytest.raises(ValueError, match="window closed"):
        replan_for_confirmation(ANALYSIS, ctx)
    assert len(world.plans()) == 1


def test_no_retry_for_a_final_reason(world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    engine.set_kill_switch(ctx, True, by="test")
    assert plan_on_save(ANALYSIS, ctx).reason == "kill_switch"
    assert manual_retry_refusal(ANALYSIS, ctx) == "plan 1000001 was not sent for a reason that cannot be retried " \
                                                 "(kill_switch)"


def test_no_retry_for_a_plan_waiting_for_confirmation(world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    assert plan_on_save(ANALYSIS, ctx).reason is None
    assert "waiting for your confirmation" in manual_retry_refusal(ANALYSIS, ctx)


def test_no_retry_without_a_plan_or_outside_confirm(world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    assert manual_retry_refusal(ANALYSIS, ctx) == "this analysis has no order plan"
    auto, _ = world(mode="auto")
    assert manual_retry_refusal(ANALYSIS, auto) == "auto mode retries by itself in the background"
    suggest, _ = world(mode="suggest")
    assert "only in confirm mode" in manual_retry_refusal(ANALYSIS, suggest)


def test_broker_rejected_both_halves_can_be_retried_once(world):  # noqa: F811
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    ea.scripts[1000002] = Script(outcome=REJECT)
    first = confirm_plan(ANALYSIS, ctx, anxiety_level=1)
    assert first.reason is None and first.plan_number == 1000002
    ingest(ctx, first.plan_number, "rejected", "A", "ea-1")
    ingest(ctx, first.plan_number, "rejected", "B", "ea-2")
    assert manual_retry_refusal(ANALYSIS, ctx) is None
    assert replan_for_confirmation(ANALYSIS, ctx).reason is None
    second = confirm_plan(ANALYSIS, ctx, anxiety_level=1)
    assert second.reason is None and [e["kind"] for e in world.events()].count("sent") == 2
    assert "waiting for your confirmation" in manual_retry_refusal(ANALYSIS, ctx)   # el reintento no fue rechazado


def test_retryable_analyses_lists_only_what_can_be_retried(world):  # noqa: F811
    ctx, _ = stale_on_save(world)
    save_analysis(ctx.session)
    assert [a.trade_id for a in retryable_analyses(ctx)] == [TRADE]
    world.clock.now = datetime(2026, 11, 2, 13, 1, 0, tzinfo=UTC)
    assert retryable_analyses(ctx) == []


# --- CLI: la pantalla después de guardar ------------------------------------------------------------------------------

@pytest.fixture
def cli_engine(monkeypatch):
    """El motor reemplazado: `refusal` y `replans` deciden qué contesta; `screen` es la confirmación de siempre."""
    now = datetime(2026, 11, 2, 12, 47, 0, tzinfo=UTC)
    ctx = MagicMock()
    ctx.clock = lambda: now
    state = {"refusal": None, "replans": []}
    monkeypatch.setattr(engine, "manual_retry_refusal", lambda analysis, ctx_: state["refusal"])
    monkeypatch.setattr(engine, "confirmation_deadline",
                        lambda analysis, cfg: datetime(2026, 11, 2, 13, 0, 21, tzinfo=UTC))

    def replan(analysis, ctx_):
        result = state["replans"].pop(0)
        if isinstance(result, Exception):
            raise result
        return result
    replan_mock = MagicMock(side_effect=replan)
    monkeypatch.setattr(engine, "replan_for_confirmation", replan_mock)
    screen = MagicMock(return_value="sent")
    monkeypatch.setattr(cli, "confirm_order_screen", screen)
    state.update(ctx=ctx, replan=replan_mock, screen=screen)
    return state


def flat(capsys):
    return " ".join(capsys.readouterr().out.split())


@patch("InquirerPy.inquirer.select")
def test_retry_now_then_the_confirmation(mock_select, cli_engine, capsys):
    cli_engine["replans"] = [outcome("confirm")]
    mock_select.return_value.execute.side_effect = ["retry"]
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "stale_data")) == "sent"
    cli_engine["screen"].assert_called_once()
    out = flat(capsys)
    assert "Check that MetaTrader is open and BlastMasterExecutor is running" in out
    assert "Expires 07:00 GT (13 min left)" in out


@patch("InquirerPy.inquirer.select")
def test_continue_without_order(mock_select, cli_engine, capsys):
    mock_select.return_value.execute.side_effect = ["continue"]
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "stale_data")) == "stale_data"
    cli_engine["replan"].assert_not_called()
    cli_engine["screen"].assert_not_called()
    assert "The analysis is saved. No order was sent." in flat(capsys)


@patch("InquirerPy.inquirer.select")
def test_still_stale_asks_again(mock_select, cli_engine, capsys):
    cli_engine["replans"] = [outcome("confirm", "stale_data"), outcome("confirm")]
    mock_select.return_value.execute.side_effect = ["retry", "retry"]
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "stale_data")) == "sent"
    assert cli_engine["replan"].call_count == 2


@patch("InquirerPy.inquirer.select")
def test_window_closed_says_why_and_does_not_ask(mock_select, cli_engine, capsys):
    cli_engine["refusal"] = "the 15-minute window closed at 07:00 GT"
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "stale_data")) == "stale_data"
    mock_select.assert_not_called()
    out = flat(capsys)
    assert "No retry: the 15-minute window closed at 07:00 GT." in out and "No order was sent." in out


@patch("InquirerPy.inquirer.select")
def test_a_final_reason_ends_without_asking(mock_select, cli_engine, capsys):
    cli_engine["refusal"] = "plan 1000001 was not sent for a reason that cannot be retried (choppy)"
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "choppy")) == "choppy"
    mock_select.assert_not_called()
    out = flat(capsys)
    assert "No retry" not in out and "The analysis is saved. No order was sent." in out


@patch("InquirerPy.inquirer.select")
def test_a_failing_retry_never_breaks_the_cli(mock_select, cli_engine, capsys):
    cli_engine["replans"] = [OSError("/mnt/c is not mounted")]
    mock_select.return_value.execute.side_effect = ["retry"]
    assert cli.retry_order_screen("analysis", cli_engine["ctx"], outcome("confirm", "stale_data")) == "stale_data"
    assert "Order plan not computed: /mnt/c is not mounted. The analysis is saved." in flat(capsys)


def test_the_hook_offers_the_retry_in_confirm(monkeypatch):
    from dataclasses import replace
    import config.execution as execution_config
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="confirm"))
    monkeypatch.setattr(engine, "build_context", lambda key, db, cfg: MagicMock())
    monkeypatch.setattr(engine, "load_saved_analysis", lambda session, trade_id: "analysis")
    monkeypatch.setattr(engine, "plan_on_save", lambda analysis, ctx: outcome("confirm", "stale_data"))
    monkeypatch.setattr(cli, "active_account", lambda: ("000", "flight_account_001_xauusd.db"))
    retry = MagicMock()
    monkeypatch.setattr(cli, "retry_order_screen", retry)
    assert cli.order_plan_after_save(TRADE) is True
    retry.assert_called_once()
    assert retry.call_args.args[2].reason == "stale_data" and retry.call_args.args[3] == "000"


# --- CLI: `orders retry` y el menú ------------------------------------------------------------------------------------

@pytest.fixture
def run(monkeypatch):
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr(cli.console, "width", 200)

    def invoke(*args, ctx):
        monkeypatch.setattr(cli, "_orders_context", lambda: ctx)
        return CliRunner().invoke(cli.cli, ["orders", "retry", *args], catch_exceptions=False)
    return invoke


def test_orders_retry_with_nothing_to_retry(run, world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    result = run(ctx=ctx)
    assert result.exit_code == 1 and "Nothing to retry" in " ".join(result.output.split())


def test_orders_retry_finds_the_analysis_and_goes_to_the_confirmation(run, world, monkeypatch):  # noqa: F811
    ctx, ea = stale_on_save(world)
    save_analysis(ctx.session)
    later(world, ea, 50)
    screen = MagicMock(return_value="sent")
    monkeypatch.setattr(cli, "confirm_order_screen", screen)
    result = run(ctx=ctx)
    assert result.exit_code == 0
    screen.assert_called_once()
    assert screen.call_args.args[2].reason is None
    assert [p["kind"] for p in world.plans()] == ["on_save", "retry"]


def test_orders_retry_by_short_id_after_the_window_is_refused(run, world):  # noqa: F811
    ctx, _ = stale_on_save(world)
    save_analysis(ctx.session)
    world.clock.now = datetime(2026, 11, 2, 13, 5, 0, tzinfo=UTC)
    result = run(TRADE[:8], ctx=ctx)
    assert result.exit_code == 1
    assert "Cannot retry 4998a838: the 15-minute window closed at 07:00 GT." in " ".join(result.output.split())


def test_orders_retry_unknown_id(run, world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    result = run("ffffffff", ctx=ctx)
    assert result.exit_code == 1 and "No analysis matches 'ffffffff'" in result.output


def test_orders_menu_retry(monkeypatch, capsys):
    monkeypatch.setattr(cli, "orders_retry", lambda: (False, "Nothing to retry: none."))
    with patch("InquirerPy.inquirer.select") as select, patch("builtins.input", return_value=""):
        select.return_value.execute.side_effect = ["retry", "back"]
        cli.flow_orders_menu()
    assert "Nothing to retry: none." in capsys.readouterr().out
