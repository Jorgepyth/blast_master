"""
tests/test_execution_engine_plan.py — el plan al guardar con el programa falso (spec 003, T35 a T37; RF-1 a RF-3,
RF-14).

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
from tests.fakes.fake_ea import FakeEA, candles_from
from tools.database import init_db
from tools.execution_channel import FileChannel
from tools.execution_engine import (
    ANXIETY_JUSTIFICATION_FROM,
    EngineContext,
    SavedAnalysis,
    WindowsClock,
    confirm_plan,
    decline_plan,
    expire_confirmation,
    plan_on_save,
)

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


ANALYSIS = SavedAnalysis(trade_id=TRADE, asset="US500", market_bias="Bearish", validation_price=Decimal("7640"),
                         invalidation_price=Decimal("7726"), created_at=datetime(2026, 11, 2, 6, 45, 21),
                         analysis_start_time=datetime(2026, 11, 2, 6, 34, 25), is_backdated=False)


@pytest.fixture
def world(tmp_path):
    """Un mundo de prueba: la cuenta del diario, el banco, el canal y el programa falso."""
    data = tmp_path / "data"
    data.mkdir()
    engine = init_db(f"sqlite:///{data / DB}")
    bank = tmp_path / "bank" / "US500"
    bank.mkdir(parents=True)
    (bank / "status.json").write_text(json.dumps({"symbol": "US500", "clock": "verified"}), encoding="utf-8")
    clock = Clock(datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC))

    def make(mode="suggest", account_key="001", db_filename=DB, channel=True, **env):
        cfg = load_execution_config({"EXECUTION_MODE": mode, "COMMISSION_PER_LOT": "0", "SPREAD_MAX_PRICE": "US500=1.0",
                                     "DEMO_ACCOUNT_LOGIN": "1234544", "MT5_COMMON_FILES_DIR": str(tmp_path / "common"),
                                     **env})
        account = broker_account_from_config(cfg)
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
    (event,) = world.events()
    assert (event["plan_number"], event["kind"], event["source"]) == (out.plan_number, "confirmed", "blast_master")
    assert json.loads(event["payload"]) == {"anxiety_level": 2, "justification": None}
    assert event["event_uid"].startswith("bm-")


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
    assert json.loads(world.events()[-1]["payload"])["anxiety_level"] == 5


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
