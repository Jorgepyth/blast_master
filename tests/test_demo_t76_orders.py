"""
tests/test_demo_t76_orders.py — las guardas y los 4 escenarios de `tools/demo_t76_orders.py` (spec 003, T76; diseño en
`specs/003-ordenes-mt5/diseno-ordenes-t76.md`). Todo contra un canal en `tmp_path`, con `FakeEA` escribiendo el estado;
sin MetaTrader, sin `.data/` y sin red.
"""
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from config.execution import BrokerAccount, load_execution_config, magic_for
from tests.fakes.fake_ea import FakeEA
from tools.demo_t76_orders import (
    GuardRefused,
    cleanup_events,
    confirm_and_write,
    live_status,
    next_free_plan,
    no_synthetic_position_open,
    plan_breakeven_missed,
    plan_broker_rejection,
    plan_duplicate_order,
    plan_single_half,
    program_stopped,
    symbol_status,
    write_instruction,
)
import tools.demo_t76_orders as demo
from tools.execution_channel import FileChannel

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
LOGIN = "53056544"

XAUUSD_STATUS = {
    "XAUUSD__bid": "3650.00", "XAUUSD__ask": "3650.20", "XAUUSD__last_tick_server": "2026-12-01T18:00:00",
    "XAUUSD__contract_size": "100", "XAUUSD__tick_value": "1", "XAUUSD__tick_size": "0.01",
    "XAUUSD__volume_min": "0.01", "XAUUSD__volume_step": "0.01", "XAUUSD__volume_max": "100",
    "XAUUSD__stops_level": "0", "XAUUSD__trade_open": "1",
}


def channel(tmp_path):
    return FileChannel(str(tmp_path / "BlastMaster" / LOGIN))


def account():
    return BrokerAccount(login=LOGIN, server="ICMarketsSC-Demo", kind="demo", mode="confirm",
                         common_files_dir=str(tmp_path_placeholder()))


def tmp_path_placeholder():
    # BrokerAccount solo necesita login/server/kind/mode para estas pruebas; common_files_dir no se usa (el canal se
    # construye aparte, con FileChannel directo sobre tmp_path).
    return "/unused"


def cfg():
    return load_execution_config({"MT5_COMMON_FILES_DIR": "/unused", "DEMO_ACCOUNT_LOGIN": LOGIN})


def ea(tmp_path, **status_overrides):
    fake = FakeEA(str(channel(tmp_path).root), clock=lambda: NOW, login=LOGIN)
    fake.write_status(**XAUUSD_STATUS, **status_overrides)
    return fake


# --- live_status: guardas de cuenta y frescura (§6.1, §6.2 del diseño) ------------------------------------------------

def test_refuses_without_any_status(tmp_path):
    with pytest.raises(GuardRefused, match="has not written any status"):
        live_status(channel(tmp_path), now=NOW, account=account())


def test_refuses_a_different_account(tmp_path):
    ea(tmp_path, account_login="99999999")
    with pytest.raises(GuardRefused, match="wrong account open"):
        live_status(channel(tmp_path), now=NOW, account=account())


def test_refuses_a_non_demo_account(tmp_path):
    ea(tmp_path, account_trade_mode="real")
    with pytest.raises(GuardRefused, match="not demo"):
        live_status(channel(tmp_path), now=NOW, account=account())


def test_refuses_a_stale_status(tmp_path):
    fake = FakeEA(str(channel(tmp_path).root), clock=lambda: NOW - timedelta(seconds=120), login=LOGIN)
    fake.write_status(**XAUUSD_STATUS)
    with pytest.raises(GuardRefused, match="s old"):
        live_status(channel(tmp_path), now=NOW, account=account())


def test_a_fresh_demo_status_is_accepted(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    assert status.account_login == LOGIN and status.account_trade_mode == "demo"


# --- symbol_status: guarda de mercado abierto (§6.6) -------------------------------------------------------------------

def test_refuses_a_closed_market(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    status.symbols["XAUUSD"] = status.symbols["XAUUSD"].__class__(
        **{**status.symbols["XAUUSD"].__dict__, "trade_open": False})
    with pytest.raises(GuardRefused, match="market is closed"):
        symbol_status(status, "XAUUSD")


def test_refuses_a_symbol_without_live_quote(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    with pytest.raises(GuardRefused, match="not in the program's symbol list"):
        symbol_status(status, "USTEC")


# --- no_synthetic_position_open: guarda §6.7 ---------------------------------------------------------------------------

def test_refuses_a_reserved_plan_with_an_open_position(tmp_path):
    ea(tmp_path, position__1__ticket="1", position__1__magic=str(magic_for(998_000_002, "A")),
       position__1__symbol="XAUUSD", position__1__side="buy", position__1__volume="0.01", position__1__price_open="3650",
       position__1__sl="3600", position__1__tp="3700")
    status = live_status(channel(tmp_path), now=NOW, account=account())
    with pytest.raises(GuardRefused, match="already has an open position"):
        no_synthetic_position_open(status, 998_000_002)


def test_accepts_when_the_reserved_plan_has_no_open_position(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    no_synthetic_position_open(status, 998_000_002)  # no lanza


# --- next_free_plan: un plan usado una vez queda already_processed para siempre; un reintento pide uno nuevo ------------

def test_next_free_plan_is_the_preferred_one_when_nothing_used_it(tmp_path):
    assert next_free_plan(channel(tmp_path), 998_000_004) == 998_000_004


def test_next_free_plan_skips_a_number_already_in_processing(tmp_path):
    processing = os.path.join(channel(tmp_path).root, "processing")
    os.makedirs(processing, exist_ok=True)
    open(os.path.join(processing, "998000004.txt"), "w").close()
    assert next_free_plan(channel(tmp_path), 998_000_004) == 998_000_005


def test_next_free_plan_skips_a_number_still_in_instructions(tmp_path):
    instructions = os.path.join(channel(tmp_path).root, "instructions")
    os.makedirs(instructions, exist_ok=True)
    open(os.path.join(instructions, "998000004.txt"), "w").close()
    assert next_free_plan(channel(tmp_path), 998_000_004) == 998_000_005


def test_next_free_plan_skips_several_used_numbers_in_a_row(tmp_path):
    processing = os.path.join(channel(tmp_path).root, "processing")
    os.makedirs(processing, exist_ok=True)
    for n in (998_000_004, 998_000_005, 998_000_006):
        open(os.path.join(processing, f"{n}.txt"), "w").close()
    assert next_free_plan(channel(tmp_path), 998_000_004) == 998_000_007


def test_next_free_plan_refuses_past_the_reserved_range(tmp_path):
    processing = os.path.join(channel(tmp_path).root, "processing")
    os.makedirs(processing, exist_ok=True)
    open(os.path.join(processing, "998000099.txt"), "w").close()
    with pytest.raises(GuardRefused, match="no free reserved plan number left"):
        next_free_plan(channel(tmp_path), 998_000_099)


# --- Los 4 escenarios: cada uno produce los campos esperados -----------------------------------------------------------

def test_duplicate_order_keeps_the_real_trade_id_with_a_reserved_plan_number(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_duplicate_order(status, plan_number=998_000_001, trade_id="real-trade-id-of-plan-1000012",
                                       symbol="XAUUSD", side="buy", now=NOW, account=account(), cfg=cfg())
    assert instruction.plan_number == 998_000_001
    assert instruction.trade_id == "real-trade-id-of-plan-1000012"
    assert instruction.stop < instruction.tp_a  # niveles del lado correcto: esta prueba no es sobre eso


def test_broker_rejection_puts_the_stop_on_the_wrong_side_of_a_buy(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_broker_rejection(status, plan_number=998_000_002, now=NOW, account=account(), cfg=cfg())
    assert instruction.plan_number == 998_000_002
    assert instruction.side == "buy"
    assert instruction.stop > Decimal("3650.20")  # el ask: en una compra, el stop nunca va arriba


def test_single_half_puts_only_tp_b_on_the_wrong_side(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_single_half(status, plan_number=998_000_003, now=NOW, account=account(), cfg=cfg())
    assert instruction.plan_number == 998_000_003
    assert instruction.stop < Decimal("3650.20") < instruction.tp_a  # A: del lado correcto
    assert instruction.tp_b < Decimal("3650.20")                     # B: del lado que no corresponde


def test_breakeven_missed_has_a_near_first_target_matching_the_stop_distance(tmp_path):
    """tp_a consistente con el stop (RF-9/RF-31: el programa recalcula el primer objetivo a una unidad de ganancia,
    |entry-stop|, sin pasar tp_b) y tp_b lejos, para que la B no alcance su propio objetivo junto con la A."""
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_breakeven_missed(status, plan_number=998_000_004, now=NOW, account=account(), cfg=cfg())
    assert instruction.plan_number == 998_000_004
    assert instruction.side == "buy"
    entry = Decimal("3650.20")
    assert instruction.tp_a - entry == 3
    assert entry - instruction.stop == 3
    assert instruction.tp_b - entry == 20


def test_breakeven_missed_sell_has_the_near_target_and_the_stop_on_the_mirrored_sides(tmp_path):
    """--side sell (2026-12-04): la misma prueba, pero con el objetivo abajo y el stop arriba; favorece una A que
    llegue primero cuando el precio está bajando."""
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_breakeven_missed(status, plan_number=998_000_004, side="sell", now=NOW, account=account(),
                                        cfg=cfg())
    assert instruction.side == "sell"
    entry = Decimal("3650.00")  # bid
    assert entry - instruction.tp_a == 3
    assert instruction.stop - entry == 3
    assert entry - instruction.tp_b == 20


# --- confirm_and_write: sin --apply no escribe; con --apply, solo si se escribe APPLY -----------------------------------

def test_without_apply_nothing_is_written(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_broker_rejection(status, plan_number=998_000_002, now=NOW, account=account(), cfg=cfg())
    lines = []
    written = confirm_and_write(channel(tmp_path), instruction, apply=False, now=NOW, cfg=cfg(), out=lines.append)
    assert written is False
    assert channel(tmp_path).read_message(f"instructions/{instruction.plan_number}") is None
    assert any("dry run" in line for line in lines)


def test_with_apply_but_the_wrong_word_nothing_is_written(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_broker_rejection(status, plan_number=998_000_002, now=NOW, account=account(), cfg=cfg())
    written = confirm_and_write(channel(tmp_path), instruction, apply=True, now=NOW, cfg=cfg(),
                                read_confirmation=lambda prompt: "yes", out=lambda line: None)
    assert written is False
    assert channel(tmp_path).read_message(f"instructions/{instruction.plan_number}") is None


def test_with_apply_and_the_word_apply_it_writes(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_broker_rejection(status, plan_number=998_000_002, now=NOW, account=account(), cfg=cfg())
    written = confirm_and_write(channel(tmp_path), instruction, apply=True, now=NOW, cfg=cfg(),
                                read_confirmation=lambda prompt: "APPLY", out=lambda line: None)
    assert written is True
    fields = channel(tmp_path).read_message(f"instructions/{instruction.plan_number}")
    assert fields is not None and fields["trade_id"] == "demo-t76-broker-rejection"


def test_write_instruction_rejects_an_already_expired_order(tmp_path):
    ea(tmp_path)
    status = live_status(channel(tmp_path), now=NOW, account=account())
    instruction = plan_broker_rejection(status, plan_number=998_000_002, now=NOW - timedelta(hours=1), account=account(), cfg=cfg())
    with pytest.raises(ValueError, match="would expire"):
        write_instruction(channel(tmp_path), instruction, now=NOW, cfg=cfg())


# --- cleanup_events: archiva solo las líneas de los planes reservados -------------------------------------------------

def test_cleanup_archives_only_reserved_plan_lines(tmp_path):
    fake = ea(tmp_path)
    fake.emit("placed", plan=1000012)
    fake.emit("not_placed", plan=998_000_002, reason="rejected")
    fake.emit("rejected", plan=998_000_002, half="A", reason="TRADE_RETCODE_INVALID_STOPS")
    archive_dir = tmp_path / "archives"
    archived = cleanup_events(channel(tmp_path), day=f"{NOW:%Y%m%d}", archive_dir=str(archive_dir))
    assert archived == 2
    with open(os.path.join(channel(tmp_path).root, "events", f"{NOW:%Y%m%d}.log"), encoding="ascii") as f:
        remaining = f.readlines()
    assert len(remaining) == 1 and "plan=1000012" in remaining[0]
    backups = sorted(archive_dir.glob("events_*_pre_cleanup_*.log"))
    synthetic_files = sorted(archive_dir.glob("events_*_synthetic_*.log"))
    assert len(backups) == 1 and len(synthetic_files) == 1
    with open(backups[0], encoding="ascii") as f:
        assert len(f.readlines()) == 3  # el backup tiene las 3 líneas originales, intacto


def test_cleanup_does_nothing_without_reserved_plan_lines(tmp_path):
    fake = ea(tmp_path)
    fake.emit("placed", plan=1000012)
    archive_dir = tmp_path / "archives"
    archived = cleanup_events(channel(tmp_path), day=f"{NOW:%Y%m%d}", archive_dir=str(archive_dir))
    assert archived == 0
    assert not archive_dir.exists() or not list(archive_dir.iterdir())


def test_cleanup_with_no_events_file_does_nothing(tmp_path):
    ea(tmp_path)
    archive_dir = tmp_path / "archives"
    assert cleanup_events(channel(tmp_path), day="20260101", archive_dir=str(archive_dir)) == 0


# --- cleanup con fecha y con el programa detenido (U8) ----------------------------------------------------------------

DEC_01 = datetime(2026, 12, 1, 16, 17, tzinfo=timezone.utc)
DEC_04 = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)


def _events_on(tmp_path, when, lines):
    fake = FakeEA(str(channel(tmp_path).root), clock=lambda: when, login=LOGIN)
    for kind, plan in lines:
        fake.emit(kind, plan=plan)
    return os.path.join(channel(tmp_path).root, "events", f"{when:%Y%m%d}.log")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.readlines()


def test_cleanup_of_a_past_day_touches_only_that_file(tmp_path):
    dec01 = _events_on(tmp_path, DEC_01, [("placed", 1000012), ("placed", 998_000_001), ("stop", 998_000_001)])
    dec04 = _events_on(tmp_path, DEC_04, [("placed", 998_000_004)])
    before_04 = _read(dec04)
    archived = cleanup_events(channel(tmp_path), day="20261201", archive_dir=str(tmp_path / "archives"))
    assert archived == 2
    remaining = _read(dec01)
    assert len(remaining) == 1 and "plan=1000012" in remaining[0]
    assert _read(dec04) == before_04


def _run_cleanup(tmp_path, monkeypatch, argv):
    monkeypatch.setattr(demo, "channel_for", lambda account=None: channel(tmp_path))
    monkeypatch.setattr(demo, "ROOT_DIR", str(tmp_path / "root"))
    return demo.main(["cleanup", *argv])


def test_cleanup_with_two_dates_keeps_every_other_line_as_in_the_backup(tmp_path, monkeypatch):
    dec01 = _events_on(tmp_path, DEC_01, [("placed", 1000012), ("placed", 998_000_001), ("filled", 1000012),
                                          ("stop", 998_000_002)])
    dec04 = _events_on(tmp_path, DEC_04, [("placed", 998_000_004), ("placed", 1000013)])
    FakeEA(str(channel(tmp_path).root), clock=lambda: DEC_04, login=LOGIN).write_status()   # estado viejo
    assert _run_cleanup(tmp_path, monkeypatch, ["--date", "20261201", "--date", "20261204"]) == 0
    archives = tmp_path / "root" / ".data" / "archives"
    for path, day in ((dec01, "20261201"), (dec04, "20261204")):
        backup, = archives.glob(f"events_{LOGIN}_{day}_pre_cleanup_*.log")
        synthetic, = archives.glob(f"events_{LOGIN}_{day}_synthetic_*.log")
        original = _read(backup)
        assert _read(path) == [line for line in original if "plan=998" not in line]
        assert _read(synthetic) == [line for line in original if "plan=998" in line]


def test_cleanup_refuses_while_the_program_is_running(tmp_path, monkeypatch, capsys):
    dec01 = _events_on(tmp_path, DEC_01, [("placed", 998_000_001)])
    before = _read(dec01)
    FakeEA(str(channel(tmp_path).root), clock=lambda: datetime.now(timezone.utc), login=LOGIN).write_status()
    assert _run_cleanup(tmp_path, monkeypatch, ["--date", "20261201"]) == 1
    assert "still running" in capsys.readouterr().err
    assert _read(dec01) == before
    assert not (tmp_path / "root").exists()


def test_cleanup_rejects_a_malformed_date(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        _run_cleanup(tmp_path, monkeypatch, ["--date", "2026-12-01"])


def test_program_stopped_accepts_no_status_and_an_old_one(tmp_path):
    program_stopped(channel(tmp_path), now=NOW)
    FakeEA(str(channel(tmp_path).root), clock=lambda: NOW - timedelta(seconds=60), login=LOGIN).write_status()
    program_stopped(channel(tmp_path), now=NOW)


def test_program_stopped_refuses_a_status_written_seconds_ago(tmp_path):
    FakeEA(str(channel(tmp_path).root), clock=lambda: NOW - timedelta(seconds=10), login=LOGIN).write_status()
    with pytest.raises(GuardRefused, match="still running"):
        program_stopped(channel(tmp_path), now=NOW)
