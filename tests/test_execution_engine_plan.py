"""
tests/test_execution_engine_plan.py — el plan al guardar, la confirmación, el envío y el proceso de fondo con el
programa falso (spec 003, T35 a T39; RF-1 a RF-3, RF-14 a RF-21, RF-25, RF-33, RF-53, RF-54).

Ejemplo: la venta de US500 de plan.md §2.4 (Bearish, validación 7640, invalidación 7726), ancla 06:34:25 y guardado
06:45:21 de Guatemala (12:34:25 y 12:45:21 UTC, un lunes con el mercado abierto). El programa falso informa precio de
compra 7686.50 y de venta 7686.00, balance 10 000.
"""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from config.execution import ExecutionConfigError, broker_account_from_config, load_execution_config
from core.execution_status import STAGE2_TESTS, stage_status
from tests.fakes.fake_ea import IGNORE, REJECT, FakeEA, Script, candles_from
from tools import execution_engine, execution_worker
from tools.database import UnifiedDepartment, init_db
from tools.execution_channel import FileChannel
from tools.execution_engine import (
    ANXIETY_JUSTIFICATION_FROM,
    EngineContext,
    SavedAnalysis,
    WindowsClock,
    confirm_plan,
    decline_plan,
    expire_confirmation,
    lift_weekly_pause,
    live_caps,
    load_saved_analysis,
    plan_on_save,
    retry_rejected,
    send_with_retries,
    set_kill_switch,
)
from tools.execution_store import append_control, insert_event, read_control_log

UTC = timezone.utc
TRADE = "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11"
DB = "flight_account_000_us500.db"


class Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


def minute_rows(start="12:34", end="12:45", low="7680", high="7700", special=None):
    rows, minute = [], datetime(2026, 11, 2, int(start[:2]), int(start[3:]), tzinfo=UTC)
    special = special or {}
    while minute <= datetime(2026, 11, 2, int(end[:2]), int(end[3:]), tzinfo=UTC):
        h, l = special.get(minute.strftime("%H:%M"), (high, low))
        rows.append((minute.strftime("%Y-%m-%dT%H:%M:%SZ"), l, h, l, l))
        minute += timedelta(minutes=1)
    return rows


def operator_log(ctx):
    """El registro de control sin la aprobación del golden master que el mundo de prueba agrega solo (T37b)."""
    return [e for e in read_control_log(ctx.data_dir) if e["kind"] != "golden_master_passed"]


ANALYSIS = SavedAnalysis(trade_id=TRADE, asset="US500", market_bias="Bearish", validation_price=Decimal("7640"),
                         invalidation_price=Decimal("7726"), created_at=datetime(2026, 11, 2, 6, 45, 21),
                         analysis_start_time=datetime(2026, 11, 2, 6, 34, 25), is_backdated=False)


STAGE2_DONE = stage_status(stage0_done=True, reviewed_plans_in_a_row=10, reconciled_orders_without_diff=30,
                           tests_done=STAGE2_TESTS)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Un mundo de prueba: la cuenta del diario, el banco, el canal y el programa falso. Cumple la Etapa 2 (así `auto`
    envía) salvo `stage2=False`, y tiene el golden master aprobado salvo `golden_master=False`."""
    data = tmp_path / "data"
    data.mkdir()
    engine = init_db(f"sqlite:///{data / DB}")
    bank = tmp_path / "bank" / "US500"
    bank.mkdir(parents=True)
    (bank / "status.json").write_text(json.dumps({"symbol": "US500", "clock": "verified"}), encoding="utf-8")
    clock = Clock(datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC))

    def make(mode="suggest", account_key="001", db_filename=DB, channel=True, golden_master=True, stage2=True, **env):
        cfg = load_execution_config({"EXECUTION_MODE": mode, "COMMISSION_PER_LOT": "US500=0", "SPREAD_MAX_PRICE": "US500=1.0",
                                     "DEMO_ACCOUNT_LOGIN": "1234544", "MT5_COMMON_FILES_DIR": str(tmp_path / "common"),
                                     **env})
        account = broker_account_from_config(cfg)
        if golden_master and not any(e["kind"] == "golden_master_passed" for e in read_control_log(str(data))):
            append_control("golden_master_passed", at=datetime(2026, 11, 1, 10), data_dir=str(data), compared=74)
        if stage2:                     # la etapa real se prueba en tests/test_execution_engine.py (T32b)
            monkeypatch.setattr(execution_engine, "current_stage", lambda *a, **k: STAGE2_DONE)
        ea = FakeEA(account.channel_dir, clock=clock)
        ea.write_status()
        ea.candles["US500"] = candles_from(minute_rows())
        clock.now = datetime(2026, 11, 2, 12, 45, 24, tzinfo=UTC)
        ctx = EngineContext(cfg=cfg, account=account, channel=FileChannel(account.channel_dir) if channel else None,
                            session=Session(engine), account_key=account_key, db_filename=db_filename,
                            data_dir=str(data), bank_root=str(tmp_path / "bank"), real_accounts={"001": DB},
                            symbol_map={"US500": "US500"}, clock=clock, sleep=ea.as_sleep(clock.advance),
                            windows_clock=lambda: WindowsClock(clock(), clock()))
        return ctx, ea

    def plans():
        con = sqlite3.connect(data / DB)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute("SELECT * FROM order_plan ORDER BY id")]
        con.close()
        return rows

    def events():
        con = sqlite3.connect(data / DB)
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute("SELECT * FROM order_event ORDER BY id")]
        con.close()
        return rows

    make.plans = plans
    make.events = events
    make.clock = clock
    return make


def test_off_computes_and_saves_nothing(world):
    ctx, _ = world(mode="off")
    assert plan_on_save(ANALYSIS, ctx) is None
    assert world.plans() == []


def test_suggest_saves_the_full_plan_with_suggest_mode(world):
    ctx, _ = world()
    out = plan_on_save(ANALYSIS, ctx)
    assert (out.reason, out.plan_number, out.symbol, out.direction) == ("suggest_mode", 1000001, "US500", "sell")
    assert (out.entry, out.stop, out.unit, out.tp_a, out.tp_b) == (
        Decimal("7686.00"), Decimal("7726"), Decimal("40.00"), Decimal("7646.00"), Decimal("7640"))
    assert (out.volume_total, out.volume_half, out.shadow_limit_entry) == (Decimal("2.4"), Decimal("1.2"),
                                                                          Decimal("7692.56"))
    (row,) = world.plans()
    assert (row["plan_number"], row["kind"], row["mode"], row["reason"]) == (1000001, "on_save", "suggest",
                                                                            "suggest_mode")
    assert (row["anchor_at"], row["saved_at"]) == ("2026-11-02 06:34:25.000000", "2026-11-02 06:45:21.000000")
    assert json.loads(row["caps_snapshot"])["day_pct"] == "0.00"


def test_choppy_is_saved_with_its_reason(world):
    ctx, _ = world()
    out = plan_on_save(SavedAnalysis(**{**ANALYSIS.__dict__, "market_bias": "Choppy / Neutral"}), ctx)
    assert out.reason == "choppy" and out.entry is None
    assert world.plans()[0]["reason"] == "choppy"


def test_test_session_is_computed_and_shown_but_marked(world):
    ctx, _ = world(account_key="004", db_filename="flight_account_004_prueba.db")
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason == "test_session"
    assert (out.entry, out.volume_total) == (Decimal("7686.00"), Decimal("2.4"))       # RF-2: se calcula igual


def test_backdated_never_sends(world):
    ctx, _ = world()
    assert plan_on_save(SavedAnalysis(**{**ANALYSIS.__dict__, "is_backdated": True}), ctx).reason == "backdated"


def test_old_status_is_stale_data(world):
    ctx, ea = world()
    world.clock.now = datetime(2026, 11, 2, 12, 47, 0, tzinfo=UTC)          # el estado es de 12:45:20
    assert plan_on_save(ANALYSIS, ctx).reason == "stale_data"


def test_without_channel_is_stale_data(world):
    ctx, _ = world(channel=False)
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason == "stale_data" and "not configured" in out.detail


def test_a_touched_level_blocks(world):
    ctx, ea = world()
    ea.candles["US500"] = candles_from(minute_rows(special={"12:40": ("7700", "7639")}))
    assert plan_on_save(ANALYSIS, ctx).reason == "level_already_touched"


def test_kill_switch_blocks(world):
    ctx, ea = world()
    ctx.channel.set_kill_switch(True, at_utc=world.clock(), by="cli")
    assert plan_on_save(ANALYSIS, ctx).reason == "kill_switch"


def test_unverified_clock(world, tmp_path):
    ctx, _ = world()
    (tmp_path / "bank" / "US500" / "status.json").write_text(json.dumps({"clock": "clock_misaligned"}),
                                                             encoding="utf-8")
    out = plan_on_save(ANALYSIS, ctx)
    assert (out.reason, out.detail) == ("clock_not_verified", "clock_misaligned")


def test_commission_must_be_configured(world):
    ctx, _ = world(COMMISSION_PER_LOT="")
    with pytest.raises(ExecutionConfigError, match="COMMISSION_PER_LOT"):
        plan_on_save(ANALYSIS, ctx)
    assert world.plans() == []


def test_the_commission_is_the_one_of_the_symbol(world):
    """T70: la comisión es por activo; sin la del activo del análisis no se planea, aunque otros la tengan."""
    ctx, _ = world(COMMISSION_PER_LOT="XAUUSD=7")
    with pytest.raises(ExecutionConfigError, match="COMMISSION_PER_LOT must be set for US500"):
        plan_on_save(ANALYSIS, ctx)


# --- T36: modo confirm ------------------------------------------------------------------------------------------------

def later(world, ea, minute, second=0, **status):
    """Pasa el reloj y el programa escribe un estado fresco."""
    world.clock.now = datetime(2026, 11, 2, 12, minute, second, tzinfo=UTC) if minute < 60 else \
        datetime(2026, 11, 2, 13, minute - 60, second, tzinfo=UTC)
    ea.write_status(**status)
    ea.candles["US500"] = candles_from(minute_rows(end=world.clock.now.strftime("%H:%M")))


def test_confirm_mode_waits_for_the_operator(world):
    ctx, _ = world(mode="confirm")
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason is None and world.plans()[0]["mode"] == "confirm"


def test_confirmation_on_time_recalculates_with_the_new_price(world):
    """Confirmada a las 12:52 con el precio de venta en 7680.00: entrada 7680.00, unidad 46, primer objetivo 7634 —
    más allá de 7640, así que las dos mitades van a 7640; el stop y el precio de validación no cambian."""
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    later(world, ea, 52, US500__bid="7680.00", US500__ask="7680.50")
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=2)
    assert (out.reason, out.entry, out.stop, out.unit, out.tp_a, out.tp_b) == (
        None, Decimal("7680.00"), Decimal("7726"), Decimal("46.00"), Decimal("7640"), Decimal("7640"))
    assert out.volume_total == Decimal("2.0")                          # 100 / 46 = 2.17 → múltiplo de 0.2
    plans = world.plans()
    assert [(p["kind"], p["reason"]) for p in plans] == [("on_save", None), ("on_confirm", None)]
    event, sent = world.events()                                        # confirmada y enviada (T37)
    assert (event["plan_number"], event["kind"], event["source"]) == (out.plan_number, "confirmed", "blast_master")
    assert json.loads(event["payload"]) == {"anxiety_level": 2, "justification": None}
    assert event["event_uid"].startswith("bm-")
    assert (sent["plan_number"], sent["kind"]) == (out.plan_number, "sent")


def test_confirmation_after_16_minutes_expires(world):
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    later(world, ea, 61, 22)                                            # 13:01:22: el guardado fue 12:45:21
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=2)
    assert out.reason == "confirmation_expired"
    assert len(world.plans()) == 1                                      # no recalcula
    assert [e["kind"] for e in world.events()] == ["confirmation_expired"]
    expire_confirmation(ANALYSIS, ctx)                                  # al abrir otra vez: no se repite
    assert len(world.events()) == 1


def test_declined_by_the_operator(world):
    ctx, _ = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    assert decline_plan(ANALYSIS, ctx).reason == "declined_by_operator"
    assert [e["kind"] for e in world.events()] == ["declined_by_operator"]


def test_high_anxiety_needs_a_justification_but_does_not_block(world):
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    later(world, ea, 50)
    with pytest.raises(ValueError, match="justification"):
        confirm_plan(ANALYSIS, ctx, anxiety_level=4, justification="   ")
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=5, justification="FOMO after a loss, but the plan is the plan")
    assert out.reason is None
    confirmed = [e for e in world.events() if e["kind"] == "confirmed"]
    assert json.loads(confirmed[-1]["payload"])["anxiety_level"] == 5


@pytest.mark.parametrize("level", [0, 6, True, "3"])
def test_anxiety_level_is_one_to_five(world, level):
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    later(world, ea, 50)
    with pytest.raises(ValueError, match="anxiety"):
        confirm_plan(ANALYSIS, ctx, anxiety_level=level)


def test_same_threshold_as_the_emotional_gate():
    from cli.main import ANXIETY_GATE_THRESHOLD
    assert ANXIETY_JUSTIFICATION_FROM == ANXIETY_GATE_THRESHOLD


# --- T37: envío y reintentos ------------------------------------------------------------------------------------------

def test_auto_sends_on_save_and_the_program_fills(world):
    ctx, ea = world(mode="auto")
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason is None
    assert [e["kind"] for e in world.events()] == ["sent"]
    # los dos pedidos al programa falso adelantan el reloj 0.5 s cada uno: la orden se escribe a las 12:45:25
    assert json.loads(world.events()[0]["payload"]) == {"expires_utc": "2026-11-02T12:46:25Z"}
    order = ctx.channel.read_message("instructions/1000001")
    assert {k: order[k] for k in ("plan_number", "side", "volume_half", "stop", "tp_a", "tp_b", "level_validation",
                                  "level_invalidation", "anchor_utc", "saved_utc", "caps_state")} == {
        "plan_number": "1000001", "side": "sell", "volume_half": "1.2", "stop": "7726", "tp_a": "7646.00",
        "tp_b": "7640", "level_validation": "7640", "level_invalidation": "7726", "anchor_utc": "2026-11-02T12:34:25Z",
        "saved_utc": "2026-11-02T12:45:21Z", "caps_state": "ok@2026-11-02T12:45:24Z"}
    assert ea.process_instructions() == [1000001]
    assert [e.kind for e in ctx.channel.read_events().events] == ["placed", "filled", "filled"]


def test_suggest_never_writes_an_order(world, tmp_path):
    ctx, _ = world()
    plan_on_save(ANALYSIS, ctx)
    assert world.events() == [] and ctx.channel.read_message("instructions/1000001") is None


def test_confirm_sends_on_confirmation(world):
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)
    assert ctx.channel.read_message("instructions/1000001") is None      # todavía no
    later(world, ea, 50)
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=1)
    assert ctx.channel.read_message(f"instructions/{out.plan_number}")["side"] == "sell"


def test_stale_data_then_fresh_data_is_retried_and_sent(world):
    """El programa respondía un estado viejo; a los 10 s escribe uno fresco y el reintento envía."""
    ctx, ea = world(mode="auto")
    world.clock.now = datetime(2026, 11, 2, 12, 46, 30, tzinfo=UTC)     # estado de 12:45:20: 70 s
    assert plan_on_save(ANALYSIS, ctx).reason == "stale_data"
    answer_requests = ctx.sleep

    def sleep(seconds):
        if ea._status["written_utc"] < "2026-11-02T12:46":
            world.clock.advance(seconds)
            ea.write_status()
            ea.candles["US500"] = candles_from(minute_rows(end="12:46"))
        else:
            answer_requests(seconds)
    ctx.sleep = sleep
    out = send_with_retries(ANALYSIS, ctx)
    assert out.reason is None
    # el reintento calcula primero (todavía viejo), espera 10 s y el siguiente envía
    assert [(p["kind"], p["reason"]) for p in world.plans()] == [
        ("on_save", "stale_data"), ("retry", "stale_data"), ("retry", None)]
    assert [e["kind"] for e in world.events()] == ["sent"]


def test_spread_too_wide_then_normal(world):
    ctx, ea = world(mode="auto")
    ea.write_status(US500__ask="7688.00")                               # spread 2.00, tope 1.0
    assert plan_on_save(ANALYSIS, ctx).reason == "spread_too_wide"
    answer_requests = ctx.sleep
    calls = []

    def sleep(seconds):
        calls.append(seconds)
        if len(calls) == 1:
            world.clock.advance(seconds)
            ea.write_status()
            ea.candles["US500"] = candles_from(minute_rows(end="12:45"))
        else:
            answer_requests(seconds)
    ctx.sleep = sleep
    assert send_with_retries(ANALYSIS, ctx).reason is None and calls[0] == 10


def test_retries_stop_when_the_window_closes(world):
    ctx, ea = world(mode="auto")
    world.clock.now = datetime(2026, 11, 2, 12, 59, 0, tzinfo=UTC)      # quedan 81 s; el estado sigue viejo
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        world.clock.advance(seconds)
    ctx.sleep = sleep
    out = send_with_retries(ANALYSIS, ctx, kind="on_save")
    assert out.reason == "stale_data" and world.events() == []
    assert len(sleeps) == 8 and world.clock.now < datetime(2026, 11, 2, 13, 0, 21, tzinfo=UTC)   # 12:59:00 a 13:00:20


def test_no_retry_for_final_reasons(world):
    ctx, ea = world(mode="auto")
    ea.candles["US500"] = candles_from(minute_rows(special={"12:40": ("7700", "7639")}))
    assert send_with_retries(ANALYSIS, ctx, kind="on_save").reason == "level_already_touched"
    assert len(world.plans()) == 1 and world.events() == []            # un solo cálculo, sin reintento


def ingest(ctx, plan_number, kind, half, uid):
    insert_event(ctx.session, event_uid=uid, plan_number=plan_number, trade_id=TRADE, source="ea", kind=kind,
                 at_utc=ctx.clock(), half=half)


def test_broker_rejected_both_halves_is_retried_once(world):
    ctx, ea = world(mode="auto")
    # El programa falso rechaza de verdad la primera orden: desde R2 el motor lee el canal antes de calcular, así que
    # un programa que la llenara (el guion por defecto) contradiría los rechazos anotados abajo.
    ea.scripts[1000001] = Script(outcome=REJECT)
    first = plan_on_save(ANALYSIS, ctx)
    ingest(ctx, first.plan_number, "rejected", "A", "ea-1")
    ingest(ctx, first.plan_number, "rejected", "B", "ea-2")
    retried = retry_rejected(ANALYSIS, ctx)
    assert retried.reason is None and retried.plan_number == first.plan_number + 1
    assert [e["kind"] for e in world.events()].count("sent") == 2
    assert retry_rejected(ANALYSIS, ctx) is None                       # el reintento no fue rechazado


def test_one_half_rejected_is_not_retried(world):
    ctx, ea = world(mode="auto")
    first = plan_on_save(ANALYSIS, ctx)
    ingest(ctx, first.plan_number, "rejected", "A", "ea-1")
    ingest(ctx, first.plan_number, "filled", "B", "ea-2")
    assert retry_rejected(ANALYSIS, ctx) is None


# --- T38: proceso de fondo del modo auto ------------------------------------------------------------------------------


def save_analysis(session, analysis=ANALYSIS):
    session.add(UnifiedDepartment(
        id=analysis.trade_id, asset=analysis.asset, market_bias=analysis.market_bias, calc_edge=-0.3,
        p4_hierarchy="x", p1_timeframe="x", p1_type="x", nodes_l1=0, nodes_l2=0, tactical_classification="x",
        long_prob=0.2, short_prob=0.6, no_trade_prob=0.2, edge_validation_price=float(analysis.validation_price),
        structural_invalidation=float(analysis.invalidation_price), created_at=analysis.created_at,
        analysis_start_time=analysis.analysis_start_time, is_backdated=analysis.is_backdated))
    session.commit()


def test_load_saved_analysis(world):
    ctx, _ = world(mode="auto")
    save_analysis(ctx.session)
    assert load_saved_analysis(ctx.session, TRADE) == SavedAnalysis(**{**ANALYSIS.__dict__,      # U6: calc_edge
                                                                       "calc_edge": Decimal("-0.3")})
    assert load_saved_analysis(ctx.session, "nope") is None


def test_start_worker_launches_detached(tmp_path):
    calls = []

    def popen(argv, **kw):
        calls.append((argv, kw))
        return "process"

    assert execution_worker.start_worker("001", TRADE, data_dir=str(tmp_path), popen=popen) == "process"
    (argv, kw), = calls
    assert argv[1:] == ["-m", "tools.execution_worker", "--account", "001", "--trade-id", TRADE]
    assert kw["start_new_session"] and kw["env"]["ACCOUNTS_DATA_DIR"] == str(tmp_path)
    assert (tmp_path / "execution" / "worker.log").exists()


def test_start_worker_failure_is_logged(tmp_path):
    def popen(argv, **kw):
        raise OSError("no python")

    assert execution_worker.start_worker("001", TRADE, data_dir=str(tmp_path), popen=popen) is None
    assert "no python" in (tmp_path / "execution" / "worker.log").read_text()


def test_worker_ends_when_it_sends(world):
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 0
    assert [e["kind"] for e in world.events()] == ["sent", "placed", "filled", "filled"]     # T40: sigue la orden


def test_worker_ends_when_the_window_closes(world):
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    world.clock.now = datetime(2026, 11, 2, 12, 59, 0, tzinfo=UTC)      # el estado sigue viejo hasta el final
    ctx.sleep = world.clock.advance
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 1
    assert world.events() == [] and world.plans()[-1]["reason"] == "stale_data"


def test_worker_does_nothing_outside_auto_or_without_the_analysis(world):
    ctx, _ = world(mode="confirm")
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 3
    ctx, _ = world(mode="auto")
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 2
    assert world.plans() == []


# --- T39: apagado de emergencia y pausa semanal -----------------------------------------------------------------------


def test_kill_switch_cancels_waiting_plans_and_blocks_sending(world):
    ctx, ea = world(mode="confirm")
    plan_on_save(ANALYSIS, ctx)                                          # espera confirmación
    assert set_kill_switch(ctx, True, by="cli") == [1000001]
    assert [e["kind"] for e in world.events()] == ["kill_switch"]
    assert ctx.channel.kill_switch_on()
    log = operator_log(ctx)
    assert [(e["kind"], e["state"], e["by"]) for e in log] == [("kill_switch", "on", "cli")]
    later(world, ea, 50)
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=1)                  # el operador igual confirma
    assert out.reason == "kill_switch" and ctx.channel.read_message(f"instructions/{out.plan_number}") is None


def test_kill_switch_turned_on_between_calculation_and_writing(world, monkeypatch):
    ctx, ea = world(mode="auto")
    real_compute = __import__("tools.execution_engine", fromlist=["compute_plan"]).compute_plan

    def compute_then_switch(*args, **kw):
        out = real_compute(*args, **kw)
        ctx.channel.set_kill_switch(True, at_utc=world.clock(), by="menu")
        return out
    monkeypatch.setattr("tools.execution_engine.compute_plan", compute_then_switch)
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason == "kill_switch"
    assert [e["kind"] for e in world.events()] == ["kill_switch"]
    assert ctx.channel.read_message("instructions/1000001") is None


def test_only_turning_it_off_lets_orders_through(world):
    ctx, ea = world(mode="auto")
    set_kill_switch(ctx, True, by="cli")
    assert plan_on_save(ANALYSIS, ctx).reason == "kill_switch"
    assert set_kill_switch(ctx, False, by="cli") == []
    assert not ctx.channel.kill_switch_on()
    later(world, ea, 46)
    assert plan_on_save(ANALYSIS, ctx).reason is None
    assert [e["state"] for e in operator_log(ctx)] == ["on", "off"]


def test_lift_the_weekly_pause_with_a_reason(world):
    ctx, _ = world(mode="auto")
    world.clock.now = datetime(2026, 11, 5, 15, 12, tzinfo=UTC)          # jueves 09:12 en Guatemala
    assert lift_weekly_pause(ctx, "Reviewed the 4 losses: Fed news") == datetime(2026, 11, 9)
    (entry,) = operator_log(ctx)
    assert entry == {"at": "2026-11-05T09:12:00", "kind": "weekly_pause_lifted",
                     "reason": "Reviewed the 4 losses: Fed news", "valid_until": "2026-11-09T00:00:00"}


@pytest.mark.parametrize("reason", ["", "   ", None])
def test_lifting_needs_a_reason(world, reason):
    ctx, _ = world(mode="auto")
    with pytest.raises(ValueError, match="reason"):
        lift_weekly_pause(ctx, reason)
    assert operator_log(ctx) == []


def test_kill_switch_needs_the_channel(world):
    ctx, _ = world(channel=False)
    with pytest.raises(Exception, match="MT5_COMMON_FILES_DIR"):
        set_kill_switch(ctx, True, by="cli")


def test_live_caps_with_the_program(world):
    ctx, ea = world(mode="auto")
    caps = live_caps(ctx)
    assert (caps.reason, caps.day_pct, caps.week_pct, caps.weekly_lifted) == (None, 0, 0, False)


# --- T40: seguimiento de la orden en el proceso de fondo --------------------------------------------------------------

def test_worker_retries_after_the_broker_rejects_both_halves(world):
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    ea.scripts[1000001] = Script(outcome=REJECT, reject_reason="TRADE_RETCODE_NO_MONEY")
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 0
    kinds = [(e["plan_number"], e["kind"], e["half"]) for e in world.events()]
    assert kinds[:3] == [(1000001, "sent", None), (1000001, "rejected", "A"), (1000001, "rejected", "B")]
    assert (1000002, "sent", None) in kinds and (1000002, "filled", "B") in kinds
    assert [(p["kind"], p["reason"]) for p in world.plans()] == [("retry", None), ("retry", None)]


def test_worker_stops_following_when_the_program_does_not_answer(world):
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    ea.scripts[1000001] = Script(outcome=IGNORE)
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 0
    assert [e["kind"] for e in world.events()] == ["sent"]
    assert world.clock.now - datetime(2026, 11, 2, 12, 45, 24, tzinfo=UTC) < timedelta(minutes=2)


# --- T37b: bloqueo del golden master ----------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["confirm", "auto"])
def test_no_order_is_sent_without_an_approved_golden_master(world, mode):
    ctx, ea = world(mode=mode, golden_master=False)
    out = plan_on_save(ANALYSIS, ctx)
    assert out.reason == "golden_master_pending" and "RF-61" in out.detail
    assert (out.entry, out.volume_total) == (Decimal("7686.00"), Decimal("2.4"))      # se calcula y se muestra
    assert world.events() == [] and ctx.channel.read_message("instructions/1000001") is None


def test_confirming_is_blocked_too(world):
    ctx, ea = world(mode="confirm", golden_master=False)
    plan_on_save(ANALYSIS, ctx)
    later(world, ea, 50)
    out = confirm_plan(ANALYSIS, ctx, anxiety_level=1)
    assert out.reason == "golden_master_pending" and not [e for e in world.events() if e["kind"] == "sent"]


def test_suggest_mode_does_not_need_it(world):
    ctx, _ = world(mode="suggest", golden_master=False)
    assert plan_on_save(ANALYSIS, ctx).reason == "suggest_mode"


def test_with_the_golden_master_approved_orders_go_out(world):
    ctx, ea = world(mode="auto")
    assert plan_on_save(ANALYSIS, ctx).reason is None
    assert [e["kind"] for e in world.events()] == ["sent"]


# --- R2 (revisión A1): topes y exposición con los eventos del programa al día -----------------------------------------

def other_operation(ctx, n, *, sent_at):
    """Una orden enviada de otro análisis de la misma cuenta: su plan y su `sent` en la DB, nada del programa."""
    from tools.execution_store import insert_plan
    gt = (sent_at - timedelta(hours=6)).replace(tzinfo=None)
    plan = insert_plan(ctx.session, account_key="001", trade_id=f"other-{n}", kind="on_save", mode="auto",
                       created_at=gt, anchor_at=gt, saved_at=gt, symbol="US500", direction="sell",
                       volume_half=Decimal("1.2"))
    insert_event(ctx.session, event_uid=f"bm-other-{n}", plan_number=plan.plan_number, trade_id=f"other-{n}",
                 source="blast_master", kind="sent", at_utc=sent_at)
    return plan.plan_number


def positions_status(plans):
    """Las claves `position.<n>.<dato>` del estado para las dos mitades de cada plan, con stop y objetivo."""
    from config.execution import magic_for
    fields, n = {}, 0
    for plan in plans:
        for half in ("A", "B"):
            n += 1
            fields.update({f"position__{n}__ticket": str(5000 + n), f"position__{n}__magic": str(magic_for(plan, half)),
                           f"position__{n}__symbol": "US500", f"position__{n}__side": "sell",
                           f"position__{n}__volume": "1.2", f"position__{n}__price_open": "7700.00",
                           f"position__{n}__sl": "7726", f"position__{n}__tp": "7646"})
    return fields


def test_the_day_cap_sees_losses_the_program_reported_but_blast_master_had_not_read(world):
    """Tres operaciones cerraron en el stop esta mañana (−110 cada una); sus eventos están en el canal y no en la DB.
    Antes de calcular, el motor los ingiere: el día da −3.30% y la orden no sale."""
    ctx, ea = world(mode="confirm")
    now = world.clock.now
    for n, (hour, minute) in enumerate(((10, 0), (10, 30), (11, 0)), start=1):
        start = datetime(2026, 11, 2, hour, minute, tzinfo=UTC)
        plan = other_operation(ctx, n, sent_at=start)
        world.clock.now = start + timedelta(minutes=1)
        for half in ("A", "B"):
            ea.emit("filled", plan=plan, half=half, price="7700.00", volume="1.2")
        world.clock.now = start + timedelta(minutes=20)
        for half in ("A", "B"):
            ea.emit("stop", plan=plan, half=half, price="7745.83", profit="-55.00")
    world.clock.now = now
    assert [e["kind"] for e in world.events()] == ["sent", "sent", "sent"]       # nada ingerido todavía
    out = plan_on_save(ANALYSIS, ctx)
    assert (out.reason, out.caps["day_pct"]) == ("daily_loss_cap", "-3.30")
    assert sum(e["kind"] == "stop" for e in world.events()) == 6
    assert ctx.channel.read_message(f"instructions/{out.plan_number}") is None


def test_live_caps_also_read_the_events_first(world):
    ctx, ea = world(mode="confirm")
    now = world.clock.now
    for n in (1, 2, 3):
        start = datetime(2026, 11, 2, 9 + n, 0, tzinfo=UTC)
        plan = other_operation(ctx, n, sent_at=start)
        world.clock.now = start + timedelta(minutes=5)
        for half in ("A", "B"):
            ea.emit("filled", plan=plan, half=half, price="7700.00", volume="1.2")
            ea.emit("stop", plan=plan, half=half, price="7745.83", profit="-55.00")
    world.clock.now = now
    assert live_caps(ctx).reason == "daily_loss_cap"


def test_a_sent_order_with_a_position_counts_as_exposed_without_events(world):
    """Tres órdenes enviadas hace 10 min, sin ningún evento del programa, con sus posiciones abiertas en el estado:
    siguen expuestas (no vencen por falta de eventos) y la cuarta no sale con `max_exposure`."""
    ctx, ea = world(mode="confirm")
    sent_at = world.clock.now - timedelta(minutes=10)
    plans = [other_operation(ctx, n, sent_at=sent_at) for n in (1, 2, 3)]
    ea.write_status(**positions_status(plans))
    out = plan_on_save(ANALYSIS, ctx)
    assert (out.reason, out.detail) == ("max_exposure", "001:other-1, 001:other-2, 001:other-3")


def test_without_positions_or_events_old_orders_do_not_count(world):
    ctx, ea = world(mode="confirm")
    sent_at = world.clock.now - timedelta(minutes=10)
    for n in (1, 2, 3):
        other_operation(ctx, n, sent_at=sent_at)
    assert plan_on_save(ANALYSIS, ctx).reason is None                  # vencieron: `instruction_expired`


# --- R3 (revisión M1): `sent` antes de escribir la orden ---------------------------------------------------------------

def test_if_sent_cannot_be_recorded_no_order_is_written(world, monkeypatch):
    import tools.execution_engine as engine
    from sqlalchemy.exc import OperationalError
    ctx, ea = world(mode="auto")
    real = engine.record_event

    def locked(ctx_, plan_number, trade_id, kind, **kw):
        if kind == "sent":
            raise OperationalError("INSERT INTO order_event", {}, Exception("database is locked"))
        return real(ctx_, plan_number, trade_id, kind, **kw)
    monkeypatch.setattr(engine, "record_event", locked)
    with pytest.raises(OperationalError):
        plan_on_save(ANALYSIS, ctx)
    assert ctx.channel.read_message("instructions/1000001") is None and world.events() == []


def test_a_failed_write_is_recorded_and_does_not_block_a_new_attempt(world):
    from tools.execution_engine import OpeningReport, opening_check
    ctx, ea = world(mode="auto")
    real = ctx.channel.write_message

    def full_disk(address, fields):                            # los pedidos de velas y transacciones sí se escriben
        if address.startswith("instructions/"):
            raise OSError(28, "No space left on device")
        real(address, fields)
    ctx.channel.write_message = full_disk
    with pytest.raises(OSError):
        plan_on_save(ANALYSIS, ctx)
    del ctx.channel.write_message
    assert [(e["kind"], json.loads(e["payload"]).get("error", "")) for e in world.events()] == [
        ("sent", ""), ("send_failed", "OSError: [Errno 28] No space left on device")]
    assert opening_check(ctx, OpeningReport()).lines == ["001 US500 4998a838 plan 1000001: not sent: send_failed"]
    out = send_with_retries(ANALYSIS, ctx)                     # el duplicado no lo frena: nunca salió
    assert out.reason is None and ctx.channel.read_message(f"instructions/{out.plan_number}") is not None


def test_an_error_after_the_order_landed_still_counts_as_sent(world):
    ctx, ea = world(mode="auto")
    real = ctx.channel.write_message

    def landed_then_failed(address, fields):
        real(address, fields)
        if address.startswith("instructions/"):
            raise OSError(5, "Input/output error")
    ctx.channel.write_message = landed_then_failed
    out = plan_on_save(ANALYSIS, ctx)
    del ctx.channel.write_message
    assert out.reason is None and [e["kind"] for e in world.events()] == ["sent"]
    assert ctx.channel.read_message("instructions/1000001") is not None


# --- R4 (revisión M2): el bloqueo de `auto` (RF-60) dentro del motor ---------------------------------------------------

def test_auto_before_stage_2_saves_a_confirm_plan_and_sends_nothing(world):
    ctx, ea = world(mode="auto", stage2=False)
    out = plan_on_save(ANALYSIS, ctx)
    assert (out.mode, out.reason) == ("confirm", None)
    assert [p["mode"] for p in world.plans()] == ["confirm"]
    assert world.events() == [] and ctx.channel.read_message("instructions/1000001") is None


def test_the_worker_does_not_send_before_stage_2(world, capsys):
    ctx, ea = world(mode="auto", stage2=False)
    save_analysis(ctx.session)
    assert execution_worker.main(["--account", "001", "--trade-id", TRADE], context_factory=lambda k, t: ctx) == 3
    assert "stage 2 criteria are not met" in capsys.readouterr().out
    assert world.plans() == [] and world.events() == []


def test_sending_with_retries_refuses_before_stage_2(world):
    ctx, ea = world(mode="auto", stage2=False)
    with pytest.raises(execution_engine.AutoNotAllowed, match="working as confirm"):
        send_with_retries(ANALYSIS, ctx)
    assert world.plans() == [] and ctx.channel.read_message("instructions/1000001") is None


# --- T62 y T63: la orden trae los límites con que el programa la verifica (RF-28) y el plazo para protegerla (RF-29) --

def test_the_order_carries_the_limits_the_program_checks(world):
    ctx, ea = world(mode="auto", COMMISSION_PER_LOT="US500=7", PROTECTION_TIMEOUT_S="12")
    out = plan_on_save(ANALYSIS, ctx)
    order = ctx.channel.read_message(f"instructions/{out.plan_number}")
    assert {k: order[k] for k in ("spread_max_price", "spread_max_pct_of_risk", "max_exposed_analyses",
                                  "risk_cap_tolerance", "commission_per_lot", "contract_size", "volume_min",
                                  "volume_step", "protection_timeout_s")} == {
        "spread_max_price": "1.0", "spread_max_pct_of_risk": "10", "max_exposed_analyses": "3",
        "risk_cap_tolerance": "0.05", "commission_per_lot": "7", "contract_size": "1", "volume_min": "0.1",
        "volume_step": "0.1", "protection_timeout_s": "12"}
