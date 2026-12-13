"""
tests/test_order_status_on_open.py — la verificación de las órdenes al abrir blast_master (spec 003, T43, T44, T49;
RF-40 a RF-45), con el programa falso y las DBs en `tmp_path` (fixture `world` de `tests/test_execution_engine_plan.py`).
"""
import time
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

import cli.main as cli
from config.execution import magic_for
from tests.test_execution_engine_plan import ANALYSIS, TRADE, save_analysis, world  # noqa: F401 (fixture)
from tools.database import TacticalAudit
from tools.execution_channel import Deal
from tools.execution_engine import (
    OpeningReport,
    opening_check,
    plan_on_save,
    record_manual_reason,
    run_opening_check,
    set_kill_switch,
)

UTC = timezone.utc


def check(ctx):
    return opening_check(ctx, OpeningReport())


def test_filled_order_is_ingested_and_listed(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    report = check(ctx)
    assert report.complete and not report.offline
    assert report.lines == ["001 US500 4998a838 plan 1000001: order filled"]
    assert [e["kind"] for e in world.events()] == ["sent", "placed", "filled", "filled"]


def test_waiting_confirmation_past_the_window_is_closed(world):  # noqa: F811
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    world.clock.now = datetime(2026, 11, 2, 13, 5, tzinfo=UTC)          # 20 min después; el estado ya es viejo
    report = check(ctx)
    assert report.offline
    assert report.lines == ["001 US500 4998a838 plan 1000001: not sent: confirmation_expired"]
    assert [e["kind"] for e in world.events()] == ["confirmation_expired"]
    check(ctx)                                                           # no se repite
    assert len(world.events()) == 1


def test_manual_intervention_asks_for_a_reason(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    ea.emit("manual_intervention", plan=1000001, half="B", action="modify")
    report = check(ctx)
    assert report.lines == ["001 US500 4998a838 plan 1000001: manual intervention: reason needed"]
    (item,) = report.needs_reason                                       # U4 agrega los datos de la tarjeta
    assert {k: item[k] for k in ("account", "db", "trade_id", "plan_number")} == {
        "account": "001", "db": "flight_account_000_us500.db", "trade_id": TRADE, "plan_number": 1000001}


def test_alerts_on_the_open_positions(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    position = {"position__1__ticket": "1", "position__1__magic": "300310000011", "position__1__symbol": "US500",
                "position__1__side": "sell", "position__1__volume": "1.2", "position__1__price_open": "7686.00",
                "position__1__sl": "0", "position__1__tp": "7646.00"}
    ea.write_status(**position)
    report = check(ctx)
    assert [(a.kind, a.plan_number) for a in report.alerts] == [("missing_sl_tp", 1000001)]


def test_a_position_without_stop_shows_missing_sl_tp(world):  # noqa: F811
    """Revisión (menor): el estado `missing SL/TP` de RF-40 sale de las posiciones sin stop u objetivo."""
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    ea.write_status(position__1__ticket="1", position__1__magic=str(magic_for(1000001, "A")), position__1__symbol="US500",
                    position__1__side="sell", position__1__volume="1.2", position__1__price_open="7686.00",
                    position__1__sl="7726", position__1__tp="0")
    assert check(ctx).lines == ["001 US500 4998a838 plan 1000001: missing SL/TP"]


def test_a_sent_order_with_a_position_does_not_expire_without_events(world):  # noqa: F811
    """Revisión A1: la orden enviada sin respuesta del programa, pero con su posición en el estado, sigue `order sent`
    (y expuesta) en vez de pasar a `instruction_expired`."""
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    world.clock.now = datetime(2026, 11, 2, 12, 50, tzinfo=UTC)
    ea.write_status(position__1__ticket="1", position__1__magic=str(magic_for(1000001, "A")), position__1__symbol="US500",
                    position__1__side="sell", position__1__volume="1.2", position__1__price_open="7686.00",
                    position__1__sl="7726", position__1__tp="7646")
    assert check(ctx).lines == ["001 US500 4998a838 plan 1000001: order sent"]
    ea.write_status()                                                    # sin la posición: vence como siempre
    assert check(ctx).lines == ["001 US500 4998a838 plan 1000001: not sent: instruction_expired"]


def test_the_opening_check_writes_the_symbols_list(world):  # noqa: F811
    """T60: al abrir, `symbols.txt` lleva los activos verificados, los que el programa informa en su estado."""
    ctx, ea = world(mode="suggest")
    check(ctx)
    assert ctx.channel.read_message("symbols")["symbols"] == "US500"


def test_brakes_are_listed(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    set_kill_switch(ctx, True, by="cli")
    assert check(ctx).brakes == ["kill switch on"]


def test_nothing_to_show_without_plans(world):  # noqa: F811
    ctx, _ = world(mode="auto")
    report = check(ctx)
    assert (report.lines, report.alerts, report.brakes, report.complete) == ([], [], [], True)


def test_the_time_limit_returns_what_it_has(world):  # noqa: F811
    ctx, _ = world(mode="auto")

    def slow_context():
        time.sleep(0.3)
        return ctx
    report = run_opening_check(slow_context, timeout_s=0.05)
    assert not report.complete
    time.sleep(0.6)                                                      # deja terminar el hilo dentro del test


def test_a_failing_check_is_reported_not_raised():
    report = run_opening_check(MagicMock(side_effect=OSError("/mnt/c is not mounted")), timeout_s=2)
    assert not report.complete and report.problems == ["status check failed: /mnt/c is not mounted"]


# --- lo que ve el operador --------------------------------------------------------------------------------------------

def report_with(**kw):
    report = OpeningReport(complete=True)
    for key, value in kw.items():
        setattr(report, key, value)
    return report


@pytest.fixture
def cli_check(monkeypatch):
    from dataclasses import replace
    import config.execution as execution_config
    monkeypatch.setattr(cli.console, "width", 200)                    # los tests miran el contenido, no el dibujo
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="confirm"))
    monkeypatch.setattr(cli, "active_account", lambda: ("001", "flight_account_000_us500.db"))

    def use(report):
        monkeypatch.setattr("tools.execution_engine.run_opening_check", lambda make, timeout_s: report)
    return use


def open_row(**kw):
    from tools.execution_engine import SECTION_OPEN, PlanRow
    fields = dict(account="001", symbol="US500", direction="sell", trade_id=TRADE, plan_number=1000001,
                  state="order filled", section=SECTION_OPEN, urgent=False, since_gt=datetime(2026, 11, 2, 6, 46),
                  saved_gt=datetime(2026, 11, 2, 6, 45), entry=Decimal("7686.00"), stop=Decimal("7726"),
                  tp_a=Decimal("7646.00"), tp_b=Decimal("7640"), filled=("A", "B"))
    fields.update(kw)
    return PlanRow(**fields)


def test_the_operator_sees_the_panel_and_presses_enter(cli_check, capsys):
    """U3: el panel por secciones reemplaza las líneas sueltas de T43."""
    cli_check(report_with(lines=["001 US500 4998a838 plan 1000001: order filled"], rows=[open_row()], offline=True,
                          status_age_s=11520.0, brakes=["daily loss cap reached"], complete=False))
    with patch("builtins.input", return_value="") as enter:
        cli.show_order_status_on_open()
    out = " ".join(capsys.readouterr().out.split())
    assert "OFFLINE 3 h 12 min" in out and "daily loss cap reached" in out and "both halves" in out
    assert "4998a838 · 1000001" in out and "OPEN · last known" in out
    assert "Status check timed out after 10 s" in out
    enter.assert_called_once()


def test_nothing_to_show_goes_straight_to_the_menu(cli_check):
    cli_check(report_with())
    with patch("builtins.input") as enter:
        cli.show_order_status_on_open()
    enter.assert_not_called()


def test_mode_off_without_channel_skips_the_check(monkeypatch):
    from dataclasses import replace
    import config.execution as execution_config
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="off"))
    monkeypatch.setattr("tools.execution_engine.run_opening_check", MagicMock(side_effect=AssertionError("no")))
    assert cli.show_order_status_on_open() is None


class _MenuReached(Exception):
    pass


@pytest.mark.parametrize("check_fails", [False, True])
def test_start_shows_the_status_before_the_menu(monkeypatch, check_fails):
    order = []
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr(cli.state, "refresh_metrics", MagicMock())
    monkeypatch.setattr(cli, "auto_export_in_background", MagicMock())
    monkeypatch.setattr("tools.execution_engine.run_opening_check",
                        MagicMock(side_effect=OSError("boom")) if check_fails else
                        (lambda make, timeout_s: order.append("check") or report_with()))
    monkeypatch.setattr(cli, "active_account", lambda: ("001", "flight_account_000_us500.db"))
    from dataclasses import replace
    import config.execution as execution_config
    monkeypatch.setattr(execution_config, "CONFIG", replace(execution_config.CONFIG, mode="confirm"))

    def layout(_state):
        order.append("menu")
        raise _MenuReached
    monkeypatch.setattr(cli, "build_persistent_layout", layout)
    with pytest.raises(_MenuReached):
        cli.start.callback()
    assert order == (["menu"] if check_fails else ["check", "menu"])


# --- T44: motivo de una intervención manual ---------------------------------------------------------------------------


def touched_by_hand(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    ea.emit("manual_intervention", plan=1000001, half="B", action="modify")
    return ctx


def test_reason_given_clears_the_alert(world):  # noqa: F811
    ctx = touched_by_hand(world)
    (item,) = check(ctx).needs_reason
    assert record_manual_reason(item, "Moved the stop by mistake while zooming", data_dir=ctx.data_dir,
                                clock=world.clock)
    report = check(ctx)
    assert report.needs_reason == [] and report.lines == ["001 US500 4998a838 plan 1000001: order filled"]
    reason = [e for e in world.events() if e["kind"] == "manual_reason"]
    assert len(reason) == 1 and "Moved the stop" in reason[0]["payload"]


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_reason_omitted_keeps_the_alert(world, reason):  # noqa: F811
    ctx = touched_by_hand(world)
    (item,) = check(ctx).needs_reason
    assert not record_manual_reason(item, reason, data_dir=ctx.data_dir, clock=world.clock)
    assert check(ctx).needs_reason == [item]


def manual_report(item):
    from tools.execution_engine import SECTION_NEEDS_YOU
    return report_with(lines=["001 US500 4998a838 plan 1000001: manual intervention: reason needed"],
                       rows=[open_row(state="manual intervention: reason needed", section=SECTION_NEEDS_YOU,
                                      urgent=True)], needs_reason=[item])


@pytest.mark.parametrize("answer, recorded", [("Closed it before the news", True), ("", False)])
def test_the_operator_is_asked_on_open(cli_check, monkeypatch, answer, recorded):
    item = {"account": "001", "db": "x.db", "trade_id": TRADE, "plan_number": 1000001}
    cli_check(manual_report(item))
    record = MagicMock(side_effect=lambda item_, reason: bool(reason))
    monkeypatch.setattr("tools.execution_engine.record_manual_reason", record)
    with patch("InquirerPy.inquirer.select") as select, patch("InquirerPy.inquirer.text") as text, \
            patch("builtins.input", return_value=""):
        select.return_value.execute.side_effect = ["now", "Other (write it)"]       # U5: la tarjeta y su lista
        text.return_value.execute.return_value = answer
        cli.show_order_status_on_open()
    if recorded:
        record.assert_called_once_with(item, answer)
    else:                                                                        # vacío = contestar después
        record.assert_not_called()


def test_answer_later_records_nothing(cli_check, monkeypatch, capsys):
    """U3: "Answer later" es una opción explícita; no anota nada y la alerta sigue (RF-43, nunca bloquea)."""
    item = {"account": "001", "db": "x.db", "trade_id": TRADE, "plan_number": 1000001}
    cli_check(manual_report(item))
    record = MagicMock()
    monkeypatch.setattr("tools.execution_engine.record_manual_reason", record)
    with patch("InquirerPy.inquirer.select") as select, patch("builtins.input", return_value="") as enter:
        select.return_value.execute.return_value = "later"
        cli.show_order_status_on_open()
    record.assert_not_called()
    enter.assert_called_once()
    assert "1 operation needs a reason." == select.call_args.kwargs["message"]


# --- T49: la conciliación al abrir ------------------------------------------------------------------------------------


def closed_operation(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()                                            # llenadas a 7686.00, 1.2 cada mitad
    ea.emit("first_target", plan=1000001, half="A", price="7646.00", profit="48.00", commission="0", swap="0")
    ea.emit("final_target", plan=1000001, half="B", price="7640.00", profit="55.20", commission="0", swap="0")
    return ctx, ea


def test_a_reconciled_operation_leaves_the_list_and_gets_its_row(world):  # noqa: F811
    ctx, ea = closed_operation(world)
    deals = []
    for half, exit_, profit in (("A", "7646.00", "48.00"), ("B", "7640.00", "55.20")):
        magic = magic_for(1000001, half)
        deals += [Deal(ticket=len(deals) + 1, time=world.clock(), type="sell", entry="in", volume=Decimal("1.2"),
                       price=Decimal("7686.00"), magic=magic),
                  Deal(ticket=len(deals) + 2, time=world.clock(), type="buy", entry="out", volume=Decimal("1.2"),
                       price=Decimal(exit_), profit=Decimal(profit), magic=magic)]
    ea.deals = deals
    report = check(ctx)
    assert report.lines == []
    (row,) = ctx.session.query(TacticalAudit).filter(TacticalAudit.origin == "demo_auto").all()
    assert (row.order_plan_number, float(row.r_multiple)) == (1000001, 1.075)


def test_a_closed_operation_without_deals_turns_unreconciled_after_24_hours(world):  # noqa: F811
    ctx, ea = closed_operation(world)
    world.clock.advance(25 * 3600)
    report = check(ctx)
    assert report.offline and report.lines == ["001 US500 4998a838 plan 1000001: unreconciled"]
