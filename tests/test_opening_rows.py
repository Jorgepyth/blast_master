"""
tests/test_opening_rows.py — las filas estructuradas del panel de apertura (spec 003, sección O, U2; RF-40 a RF-42;
propuesta §6.1): una fila por análisis con su sección, su urgencia y sus datos, y los avisos técnicos agrupados por
causa. Con el programa falso y las DBs en `tmp_path` (fixture `world` de `tests/test_execution_engine_plan.py`).
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from tests.test_execution_engine_plan import ANALYSIS, world  # noqa: F401 (fixture)
from tools.execution_engine import (
    SECTION_CLOSED,
    SECTION_NEEDS_YOU,
    SECTION_NOT_SENT,
    SECTION_OPEN,
    SECTIONS,
    OpeningReport,
    PlanRow,
    group_problems,
    opening_check,
    plan_on_save,
)

UTC = timezone.utc


def analysis(trade_id, **kw):
    return replace(ANALYSIS, trade_id=trade_id, **kw)


MANUAL = analysis("aaaaaaaa-0000-4000-8000-000000000001")
OPEN = analysis("bbbbbbbb-0000-4000-8000-000000000002")
CHOPPY = analysis("cccccccc-0000-4000-8000-000000000003", market_bias="Choppy / Neutral")
CLOSED = analysis("dddddddd-0000-4000-8000-000000000004")


def one_of_each(world):  # noqa: F811
    """Un análisis por sección: cerrado sin conciliar (plan 1000001), tocado a mano (1000002), abierto (1000003) y
    Choppy (1000004)."""
    ctx, ea = world(mode="auto")
    assert plan_on_save(CLOSED, ctx).plan_number == 1000001
    ea.process_instructions()
    ea.emit("first_target", plan=1000001, half="A", price="7646.00", profit="48.00", commission="0", swap="0")
    ea.emit("final_target", plan=1000001, half="B", price="7640.00", profit="55.20", commission="0", swap="0")
    assert plan_on_save(MANUAL, ctx).plan_number == 1000002
    assert plan_on_save(OPEN, ctx).plan_number == 1000003
    assert plan_on_save(CHOPPY, ctx).plan_number == 1000004
    ea.process_instructions()
    world.clock.advance(30)
    world.touched_at = world.clock()
    ea.emit("manual_intervention", plan=1000002, half="A", action="modify", ticket="9876546", sl="7716.00",
            tp="7646.00")
    ea.write_status()
    return ctx, ea


def test_one_row_per_section_with_its_data(world):  # noqa: F811
    ctx, _ = one_of_each(world)
    report = opening_check(ctx, OpeningReport())
    assert not report.offline and not report.offline_with_open
    assert [[r.short_id for r in report.section(name)] for name in SECTIONS] == [
        ["aaaaaaaa"], ["bbbbbbbb"], ["cccccccc"], ["dddddddd"]]
    assert len(report.lines) == len(report.rows) == 4                       # `lines` sigue como estaba

    (manual,) = report.section(SECTION_NEEDS_YOU)
    assert (manual.account, manual.symbol, manual.direction, manual.plan_number) == ("001", "US500", "sell", 1000002)
    assert manual.state == "manual intervention: reason needed" and manual.urgent
    assert manual.since_gt == (world.touched_at - timedelta(hours=6)).replace(tzinfo=None)   # la intervención, en GT

    (open_,) = report.section(SECTION_OPEN)
    assert (open_.state, open_.urgent, open_.filled) == ("order filled", False, ("A", "B"))
    assert (open_.entry, open_.stop, open_.tp_a, open_.tp_b) == (
        Decimal("7686.00"), Decimal("7726"), Decimal("7646.00"), Decimal("7640"))
    assert open_.saved_gt == datetime(2026, 11, 2, 6, 45, 21)

    (choppy,) = report.section(SECTION_NOT_SENT)
    assert (choppy.reason, choppy.direction, choppy.urgent) == ("choppy", None, False)
    assert choppy.since_gt == choppy.saved_gt == datetime(2026, 11, 2, 6, 45, 21)

    (closed,) = report.section(SECTION_CLOSED)
    assert closed.state == "closed: target" and not closed.urgent
    assert closed.closed_profit == {"A": Decimal("48.00"), "B": Decimal("55.20")}

    assert report.urgent_count == 1
    assert report.account_login == "1234544" and report.status_age_s == 0
    assert (report.daily_cap_pct, report.weekly_cap_pct) == (Decimal("3"), Decimal("6"))
    assert report.checked_at_gt == manual.since_gt


def test_offline_with_open_operations_is_urgent(world):  # noqa: F811
    ctx, _ = one_of_each(world)
    world.clock.advance(120)                                              # el programa deja de informar
    report = opening_check(ctx, OpeningReport())
    assert report.offline and report.offline_with_open
    assert [r.short_id for r in report.section(SECTION_OPEN)] == ["bbbbbbbb"]     # últimos estados conocidos
    assert report.status_age_s == 120 and report.day_pct is None          # sin topes en vivo


def test_offline_without_open_operations_is_not_urgent(world):  # noqa: F811
    ctx, _ = world(mode="auto")
    plan_on_save(CHOPPY, ctx)
    world.clock.advance(120)
    report = opening_check(ctx, OpeningReport())
    assert report.offline and not report.offline_with_open and report.urgent_count == 0


def test_a_not_sent_row_carries_the_measured_detail(world):  # noqa: F811
    ctx, _ = world(mode="confirm", SPREAD_MAX_PRICE="US500=0.1")
    plan_on_save(ANALYSIS, ctx)
    world.clock.advance(20 * 60)                                          # pasó la ventana de confirmación
    (row,) = opening_check(ctx, OpeningReport()).rows
    assert (row.section, row.reason) == (SECTION_NOT_SENT, "spread_too_wide")
    assert row.detail == "spread 0.50, limit 0.1"


def test_unreconciled_is_urgent(world):  # noqa: F811
    ctx, _ = one_of_each(world)
    world.clock.advance(25 * 3600)
    report = opening_check(ctx, OpeningReport())
    urgent = report.section(SECTION_NEEDS_YOU)
    assert [(r.short_id, r.state) for r in urgent] == [
        ("dddddddd", "unreconciled"), ("aaaaaaaa", "manual intervention: reason needed")]    # la más vieja primero


def test_an_alert_moves_its_row_to_needs_you(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(OPEN, ctx)
    ea.process_instructions()
    ea.write_status(position__1__ticket="1", position__1__magic="300310000011", position__1__symbol="US500",
                    position__1__side="sell", position__1__volume="1.2", position__1__price_open="7686.00",
                    position__1__sl="0", position__1__tp="7646.00")
    (row,) = opening_check(ctx, OpeningReport()).rows
    assert (row.section, row.urgent, row.alerts) == (SECTION_NEEDS_YOU, True, ("missing_sl_tp",))


def test_problems_of_two_causes_are_grouped(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    for plan in (5000001, 5000002, 5000003):
        ea.emit("filled", plan=plan, half="A", price="1", volume="0.01")
    ea.emit("placed")                                                    # sin plan
    report = opening_check(ctx, OpeningReport())
    assert len(report.problems) == 4
    assert [(g.cause, g.count) for g in report.problem_groups] == [
        ("plan 005… is not in account 005", 3), ("event without plan (placed)", 1)]
    assert report.problem_groups[0].first.endswith("plan 5000001 is not in account 005")


def test_the_test_plans_are_left_out_of_the_panel_but_kept_for_technical(world):  # noqa: F811
    """U8 (D1 = convivir): los avisos de los planes de prueba 998… de T76 no entran al panel; `problems` sigue entero
    para `orders status --technical`."""
    ctx, ea = world(mode="auto")
    for plan in (998000001, 998000099, 998000100):                      # el último ya está fuera del rango reservado
        ea.emit("filled", plan=plan, half="A", price="1", volume="0.01")
    report = opening_check(ctx, OpeningReport())
    assert len(report.problems) == 3
    assert report.panel_problems == [p for p in report.problems if "998000100" in p]
    assert [(g.cause, g.count) for g in report.problem_groups] == [("plan 998… is not in account 998", 1)]


def test_group_problems_keeps_unknown_causes_apart():
    groups = group_problems(["status: unreadable file", "caps not checked: timeout", "status: unreadable file"])
    assert [(g.cause, g.count) for g in groups] == [("status: unreadable file", 2), ("caps not checked: timeout", 1)]


def row(trade, section, since):
    return PlanRow(account="000", symbol="XAUUSD", direction="buy", trade_id=trade, plan_number=1, state="x",
                   section=section, urgent=section == SECTION_NEEDS_YOU, since_gt=since, saved_gt=since)


def test_order_inside_each_section():
    day = datetime(2026, 12, 13, 7, 0)
    report = OpeningReport(rows=[
        row("n-new", SECTION_NEEDS_YOU, day), row("n-old", SECTION_NEEDS_YOU, day - timedelta(days=2)),
        row("s-old", SECTION_NOT_SENT, day - timedelta(hours=3)), row("s-new", SECTION_NOT_SENT, day),
        row("c-old", SECTION_CLOSED, day - timedelta(hours=1)), row("c-new", SECTION_CLOSED, day),
        replace(row("o-2", SECTION_OPEN, day), account="002"), row("o-0", SECTION_OPEN, day)])
    assert [[r.trade_id for r in report.section(name)] for name in SECTIONS] == [
        ["n-old", "n-new"], ["o-0", "o-2"], ["s-new", "s-old"], ["c-new", "c-old"]]
