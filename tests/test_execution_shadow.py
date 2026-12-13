"""
tests/test_execution_shadow.py — registros en paralelo (spec 003, T53 a T55; RF-50 a RF-52).

T54: el edge mixto y O2, y que ninguna salida del CLI los muestre (INV-4).
T55: el resultado medido y el catch-up sobre una cuenta y un banco de prueba en `tmp_path`.
T53: la orden límite en paralelo con velas de prueba. Compra de ejemplo: entrada límite 100, stop 90, precio de
validación 130 (unidad 10, primer objetivo 110); velas de 1 hora desde el guardado a las 12:00.
"""
import json as _json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from sqlalchemy.orm import Session

import tools.execution_shadow as shadow
from tools.database import AnalysisLayer, ShadowSignal, UnifiedDepartment, init_db
from tools.execution_store import insert_plan
from tools.execution_shadow import (
    CANCELLED_TARGET,
    EXPIRED,
    FILLED,
    KIND_MIXED_EDGE,
    KIND_O2,
    OPEN,
    PENDING,
    manage,
    record_signals,
    shadow_signals,
    signals_for_analysis,
    simulate_limit,
)

START = datetime(2026, 11, 2, 12, 0)


class B(NamedTuple):
    time: datetime
    end: datetime
    high: float
    low: float


def path(*hl, start=START, step_h=1):
    return [B(start + timedelta(hours=i * step_h), start + timedelta(hours=(i + 1) * step_h), h, l)
            for i, (h, l) in enumerate(hl)]


def buy(bars, expiry_h=4.0):
    return simulate_limit("buy", 100.0, 90.0, 130.0, bars, start=START, expiry_h=expiry_h)


def test_filled_then_first_target_then_validation():
    """Baja a 100 (llena), sube a 110 (la A sale a +1) y a 130 (la B a +3): 0.5 + 1.5 = +2.0."""
    result = buy(path((105, 100), (111, 104), (131, 112)))
    assert (result.status, result.R) == (FILLED, 2.0)
    assert (result.fill_time, result.exit_time) == (START, START + timedelta(hours=2))


def test_half_b_back_to_entry():
    result = buy(path((105, 100), (111, 104), (108, 99)))
    assert (result.status, result.R) == (FILLED, 0.5)


def test_stopped_out():
    assert buy(path((105, 100), (101, 89))).R == -1.0


def test_fill_and_stop_in_the_same_candle():
    assert (buy(path((105, 88))).status, buy(path((105, 88))).R) == (FILLED, -1.0)


def test_cancelled_when_the_target_comes_first():
    assert buy(path((120, 104), (131, 110), (105, 95))).status == CANCELLED_TARGET


def test_target_and_fill_in_the_same_candle_counts_as_cancelled():
    assert buy(path((131, 99))).status == CANCELLED_TARGET


def test_expires_after_4_hours_without_fill():
    bars = path((105, 101), (106, 102), (107, 103), (106, 102), (104, 99), (111, 104), (131, 112))
    assert buy(bars, expiry_h=4.0).status == EXPIRED
    without_expiry = buy(bars, expiry_h=None)                          # la versión sin vencimiento se llena a las 4 h
    assert (without_expiry.status, without_expiry.R, without_expiry.fill_time) == (FILLED, 2.0,
                                                                                  START + timedelta(hours=4))


def test_pending_when_the_bank_does_not_cover_the_expiry_yet():
    assert buy(path((105, 101), (106, 102))).status == PENDING


def test_open_when_filled_but_unresolved():
    assert buy(path((105, 100), (108, 99.5))).status == OPEN


def test_candles_before_the_save_do_not_count():
    early = path((105, 99), start=START - timedelta(hours=1))           # tocó 100 antes de guardar
    assert buy(early + path((105, 101))).status == PENDING


def test_sell_is_the_mirror():
    """Venta de US500: entrada límite 7692.56, stop 7726, validación 7640 (unidad 33.44, primer objetivo 7659.12)."""
    bars = path((7693.0, 7680.0), (7690.0, 7659.0), (7660.0, 7639.0))
    result = simulate_limit("sell", 7692.56, 7726.0, 7640.0, bars, start=START, expiry_h=4.0)
    assert result.status == FILLED and result.R == pytest.approx(0.5 + 0.5 * 52.56 / 33.44)


def test_first_target_beyond_validation_exits_everything_at_validation():
    """Unidad 10 y validación a +5: el objetivo llega antes que la unidad, sale todo a +0.5."""
    assert manage(100.0, 90.0, 105.0, [(106.0, 101.0)]) == (0.5, 0)


def test_direction_must_be_buy_or_sell():
    with pytest.raises(ValueError, match="direction"):
        simulate_limit("long", 100.0, 90.0, 130.0, [], start=START, expiry_h=4.0)


# --- T54: edge mixto y O2, ocultos ------------------------------------------------------------------------------------

LONG, SHORT = ("Long", "Strong"), ("Short", "Strong")
O2_LINE = {"status": "ok", "model_hash": "0265dd400d07", "direction": -1, "strength": "Strong"}


def kinds(signals):
    return {s.kind: s.direction for s in signals}


def test_everything_long_is_a_buy():
    signals = shadow_signals({f"P{k}": LONG for k in range(5)}, p0_line=dict(O2_LINE, direction=1), d600=2.0)
    assert kinds(signals) == {KIND_O2: 1, KIND_MIXED_EDGE: 1}             # edge (0.6 + 0.5 + 0.3 + 0.2 + 0.4) / 2 = 1.0


def test_mixed_edge_replaces_p0_and_p2_with_the_systematic_ones():
    """El operador dice compra en todo, pero O2 dice venta fuerte y D600 −2: (−0.6 + 0.5 − 0.3 + 0.2 + 0.4) / 2 = 0.1,
    Choppy (|edge| < 0.26)."""
    signals = shadow_signals({f"P{k}": LONG for k in range(5)}, p0_line=O2_LINE, d600=-2.0)
    assert kinds(signals) == {KIND_O2: -1, KIND_MIXED_EDGE: 0}


def test_missing_d600_counts_as_zero():
    layers = {"P1": SHORT, "P3": SHORT, "P4": SHORT}                      # (−0.6 − 0.5 − 0.2 − 0.4) / 2 = −0.85
    assert kinds(shadow_signals(layers, p0_line=O2_LINE, d600=None)) == {KIND_O2: -1, KIND_MIXED_EDGE: -1}


def test_without_a_valid_o2_line_there_are_no_signals():
    assert shadow_signals({"P1": LONG}, p0_line=None, d600=1.0) == []


def line(data):
    return SimpleNamespace(data=data)


def test_reads_the_valid_lines_of_both_logs():
    trade = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"
    latest_p0 = {(trade, "O2-v1.0"): line(O2_LINE)}
    latest_p2 = {(trade, "D600"): line({"status": "ok", "p2_rescaled": -2.0})}
    assert kinds(signals_for_analysis(trade, {f"P{k}": LONG for k in range(5)}, latest_p0, latest_p2)) == {
        KIND_O2: -1, KIND_MIXED_EDGE: 0}
    stale_hash = {(trade, "O2-v1.0"): line(dict(O2_LINE, model_hash="other"))}
    assert signals_for_analysis(trade, {}, stale_hash, latest_p2) == []   # otra versión del modelo no cuenta
    pending = {(trade, "O2-v1.0"): line(dict(O2_LINE, status="pending_candles"))}
    assert signals_for_analysis(trade, {}, pending, latest_p2) == []


def test_signals_are_recorded_once(tmp_path):
    session = Session(init_db(f"sqlite:///{tmp_path / 'x.db'}"))
    signals = shadow_signals({"P1": SHORT}, p0_line=O2_LINE, d600=None)
    assert record_signals(session, "t-1", signals, created_at=datetime(2026, 11, 2, 7)) == 2
    assert record_signals(session, "t-1", signals, created_at=datetime(2026, 11, 2, 8)) == 0
    rows = session.query(ShadowSignal).all()
    assert sorted((r.kind, r.row_type) for r in rows) == [("mixed_edge", "signal"), ("o2", "signal")]


# --- que nunca se vean (INV-4) ----------------------------------------------------------------------------------------

HIDDEN = re.compile(r"mixed[_ ]edge|\bo2\b|shadow", re.IGNORECASE)


def test_no_cli_module_reads_the_parallel_records():
    for path in Path(__file__).resolve().parent.parent.joinpath("cli").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for needle in ("execution_shadow", "shadow_signal", "ShadowSignal", "mixed_edge", "KIND_O2"):
            assert needle not in text, f"{path.name} mentions {needle}"


def test_cli_outputs_never_show_them(tmp_path, monkeypatch):
    """Con señales guardadas en la cuenta, `orders status`, `orders stage` y el panel del plan no las muestran."""
    import cli.main as cli
    from tests.test_order_plan_hook import outcome
    session = Session(init_db(f"sqlite:///{tmp_path / 'flight_account_000_us500.db'}"))
    record_signals(session, "t-1", shadow_signals({"P1": SHORT}, p0_line=O2_LINE, d600=None),
                   created_at=datetime(2026, 11, 2, 7))
    monkeypatch.setattr(cli, "get_active_engine", MagicMock())
    monkeypatch.setattr("tools.execution_store.ACCOUNTS_DATA_DIR", str(tmp_path))
    ctx = MagicMock()
    monkeypatch.setattr(cli, "_orders_context", lambda: ctx)
    from tools.execution_engine import OpeningReport
    from tools.execution_engine import SECTION_OPEN, PlanRow
    row = PlanRow(account="001", symbol="US500", direction="sell", trade_id="t-1", plan_number=1000001,
                  state="order filled", section=SECTION_OPEN, urgent=False, since_gt=datetime(2026, 11, 2, 7),
                  saved_gt=datetime(2026, 11, 2, 7))                   # U3: el panel se dibuja entero
    monkeypatch.setattr("tools.execution_engine.run_opening_check",
                        lambda make, timeout_s: OpeningReport(lines=["001 US500 t-1 plan 1000001: order filled"],
                                                              rows=[row], complete=True))
    outputs = [CliRunner().invoke(cli.cli, ["orders", *args], catch_exceptions=False).output
               for args in (["status"], ["stage"])]
    with cli.console.capture() as captured:
        cli.render_order_plan(outcome("suggest", "suggest_mode"))
        cli.render_order_plan(outcome("confirm", "spread_too_wide"))      # U7: también la versión NOT SENT
    outputs.append(captured.get())
    assert "both halves" in outputs[0] and "Order plan 1000001" in outputs[2]
    for out in outputs:
        assert not HIDDEN.search(out), out


# --- T55: resultado medido y catch-up ---------------------------------------------------------------------------------

TRADE = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"
SAVED_GT = datetime(2026, 11, 2, 6, 45, 21)
DB = "flight_account_000_us500.db"


def write_bank(root, rows):
    """Velas de 1 minuto (hora de Guatemala) en el banco de prueba de US500."""
    folder = root / "US500"
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["time,open,high,low,close"] + [f"{t:%Y-%m-%d %H:%M:%S},{l},{h},{l},{l}" for t, h, l in rows]
    (folder / "1M.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")


def minute_path():
    """Desde 06:46: sube a 7693 (llena la límite), baja a 7646 (primer objetivo) y a 7640 (validación)."""
    start = datetime(2026, 11, 2, 6, 40)
    prices = [(7687, 7684)] * 6 + [(7693, 7688), (7690, 7680), (7670, 7650), (7660, 7645), (7650, 7639)]
    return [(start + timedelta(minutes=i), h, l) for i, (h, l) in enumerate(prices)]


@pytest.fixture
def world_t55(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    session = Session(init_db(f"sqlite:///{data / DB}"))
    session.add(UnifiedDepartment(
        id=TRADE, asset="US500", market_bias="Bearish", calc_edge=-0.3, p4_hierarchy="x", p1_timeframe="x",
        p1_type="x", nodes_l1=0, nodes_l2=0, tactical_classification="x", long_prob=0.2, short_prob=0.6,
        no_trade_prob=0.2, edge_validation_price=7640, structural_invalidation=7726, created_at=SAVED_GT))
    for layer in ("P1", "P3", "P4"):
        session.add(AnalysisLayer(trade_id=TRADE, department="TACTICAL", layer_name=layer, direction="Short",
                                  strength="Strong"))
    session.commit()
    insert_plan(session, account_key="001", trade_id=TRADE, kind="on_save", mode="suggest", created_at=SAVED_GT,
                anchor_at=SAVED_GT, saved_at=SAVED_GT, symbol="US500", direction="sell", entry_ref=7686.0, stop=7726.0,
                tp_a=7646.0, tp_b=7640.0, unit=40.0, volume_total=2.4, volume_half=1.2, balance_used=10000,
                reason="suggest_mode", shadow_limit_entry=7692.56)
    (data / "p0_model_log.jsonl").write_text(_json.dumps(
        {"trade_id": TRADE, "model": "O2-v1.0", "status": "ok", "model_hash": "0265dd400d07", "direction": -1,
         "strength": "Strong"}) + "\n", encoding="utf-8")
    write_bank(tmp_path / "bank", minute_path())

    def run():
        return shadow.catch_up("US500", str(data), str(tmp_path / "bank"), {"001": DB})

    def rows():
        return {(r.kind, r.row_type): _json.loads(r.payload) for r in Session(init_db(f"sqlite:///{data / DB}"))
                .query(ShadowSignal)}
    run.rows = rows
    run.tmp = tmp_path
    return run


def test_catch_up_records_the_measured_results_once(world_t55):
    assert world_t55() == 7
    rows = world_t55.rows()
    assert set(rows) == {("plan_outcome", "result"), ("limit_midpoint_4h", "result"), ("limit_midpoint_noexp", "result"),
                         ("o2", "signal"), ("mixed_edge", "signal"), ("o2", "result"), ("mixed_edge", "result")}
    assert (rows[("plan_outcome", "result")]["status"], rows[("plan_outcome", "result")]["R"]) == ("filled", 1.075)
    limit = rows[("limit_midpoint_4h", "result")]
    assert limit["status"] == "filled" and limit["R"] == pytest.approx(0.5 + 0.5 * 52.56 / 33.44)
    assert rows[("o2", "signal")]["direction"] == -1 and rows[("o2", "result")]["status"] == "filled"
    assert world_t55() == 0                                              # un segundo catch-up no repite nada
    assert len(world_t55.rows()) == 7


def test_unresolved_results_wait_for_a_later_catch_up(world_t55):
    write_bank(world_t55.tmp / "bank", minute_path()[:8])                # el banco todavía no llega a los niveles
    assert world_t55() == 2                                               # solo las dos señales
    assert set(world_t55.rows()) == {("o2", "signal"), ("mixed_edge", "signal")}
    write_bank(world_t55.tmp / "bank", minute_path())
    assert world_t55() == 5


def test_no_bank_no_records(tmp_path):
    assert shadow.catch_up("US500", str(tmp_path), str(tmp_path / "bank"), {"001": DB}) == 0


def test_market_outcome_without_an_order_when_a_level_was_already_passed():
    assert shadow.market_outcome("sell", 7639.0, 7726.0, 7640.0, [], start=START).status == shadow.NO_ORDER
