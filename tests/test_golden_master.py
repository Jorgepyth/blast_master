"""
tests/test_golden_master.py — el golden master del programa automático (spec 003, T67; RF-61), con datos de prueba:
nunca las DBs ni el banco reales, y el canal siempre en `tmp_path`.
"""
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest

from tests.fakes.fake_ea import FakeEA
from tools import golden_master as gm
from tools.ea_scenarios import tester_channel as channel_in  # pytest no lo toma por un test
from tools.execution_store import read_control_log

ACCOUNT = "53056544"


def bar(time, o, h, l, c):
    return gm.Bar(datetime.fromisoformat(time), D(o), D(h), D(l), D(c))


def analysis(trade_id, created, bias="Bullish", validation="4100", invalidation="4022", asset="XAUUSDT.P",
             backdated=False):
    return gm.Analysis(trade_id, "000", asset, bias, None if validation is None else D(validation),
                       None if invalidation is None else D(invalidation), datetime.fromisoformat(created), None,
                       backdated)


BARS = [bar("2026-10-27 16:00", "4061.00", "4061.50", "4060.90", "4061.40"),
        bar("2026-10-27 16:01", "4061.40", "4061.80", "4061.30", "4061.66"),
        bar("2026-10-27 16:02", "4061.66", "4062.19", "4060.88", "4061.97"),    # sube: O, L, H, C
        bar("2026-10-27 16:03", "4061.97", "4062.17", "4061.05", "4061.23")]    # baja: O, H, L, C


def test_guatemala_and_server_times():
    """El servidor va en UTC+3 hasta el 1 de noviembre (regla us) y en UTC+2 después."""
    assert gm.gt_to_server(datetime(2026, 10, 27, 16, 2)) == datetime(2026, 10, 28, 1, 2)
    assert gm.gt_to_server(datetime(2026, 11, 3, 10, 0)) == datetime(2026, 11, 3, 18, 0)
    assert gm.server_to_gt(datetime(2026, 10, 28, 1, 2)) == datetime(2026, 10, 27, 16, 2)
    assert gm.server_to_gt(datetime(2026, 11, 3, 18, 0)) == datetime(2026, 11, 3, 10, 0)


def test_the_schedule_keeps_what_the_system_trades_and_says_why_not_the_rest():
    analyses = [analysis("buy-1", "2026-10-27 16:02:30"),
                analysis("choppy-1", "2026-10-27 16:02:40", bias="Choppy / Neutral"),
                analysis("old-1", "2026-10-27 15:00:00"),
                analysis("back-1", "2026-10-27 16:03:00", backdated=True),
                analysis("nolevels-1", "2026-10-27 16:03:10", validation=None),
                analysis("against-1", "2026-10-27 16:03:20", validation="4000"),
                analysis("sell-1", "2026-10-27 16:03:30", bias="Bearish", validation="4040", invalidation="4070"),
                analysis("other-1", "2026-10-27 16:03:40", asset="US500")]
    schedule = gm.build_schedule(analyses, BARS, "XAUUSD")
    assert [(s.analysis.trade_id, s.reason, s.plan_number) for s in schedule] == [
        ("old-1", "before_the_bank", None), ("buy-1", None, 998000001), ("choppy-1", "choppy", None),
        ("back-1", "backdated", None), ("nolevels-1", "no_levels", None),
        ("against-1", "levels_contradict_direction", None), ("sell-1", None, 998000002)]
    buy = schedule[1]
    assert (buy.side, buy.entry, buy.stop, buy.tp_a, buy.tp_b, buy.send_at_server) == (
        "buy", D("4061.66"), D("4022"), D("4100"), D("4100"), datetime(2026, 10, 28, 1, 2, 30))
    sell = schedule[-1]
    assert (sell.side, sell.entry, sell.tp_a, sell.tp_b) == ("sell", D("4061.97"), D("4053.94"), D("4040"))


def test_the_orders_go_only_to_the_tester_golden_folder(tmp_path):
    schedule = gm.build_schedule([analysis("buy-1", "2026-10-27 16:02:30")], BARS, "XAUUSD")
    FakeEA(channel_in(str(tmp_path)).root, clock=lambda: datetime(2026, 10, 28, tzinfo=timezone.utc)).emit(
        "not_placed", plan=1, reason="instruction_expired")
    lines = gm.write_schedule(str(tmp_path), schedule, "XAUUSD", ACCOUNT)
    assert lines == ["XAUUSD: 1 orders in golden/, 0 analyses left out (none)",
                     "strategy tester: XAUUSD, 1 minute OHLC, from 2026.10.28 to a day after today, input "
                     "InpTesterGolden = true"]
    files = sorted(str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*") if p.is_file())
    assert files == ["BlastMaster/tester/golden/998000001.txt"]
    order = gm.read_schedule(str(tmp_path))[998000001]
    assert (order["trade_id"], order["account_login"], order[gm.SEND_AT_KEY], order["expires_utc"],
            order["anchor_utc"], order["volume_half"]) == (
        "buy-1", ACCOUNT, "2026-10-28T01:02:30Z", "2026-10-28T01:03:30Z", "2026-10-28T00:42:30Z", "0.01")


def test_each_candle_has_the_four_prices_of_the_tester():
    assert [(t.at.second, t.price) for t in gm.ticks(BARS[2])] == [
        (0, D("4061.66")), (20, D("4060.88")), (40, D("4062.19")), (59, D("4061.97"))]
    assert [t.price for t in gm.ticks(BARS[3])] == [D("4061.97"), D("4062.17"), D("4061.05"), D("4061.23")]
    assert not any(t.no_direction for t in gm.ticks(BARS[3]))


def test_replay_first_target_then_the_stop_at_the_entry():
    """Lo que dio el probador en T64: A en su objetivo en el máximo de 16:02, B al stop en la entrada en 16:03."""
    result, unsure = gm.replay("buy", D("4061.75"), D("4022"), D("4062.10"), D("4162"), BARS,
                               after=datetime(2026, 10, 27, 16, 2), end=None)
    assert result == {"A": gm.HalfOutcome("first_target", D("4062.10")), "B": gm.HalfOutcome("stop", D("4061.75"))}
    assert not unsure


def test_replay_stops_at_the_end_of_the_test_and_spread_moves_a_sell():
    open_result, _ = gm.replay("buy", D("4061.75"), D("4022"), D("4062.10"), D("4162"), BARS,
                               after=datetime(2026, 10, 27, 16, 2), end=datetime(2026, 10, 27, 16, 2, 30))
    assert open_result == {"A": gm.HalfOutcome(gm.OPEN), "B": gm.HalfOutcome(gm.OPEN)}
    no_spread, _ = gm.replay("sell", D("4061.66"), D("4062.20"), D("4058"), D("4050"), BARS,
                             after=datetime(2026, 10, 27, 16, 2), end=None)
    assert no_spread == {"A": gm.HalfOutcome(gm.OPEN), "B": gm.HalfOutcome(gm.OPEN)}
    with_spread, _ = gm.replay("sell", D("4061.66"), D("4062.20"), D("4058"), D("4050"), BARS,
                               after=datetime(2026, 10, 27, 16, 2), end=None, spread=D("0.09"))
    assert with_spread == {"A": gm.HalfOutcome("stop", D("4062.20")), "B": gm.HalfOutcome("stop", D("4062.20"))}


def test_a_candle_without_direction_is_flagged():
    flat = BARS[:2] + [bar("2026-10-27 16:02", "4061.66", "4062.19", "4060.88", "4061.66")]
    _, unsure = gm.replay("buy", D("4061.75"), D("4022"), D("4062.10"), D("4162"), flat,
                          after=datetime(2026, 10, 27, 16, 2), end=None)
    assert unsure


def run_in_tester(tmp_path, events):
    """El calendario de una compra y una venta, y los eventos que deja el programa en el probador."""
    schedule = gm.build_schedule([analysis("buy-1", "2026-10-27 16:01:30", validation="4162"),
                                  analysis("sell-1", "2026-10-27 16:01:40", bias="Bearish", validation="4050",
                                           invalidation="4062.20")], BARS, "XAUUSD")
    gm.write_schedule(str(tmp_path), schedule, "XAUUSD", ACCOUNT)
    ea = FakeEA(channel_in(str(tmp_path)).root, clock=lambda: datetime(2026, 10, 28, 1, 2, tzinfo=timezone.utc))
    for kind, plan, half, fields in events:
        ea.emit(kind, plan=plan, half=half, **fields)
    return gm.compare(str(tmp_path), BARS, "XAUUSD", end_server=None)


def fill(plan, half, price, sl, tp):
    return ("filled", plan, half, dict(price=price, volume="0.01", sl=sl, tp=tp))


def test_the_comparison_matches_explains_or_flags(tmp_path):
    rows = run_in_tester(tmp_path, [
        fill(998000001, "A", "4061.75", "4022.00", "4062.10"), fill(998000001, "B", "4061.75", "4022.00", "4162.00"),
        ("first_target", 998000001, "A", dict(price="4062.10")), ("stop", 998000001, "B", dict(price="4061.75")),
        fill(998000002, "A", "4061.66", "4062.20", "4058.00"), fill(998000002, "B", "4061.66", "4062.20", "4050.00"),
        ("stop", 998000002, "A", dict(price="4062.20")), ("stop", 998000002, "B", dict(price="4062.20"))])
    assert [(r.plan_number, r.status) for r in rows] == [(998000001, gm.MATCH), (998000002, gm.IN_SPREAD)]
    assert (rows[0].r_tester, rows[0].r_simulation) == (D("0.0044"), D("0.0044"))


def test_an_unexplained_difference_fails(tmp_path):
    rows = run_in_tester(tmp_path, [
        fill(998000001, "A", "4061.75", "4022.00", "4062.10"), fill(998000001, "B", "4061.75", "4022.00", "4162.00"),
        ("first_target", 998000001, "A", dict(price="4062.10")), ("final_target", 998000001, "B", dict(price="4162")),
        ("not_placed", 998000002, None, dict(reason="level_already_touched"))])
    assert [(r.status, r.detail) for r in rows] == [(gm.DIFFERENCE, "unexplained: review by hand"),
                                                    (gm.NOT_PLACED, "level_already_touched")]


def test_the_summary_has_no_ids_and_approval_needs_every_symbol(tmp_path):
    rows = run_in_tester(tmp_path, [
        fill(998000001, "A", "4061.75", "4022.00", "4062.10"), fill(998000001, "B", "4061.75", "4022.00", "4162.00"),
        ("first_target", 998000001, "A", dict(price="4062.10")), ("stop", 998000001, "B", dict(price="4061.75")),
        ("not_placed", 998000002, None, dict(reason="market_closed"))])
    gm.write_comparison(str(tmp_path), rows, "XAUUSD")
    saved = gm.read_comparison(str(tmp_path))
    text = gm.summary(saved, today=date(2026, 11, 3))
    assert "buy-1" not in text and "sell-1" not in text and "**Veredicto:** pasa" in text
    assert "2026-10-28" not in text and " buy " not in text and " sell " not in text     # ni fechas ni dirección
    assert "- XAUUSD: 1 not_placed (market_closed)" in text
    with pytest.raises(ValueError, match="without a comparison \\['BTCUSD'\\]"):
        gm.approve(saved, ["BTCUSD", "XAUUSD"], data_dir=str(tmp_path / "data"))
    entry = gm.approve(saved, ["XAUUSD"], data_dir=str(tmp_path / "data"), now_gt=datetime(2026, 11, 3, 12, 0))
    assert (entry["kind"], entry["counts"]) == ("golden_master_passed", {"match": 1, "not_placed": 1})
    assert [e["kind"] for e in read_control_log(str(tmp_path / "data"))] == ["golden_master_passed"]


def test_an_order_without_events_has_no_result_and_blocks_approval(tmp_path):
    rows = run_in_tester(tmp_path, [
        fill(998000001, "A", "4061.75", "4022.00", "4062.10"), fill(998000001, "B", "4061.75", "4022.00", "4162.00"),
        ("first_target", 998000001, "A", dict(price="4062.10")), ("stop", 998000001, "B", dict(price="4061.75"))])
    assert [r.status for r in rows] == [gm.MATCH, gm.NO_RESULT]
    with pytest.raises(ValueError, match="1 failing"):
        gm.approve([{"symbol": "XAUUSD", "status": r.status} for r in rows], ["XAUUSD"], data_dir=str(tmp_path))


def test_the_analyses_are_read_without_writing(tmp_path):
    path = tmp_path / "flight_account_001_xauusd.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE unified_department (id TEXT, asset TEXT, market_bias TEXT, edge_validation_price REAL, "
                "structural_invalidation REAL, created_at TEXT, analysis_start_time TEXT, is_backdated INTEGER)")
    con.execute("INSERT INTO unified_department VALUES ('t-1', 'XAUUSDT.P', 'Bullish', 4100, 4022, "
                "'2026-10-27 16:02:30.123456', NULL, 0)")
    con.commit()
    con.close()
    before = path.read_bytes()
    assert gm.read_analyses(str(tmp_path), {"000": path.name}) == [
        gm.Analysis("t-1", "000", "XAUUSDT.P", "Bullish", D("4100"), D("4022"),
                    datetime(2026, 10, 27, 16, 2, 30, 123456), None, False)]
    assert path.read_bytes() == before


def test_an_analysis_saved_after_the_end_of_the_test_is_not_a_failure(tmp_path):
    run_in_tester(tmp_path, [])
    rows = gm.compare(str(tmp_path), BARS, "XAUUSD", end_server=datetime(2026, 10, 28, 1, 1, 35))
    assert [(r.plan_number, r.status) for r in rows] == [(998000001, gm.NO_RESULT), (998000002, gm.AFTER_THE_TEST)]


def test_the_schedule_can_size_each_order_by_risk():
    """Backtest para ver el balance: el tamaño sale de `order_plan.compute_size`. Compra de oro con entrada 4061.66 y stop
    4022: unidad 39.66, riesgo por lote 3966; el 1% de 20 000 son 200, o 0.0504 lotes, que va a 0.04 (múltiplo de 2
    pasos hacia abajo): 0.02 por mitad."""
    schedule = gm.build_schedule([analysis("buy-1", "2026-10-27 16:02:30")], BARS, "XAUUSD",
                                 sizing=(D("20000"), D("1")))
    assert (schedule[0].reason, schedule[0].volume_half, schedule[0].symbol) == (None, D("0.02"), "XAUUSD")
    unsized = gm.build_schedule([analysis("buy-1", "2026-10-27 16:02:30")], BARS, "XAUUSD")
    assert unsized[0].volume_half is None
    small = gm.build_schedule([analysis("buy-1", "2026-10-27 16:02:30")], BARS, "XAUUSD", sizing=(D("1000"), D("1")))
    assert (small[0].reason, small[0].plan_number) == ("lot_below_minimum", None)


def test_one_backtest_schedule_for_all_the_symbols_in_date_order(tmp_path):
    gold = analysis("gold-1", "2026-10-27 16:03:10")
    index = analysis("index-1", "2026-10-27 16:02:30", asset="US500", validation="4100", invalidation="3900")
    schedule = gm.build_backtest_schedule([gold, index], {"XAUUSD": BARS, "US500": BARS}, (D("20000"), D("1")))
    placed = [i for i in schedule if i.reason is None]
    assert [(i.plan_number, i.symbol, i.analysis.trade_id) for i in placed] == [
        (998000001, "US500", "index-1"), (998000002, "XAUUSD", "gold-1")]
    gm.write_schedule(str(tmp_path), schedule, None, ACCOUNT)
    orders = gm.read_schedule(str(tmp_path))
    assert [(o["symbol"], o["volume_half"]) for _, o in sorted(orders.items())] == [("US500", "0.6"), ("XAUUSD", "0.02")]
