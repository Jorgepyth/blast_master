"""
tests/test_manual_card_facts.py — los datos de la tarjeta de una intervención manual (spec 003, sección O, U4; RF-43;
propuesta §6.2): las intervenciones sin motivo del plan, los niveles del plan y del análisis el bias, el edge y la hora
del guardado. `record_manual_reason` no cambia. Con el programa falso y las DBs en `tmp_path`.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from tests.test_execution_engine_plan import ANALYSIS, TRADE, save_analysis, world  # noqa: F401 (fixture)
from tools.execution_engine import ManualTouch, OpeningReport, opening_check, plan_on_save, record_manual_reason


def filled(world):  # noqa: F811
    """La venta de US500 del mundo de prueba, llenada a 7686.00 con 1.2 lotes por mitad (plan 1000001)."""
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    return ctx, ea


def gt(world):  # noqa: F811
    return (world.clock() - timedelta(hours=6)).replace(tzinfo=None)


def card(ctx):
    (item,) = opening_check(ctx, OpeningReport()).needs_reason
    return item


def test_one_half_closed_by_hand(world):  # noqa: F811
    ctx, ea = filled(world)
    world.clock.advance(600)
    at = gt(world)
    ea.emit("manual_intervention", plan=1000001, half="A", action="close", ticket="9876544", price="7660.00",
            volume="1.2", profit="31.20", commission="0", swap="0")
    item = card(ctx)
    assert (item["account"], item["trade_id"], item["plan_number"]) == ("001", TRADE, 1000001)
    assert item["touches"] == [ManualTouch(action="close", half="A", at_gt=at, price=Decimal("7660.00"),
                                           volume=Decimal("1.2"), profit=Decimal("31.20"))]
    assert (item["symbol"], item["direction"], item["entry"], item["stop"], item["tp_a"], item["tp_b"]) == (
        "US500", "sell", Decimal("7686.00"), Decimal("7726"), Decimal("7646.00"), Decimal("7640"))
    assert (item["unit"], item["volume_half"], item["contract_size"]) == (Decimal("40"), Decimal("1.2"), Decimal("1"))
    assert (item["filled"], item["closed_halves"]) == (("A", "B"), ("A",))
    assert (item["market_bias"], item["calc_edge"]) == ("Bearish", Decimal("-0.3"))
    assert item["saved_gt"] == datetime(2026, 11, 2, 6, 45, 21)


def test_stop_moved_on_both_halves(world):  # noqa: F811
    ctx, ea = filled(world)
    world.clock.advance(300)
    at = gt(world)
    for half, ticket in (("A", "9876544"), ("B", "9876545")):
        ea.emit("manual_intervention", plan=1000001, half=half, action="modify", ticket=ticket, sl="7711.00",
                tp="7646.00" if half == "A" else "7640.00")
    touches = card(ctx)["touches"]
    assert [(t.action, t.half, t.sl, t.tp, t.at_gt) for t in touches] == [
        ("modify", "A", Decimal("7711.00"), Decimal("7646.00"), at),
        ("modify", "B", Decimal("7711.00"), Decimal("7640.00"), at)]
    assert all(t.price is None and t.profit is None for t in touches)


def test_both_halves_closed_by_hand(world):  # noqa: F811
    ctx, ea = filled(world)
    for half, price, profit in (("A", "7670.00", "19.20"), ("B", "7668.00", "21.60")):
        world.clock.advance(60)
        ea.emit("manual_intervention", plan=1000001, half=half, action="close", price=price, volume="1.2",
                profit=profit, commission="0", swap="0")
    item = card(ctx)
    assert [(t.half, t.price, t.profit) for t in item["touches"]] == [
        ("A", Decimal("7670.00"), Decimal("19.20")), ("B", Decimal("7668.00"), Decimal("21.60"))]
    assert item["closed_halves"] == ("A", "B")


def test_a_recorded_reason_resets_the_touches(world):  # noqa: F811
    """`record_manual_reason` sin cambios: con el motivo, la tarjeta se va; una intervención nueva trae solo la suya."""
    ctx, ea = filled(world)
    ea.emit("manual_intervention", plan=1000001, half="A", action="modify", sl="7716.00", tp="7646.00")
    assert record_manual_reason(card(ctx), "Moved the stop to protect profit", data_dir=ctx.data_dir,
                                clock=world.clock)
    assert opening_check(ctx, OpeningReport()).needs_reason == []
    world.clock.advance(60)
    ea.emit("manual_intervention", plan=1000001, half="B", action="modify", sl="7700.00", tp="7640.00")
    assert [(t.half, t.sl) for t in card(ctx)["touches"]] == [("B", Decimal("7700.00"))]


def test_without_the_analysis_row_the_card_still_comes(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    plan_on_save(ANALYSIS, ctx)                                          # sin fila en unified_department
    ea.process_instructions()
    ea.emit("manual_intervention", plan=1000001, half="A", action="modify", sl="0", tp="7646.00")
    item = card(ctx)
    assert (item["market_bias"], item["calc_edge"]) == (None, None)
    assert item["touches"][0].sl is None                                 # 0 = sin stop en MetaTrader
