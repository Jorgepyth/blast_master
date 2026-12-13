"""
tests/test_plan_scenarios.py — los datos y los escenarios de la pantalla del plan (spec 003, sección O, U6; RF-8, RF-9,
RF-10, RF-15; propuesta §3.2 y §6.3): los campos de presentación de `PlanOutcome` y los escenarios en USD, % del balance
y R, con `Decimal`. Los números son los de la propuesta.
"""
from dataclasses import replace
from decimal import Decimal

from cli.order_screens import STOP, TARGET, TP1, TP1_TP2, plan_scenarios, single_target
from tests.test_execution_engine_plan import ANALYSIS, save_analysis, world  # noqa: F401 (fixture)
from tools.execution_engine import PlanOutcome, load_saved_analysis, plan_on_save

D = Decimal
CENT = D("0.01")

# §3.2: XAUUSD, compra, balance 21,700.00; entrada 4061.75, stop 4022.00 (1R = 39.75), TP1 4101.50, TP2 4162.00,
# 0.04 lotes (0.02 por mitad), contrato 100, sin comisión (T70).
XAU_BUY = PlanOutcome(mode="confirm", symbol="XAUUSD", direction="buy", entry=D("4061.75"), stop=D("4022.00"),
                      tp_a=D("4101.50"), tp_b=D("4162.00"), unit=D("39.75"), volume_total=D("0.04"),
                      volume_half=D("0.02"), balance=D("21700.00"), contract_size=D("100"), commission_per_lot=D("0"))

# §6.3, variante 2: BTCUSD, venta; entrada 92,410.00, stop 94,050.00 (1R = 1,640.00), TP2 88,100.00, 0.12 lotes,
# contrato 1.
BTC_SELL = PlanOutcome(mode="confirm", symbol="BTCUSD", direction="sell", entry=D("92410.00"), stop=D("94050.00"),
                       tp_a=D("90770.00"), tp_b=D("88100.00"), unit=D("1640.00"), volume_total=D("0.12"),
                       volume_half=D("0.06"), balance=D("21700.00"), contract_size=D("1"), commission_per_lot=D("0"))


def rounded(scenarios):
    return [(s.name, s.leg.quantize(CENT), s.total.quantize(CENT), s.pct.quantize(CENT), s.r.quantize(CENT))
            for s in scenarios]


def test_buy_with_two_targets():
    assert not single_target(XAU_BUY)
    assert rounded(plan_scenarios(XAU_BUY)) == [
        (STOP, D("-159.00"), D("-159.00"), D("-0.73"), D("-1.00")),
        (TP1, D("79.50"), D("79.50"), D("0.37"), D("0.50")),
        (TP1_TP2, D("200.50"), D("280.00"), D("1.29"), D("1.76"))]
    assert [s.price for s in plan_scenarios(XAU_BUY)] == [D("4022.00"), D("4101.50"), D("4162.00")]


def test_sell_with_two_targets_and_contract_1():
    assert rounded(plan_scenarios(BTC_SELL)) == [
        (STOP, D("-196.80"), D("-196.80"), D("-0.91"), D("-1.00")),
        (TP1, D("98.40"), D("98.40"), D("0.45"), D("0.50")),
        (TP1_TP2, D("258.60"), D("357.00"), D("1.65"), D("1.81"))]


def test_single_target_at_0_71_r():
    """§6.3, variante 3: la validación a 28.25 de la entrada (0.71 R): las dos mitades cierran juntas ahí."""
    plan = replace(XAU_BUY, tp_a=D("4090.00"), tp_b=D("4090.00"))
    assert single_target(plan)
    assert rounded(plan_scenarios(plan)) == [
        (STOP, D("-159.00"), D("-159.00"), D("-0.73"), D("-1.00")),
        (TARGET, D("113.00"), D("113.00"), D("0.52"), D("0.71"))]


def test_single_target_at_exactly_1_r():
    plan = replace(XAU_BUY, tp_a=D("4101.50"), tp_b=D("4101.50"))
    (_, target) = plan_scenarios(plan)
    assert (target.name, target.total, target.r) == (TARGET, D("159.0000"), D("1"))


def test_with_commission_every_scenario_pays_it():
    """Comisión de ida y vuelta de 7 USD por lote: 0.04 lotes pagan 0.28 en cualquier final. El riesgo total la incluye
    (RF-10), así que el stop sigue siendo −1.00 R."""
    plan = replace(XAU_BUY, commission_per_lot=D("7"))
    assert rounded(plan_scenarios(plan)) == [
        (STOP, D("-159.00"), D("-159.28"), D("-0.73"), D("-1.00")),
        (TP1, D("79.50"), D("79.22"), D("0.37"), D("0.50")),
        (TP1_TP2, D("200.50"), D("279.72"), D("1.29"), D("1.76"))]


def test_without_size_or_direction_there_are_no_scenarios():
    assert plan_scenarios(replace(XAU_BUY, volume_total=None)) == []
    assert plan_scenarios(PlanOutcome(mode="confirm", reason="choppy")) == []


# --- los campos de presentación que llena el motor ---------------------------------------------------------------------


def test_the_engine_fills_the_presentation_fields(world):  # noqa: F811
    ctx, _ = world(mode="auto")
    save_analysis(ctx.session)
    analysis = load_saved_analysis(ctx.session, ANALYSIS.trade_id)
    out = plan_on_save(analysis, ctx)
    assert out.reason is None
    assert (out.market_bias, out.calc_edge) == ("Bearish", D("-0.3"))
    assert (out.status_age_s, out.market_open, out.spread, out.spread_max) == (4.0, True, D("0.50"), D("1.0"))
    assert (out.exposed, out.max_exposed, out.kill_switch) == (0, 3, False)
    assert (out.day_pct, out.week_pct, out.daily_cap_pct, out.weekly_cap_pct) == (D("0"), D("0"), D("3"), D("6"))
    assert (out.risk_pct, out.contract_size, out.commission_per_lot) == (D("1"), D("1"), D("0"))
    assert [s.name for s in plan_scenarios(out)] == [STOP, TP1, TP1_TP2]


def test_a_plan_without_status_has_the_fields_empty(world):  # noqa: F811
    ctx, _ = world(mode="confirm", channel=False)
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason == "stale_data" and out.market_bias == "Bearish"
    assert (out.status_age_s, out.spread_max, out.exposed, out.day_pct) == (None, None, None, None)
