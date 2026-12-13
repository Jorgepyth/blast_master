"""
tests/test_orders_commands.py — el grupo de comandos `orders` y la opción "[O] Orders" del menú (spec 003, T45, T46;
RF-25, RF-40, RF-53, RF-59; plan.md §4.1), con `CliRunner`, el programa falso y el registro de control en `tmp_path`.
"""
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

import cli.main as cli
from cli.ui_manager import get_welcome_options
from core.execution_status import STAGE2_TESTS
from tests.test_execution_engine_plan import ANALYSIS, operator_log, world  # noqa: F401 (fixture)
from tools.execution_engine import plan_on_save
from tools.execution_store import CONTROL_STAGE2_TEST, append_control, read_control_log

UTC = timezone.utc


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Corre `orders ...` sin abrir la cuenta real; el registro de control va a `tmp_path`."""
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr("tools.execution_store.ACCOUNTS_DATA_DIR", str(tmp_path / "control"))
    monkeypatch.setattr(cli.console, "width", 200)                    # los tests miran el contenido, no el dibujo

    def invoke(*args, ctx=None):
        if ctx is not None:
            monkeypatch.setattr(cli, "_orders_context", lambda: ctx)
        return CliRunner().invoke(cli.cli, ["orders", *args], catch_exceptions=False)
    invoke.control_dir = str(tmp_path / "control")
    return invoke


def flat(result):
    return " ".join(result.output.split())


def test_status_lists_open_operations(run, world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    result = run("status", ctx=ctx)
    assert result.exit_code == 0
    out = flat(result)
    assert "OPEN" in out and "4998a838 · 1000001 both halves 7686.00 7726.00 7646.00 / 7640.00" in out
    assert "plan 1000001: order filled" not in out                       # el código, solo con --technical


def test_status_technical_lists_the_codes_and_every_notice(run, world):  # noqa: F811
    """U3: `orders status --technical` agrega cada línea de RF-40 con su código y cada aviso técnico, sin agrupar."""
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    for plan in (998000001, 998000002):
        ea.emit("filled", plan=plan, half="A", price="1", volume="0.01")
    out = flat(run("status", "--technical", ctx=ctx))
    assert "technical notice" not in out.split("Technical notices")[0]  # el panel no cuenta los planes de prueba (U8)
    assert "001 US500 4998a838 plan 1000001: order filled" in out
    assert "plan 998000001 is not in account 998" in out and "plan 998000002 is not in account 998" in out


def test_status_with_nothing_open(run, world):  # noqa: F811
    ctx, _ = world(mode="auto")
    result = run("status", ctx=ctx)
    assert result.exit_code == 0 and "Orders: nothing open or pending · MT5 ● online" in flat(result)


def test_kill_switch_on_and_off(run, world):  # noqa: F811
    ctx, _ = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    result = run("kill-switch", "on", ctx=ctx)
    assert result.exit_code == 0 and "Kill switch on. Cancelled plans: 1000001." in flat(result)
    assert ctx.channel.kill_switch_on()
    assert run("kill-switch", "off", ctx=ctx).exit_code == 0 and not ctx.channel.kill_switch_on()
    assert [e["state"] for e in operator_log(ctx)] == ["on", "off"]


def test_kill_switch_without_the_channel_fails(run, world):  # noqa: F811
    ctx, _ = world(channel=False)
    result = run("kill-switch", "on", ctx=ctx)
    assert result.exit_code == 1 and "MT5_COMMON_FILES_DIR" in flat(result)


def test_kill_switch_needs_on_or_off(run):
    assert run("kill-switch", "maybe").exit_code == 2


def test_lift_without_an_active_pause_fails(run, world):  # noqa: F811
    ctx, _ = world(mode="auto")
    result = run("lift-weekly-pause", "--reason", "news", ctx=ctx)
    assert result.exit_code == 1 and "There is no active weekly pause." in result.output
    assert operator_log(ctx) == []


def test_lift_without_a_reason_fails(run, world):  # noqa: F811
    ctx, _ = world(mode="auto")
    assert run("lift-weekly-pause", "--reason", "  ", ctx=ctx).exit_code == 1
    assert run("lift-weekly-pause", ctx=ctx).exit_code == 2                       # falta la opción


def test_lift_an_active_pause(run, world, monkeypatch):  # noqa: F811
    ctx, _ = world(mode="auto")
    monkeypatch.setattr("tools.execution_engine.live_caps", lambda c: MagicMock(reason="weekly_loss_cap"))
    world.clock.now = datetime(2026, 11, 5, 15, 12, tzinfo=UTC)                  # jueves 09:12 en Guatemala
    result = run("lift-weekly-pause", "--reason", "Reviewed the 4 losses", ctx=ctx)
    assert result.exit_code == 0 and "Weekly pause lifted until 2026-11-09 00:00 (Guatemala)." in flat(result)
    assert operator_log(ctx)[0]["reason"] == "Reviewed the 4 losses"


def test_record_a_stage_2_test(run):
    result = run("record-test", "kill_switch", "--notes", "Flag on with an order written: not placed")
    assert result.exit_code == 0
    (entry,) = read_control_log(run.control_dir)
    assert (entry["kind"], entry["name"], entry["notes"]) == ("stage2_test", "kill_switch",
                                                              "Flag on with an order written: not placed")


def test_record_an_unknown_test_fails(run):
    result = run("record-test", "something_else", "--notes", "x")
    assert result.exit_code == 1 and "is not a stage 2 test" in flat(result)
    assert read_control_log(run.control_dir) == []


def test_stage_shows_criteria(run):
    for name in STAGE2_TESTS[:3]:
        append_control(CONTROL_STAGE2_TEST, at=datetime(2026, 11, 6, 10), data_dir=run.control_dir, name=name,
                       notes="ok")
    result = run("stage")
    assert result.exit_code == 0
    assert "Stage 0" in result.output and "pending stage 0 prerequisites" in flat(result)


# --- T46: la opción "[O] Orders" del menú principal -------------------------------------------------------------------


def test_orders_is_in_the_main_menu():
    state = MagicMock(active_session=None)
    assert ("o", "Orders (demo account)", "primary", "system") in get_welcome_options(state)


def test_orders_menu_status_and_back(monkeypatch, capsys):
    monkeypatch.setattr(cli, "orders_status_text", lambda: "001 US500 4998a838 plan 1000001: order filled")
    with patch("InquirerPy.inquirer.select") as select, patch("builtins.input", return_value="") as enter:
        select.return_value.execute.side_effect = ["status", "back"]
        cli.flow_orders_menu()
    assert "plan 1000001: order filled" in capsys.readouterr().out
    enter.assert_called_once()


def test_orders_menu_kill_switch(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "orders_kill_switch", lambda on, by: calls.append((on, by)) or (True, "Kill switch on."))
    with patch("InquirerPy.inquirer.select") as select, patch("builtins.input", return_value=""):
        select.return_value.execute.side_effect = ["kill_on", "back"]
        cli.flow_orders_menu()
    assert calls == [(True, "menu")]


def test_main_menu_o_opens_orders_and_comes_back(monkeypatch):
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr(cli.state, "refresh_metrics", MagicMock())
    monkeypatch.setattr(cli, "auto_export_in_background", MagicMock())
    monkeypatch.setattr(cli, "show_order_status_on_open", MagicMock())
    monkeypatch.setattr(cli, "build_persistent_layout", MagicMock())
    monkeypatch.setattr(cli, "build_welcome_body", MagicMock())
    monkeypatch.setattr(cli, "Live", MagicMock())
    monkeypatch.setattr(cli, "get_keypress", MagicMock(side_effect=["o", "x"]))
    orders_menu = MagicMock()
    monkeypatch.setattr(cli, "flow_orders_menu", orders_menu)
    cli.start.callback()
    orders_menu.assert_called_once()


# --- T45b: orders review-plan -----------------------------------------------------------------------------------------

@pytest.fixture
def plan_saved(run, world, monkeypatch):  # noqa: F811
    """Un plan guardado (1000001) en la cuenta del mundo de prueba; el registro de control va a la misma carpeta."""
    ctx, _ = world(mode="suggest")
    plan_on_save(ANALYSIS, ctx)
    monkeypatch.setattr("tools.execution_store.ACCOUNTS_DATA_DIR", ctx.data_dir)
    return ctx


def reviews(ctx):
    return [(e["plan_number"], e["matches"], e["note"]) for e in operator_log(ctx) if e["kind"] == "plan_review"]


def test_review_that_matches(run, plan_saved):
    result = run("review-plan", "1000001", "--matches")
    assert result.exit_code == 0 and "Plan 1000001 reviewed: matches." in result.output
    assert reviews(plan_saved) == [(1000001, True, None)]


def test_review_that_differs_needs_a_note(run, plan_saved):
    result = run("review-plan", "1000001", "--differs", "size 2.2 by hand, the plan says 2.4")
    assert result.exit_code == 0 and reviews(plan_saved) == [(1000001, False, "size 2.2 by hand, the plan says 2.4")]
    assert run("review-plan", "1000001", "--differs", "  ").exit_code == 1


def test_review_of_a_plan_that_does_not_exist(run, plan_saved):
    result = run("review-plan", "1000099", "--matches")
    assert result.exit_code == 1 and "is not in the real accounts" in result.output
    assert reviews(plan_saved) == []


@pytest.mark.parametrize("args", [["1000001"], ["1000001", "--matches", "--differs", "x"]])
def test_review_needs_exactly_one_verdict(run, plan_saved, args):
    assert run("review-plan", *args).exit_code == 2


def test_review_from_the_orders_menu(plan_saved, monkeypatch):
    with patch("InquirerPy.inquirer.select") as select, patch("builtins.input", return_value=""), \
            patch("cli.main.get_mandatory_int", return_value=1000001), \
            patch("cli.main.get_mandatory_text", return_value="the stop was 1 point off"):
        select.return_value.execute.side_effect = ["review", False, "back"]
        cli.flow_orders_menu()
    assert reviews(plan_saved) == [(1000001, False, "the stop was 1 point off")]


def test_a_plan_reviewed_twice_counts_once(run, plan_saved):
    """2026-11-06: el operador anotó dos veces el mismo plan y la Etapa 1 contaba 2. La segunda no se anota ni suma."""
    assert run("review-plan", "1000001", "--matches").exit_code == 0
    again = run("review-plan", "1000001", "--matches")
    assert again.exit_code == 0 and "already reviewed: it is not counted again" in again.output
    assert reviews(plan_saved) == [(1000001, True, None)]


def test_plans_shows_the_reason_the_detail_and_the_levels(run, world):  # noqa: F811
    ctx, ea = world(mode="auto")
    ea.write_status(US500__ask="7688.00")                                  # spread 2.00, tope 1.0
    plan_on_save(ANALYSIS, ctx)
    result = run("plans", ctx=ctx)
    text = flat(result)
    assert result.exit_code == 0 and "1000001" in text and "US500 sell" in text and "spread_too_wide" in text
    assert "spread 2" in text and "validation 7640, invalidation 7726, entry 7686" in text


def test_plans_rejected_leaves_out_the_valid_suggest_plans(run, world):  # noqa: F811
    ctx, _ = world()
    plan_on_save(ANALYSIS, ctx)                                            # suggest_mode: un plan válido que no se envía
    assert "suggest_mode" in flat(run("plans", ctx=ctx))
    assert flat(run("plans", "--rejected", ctx=ctx)) == "No plans."
