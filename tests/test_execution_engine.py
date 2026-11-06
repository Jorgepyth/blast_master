"""
tests/test_execution_engine.py — orquestación de las órdenes (spec 003, T21, T35 a T39).

T21: la lectura de la hora UTC de Windows con `powershell.exe`, reemplazada por una función: los tests nunca la llaman.
T25: activo verificado (contrato y reloj del banco), con `status.json` de prueba en `tmp_path`.
T32b: el registro de las etapas (la Etapa 0 derivada, las revisiones de la Etapa 1, las órdenes conciliadas).
"""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from config.execution import load_execution_config
from core.execution_rules import REASON_CLOCK_NOT_VERIFIED, REASON_SYMBOL_NOT_VERIFIED
from tools.execution_channel import FileChannel
from tools.execution_engine import (
    WINDOWS_UTC_COMMAND,
    current_stage,
    parse_dotnet_utc,
    read_windows_utc,
    reconciled_orders_without_diff,
    reviewed_plans_in_a_row,
    stage0_missing,
    symbol_check,
    verified_mt5_symbols,
)
from tools.execution_store import AccountRows, StoredEvent, append_control

UTC = timezone.utc


def ticking_clock(start, step_s):
    state = {"now": start}

    def clock():
        current = state["now"]
        state["now"] += timedelta(seconds=step_s)
        return current
    return clock


def test_reads_windows_time_and_uses_the_midpoint():
    calls = []

    def run(command, timeout_s):
        calls.append((tuple(command), timeout_s))
        return "2026-11-02T12:45:20.4567891Z\r\n"

    clock = ticking_clock(datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC), 0.8)   # la llamada tarda 0.8 s
    result = read_windows_utc(run=run, clock=clock)
    assert result.windows_utc == datetime(2026, 11, 2, 12, 45, 20, 456789, tzinfo=UTC)
    assert result.wsl_utc == datetime(2026, 11, 2, 12, 45, 20, 400000, tzinfo=UTC)
    assert calls == [(WINDOWS_UTC_COMMAND, 5.0)]


@pytest.mark.parametrize("error", [FileNotFoundError("powershell.exe"), subprocess.TimeoutExpired("x", 5),
                                   subprocess.CalledProcessError(1, "x")])
def test_failed_call_gives_no_windows_time(error):
    def run(command, timeout_s):
        raise error

    result = read_windows_utc(run=run, clock=ticking_clock(datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC), 0.1))
    assert result.windows_utc is None and result.wsl_utc is not None


def test_garbage_output_gives_no_windows_time():
    result = read_windows_utc(run=lambda c, t: "Access denied", clock=lambda: datetime(2026, 11, 2, tzinfo=UTC))
    assert result.windows_utc is None


@pytest.mark.parametrize("text, expected", [
    ("2026-11-02T12:45:20Z", datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC)),
    ("2026-11-02T12:45:20.1Z", datetime(2026, 11, 2, 12, 45, 20, 100000, tzinfo=UTC)),
    ("2026-11-02T12:45:20.1234567Z", datetime(2026, 11, 2, 12, 45, 20, 123456, tzinfo=UTC)),
])
def test_parse_dotnet_utc(text, expected):
    assert parse_dotnet_utc(text) == expected


@pytest.mark.parametrize("text", ["2026-11-02T12:45:20", "2026-11-02T12:45:20+00:00", ""])
def test_parse_dotnet_utc_refuses_other_formats(text):
    with pytest.raises(ValueError):
        parse_dotnet_utc(text)


# --- T25: activo verificado -------------------------------------------------------------------------------------------

def write_bank_status(bank_root, symbol, clock):
    folder = bank_root / symbol
    folder.mkdir(parents=True)
    (folder / "status.json").write_text(json.dumps({"symbol": symbol, "clock": clock}), encoding="utf-8")


@pytest.fixture
def bank(tmp_path):
    root = tmp_path / "candle_bank"
    write_bank_status(root, "XAUUSD", "verified")
    write_bank_status(root, "US500", "verified")
    write_bank_status(root, "BTCUSD", "clock_misaligned")
    return root                                          # USTEC sin status.json: nunca se verificó


@pytest.mark.parametrize("asset, symbol", [("XAUUSDT.P", "XAUUSD"), ("US500", "US500")])
def test_verified_asset(bank, asset, symbol):
    check = symbol_check(asset, bank_root=str(bank))
    assert (check.mt5_symbol, check.reason) == (symbol, None)


@pytest.mark.parametrize("asset, symbol, detail", [
    ("BTCUSDT.P", "BTCUSD", "clock_misaligned"),
    ("US100", "USTEC", "clock_unverified"),
])
def test_clock_not_verified(bank, asset, symbol, detail):
    check = symbol_check(asset, bank_root=str(bank))
    assert (check.mt5_symbol, check.reason, check.detail) == (symbol, REASON_CLOCK_NOT_VERIFIED, detail)


def test_asset_without_metatrader_symbol(bank):
    check = symbol_check("EURUSD", bank_root=str(bank))
    assert (check.mt5_symbol, check.reason) == (None, REASON_SYMBOL_NOT_VERIFIED)


def test_asset_with_unverified_contract(bank, unverified_symbol):
    write_bank_status(bank, "TESTUNV", "verified")
    check = symbol_check("TESTUNV", bank_root=str(bank), symbol_map={"TESTUNV": "TESTUNV"})
    assert check.reason == REASON_SYMBOL_NOT_VERIFIED and "NO VERIFICADO" in check.detail


def test_asset_in_the_map_but_not_in_the_contract_table(bank):
    write_bank_status(bank, "EURUSD", "verified")
    check = symbol_check("EURUSD", bank_root=str(bank), symbol_map={"EURUSD": "EURUSD"})
    assert check.reason == REASON_SYMBOL_NOT_VERIFIED


def test_builds_the_symbols_list(bank, tmp_path):
    symbols = verified_mt5_symbols(bank_root=str(bank))
    assert symbols == ["US500", "XAUUSD"]
    channel = FileChannel(str(tmp_path / "channel"))
    channel.write_symbols(symbols, written_utc=datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC))
    assert channel.read_message("symbols")["symbols"] == "US500,XAUUSD"


def test_the_symbols_command_writes_the_verified_list(bank, tmp_path, monkeypatch, capsys):
    """T60: `python -m tools.execution_channel symbols` escribe `symbols.txt` sin abrir blast_master."""
    from config.execution import BrokerAccount
    from tools import execution_channel, execution_engine
    monkeypatch.setattr(execution_engine.ar_cfg, "CANDLE_BANK_DIR", str(bank))
    account = BrokerAccount(login="1234544", server="ICMarketsSC-Demo", kind="demo", mode="off",
                            common_files_dir=str(tmp_path / "common"))
    now = datetime(2026, 11, 2, 12, 45, 20, tzinfo=UTC)
    assert execution_channel.main(["symbols"], account=account, now_utc=now) == 0
    assert "symbols.txt: US500, XAUUSD" in capsys.readouterr().out
    written = FileChannel.for_account(account).read_message("symbols")
    assert written == {"written_utc": "2026-11-02T12:45:20Z", "symbols": "US500,XAUUSD"}


def test_symbols_list_follows_the_bank(bank):
    (bank / "BTCUSD" / "status.json").write_text(json.dumps({"symbol": "BTCUSD", "clock": "verified"}),
                                                 encoding="utf-8")
    assert verified_mt5_symbols(bank_root=str(bank)) == ["BTCUSD", "US500", "XAUUSD"]


# --- T32b: el registro de las etapas ----------------------------------------------------------------------------------

SYMBOLS = {"US500": "US500", "XAUUSDT.P": "XAUUSD"}
STAGE0_ENV = {"COMMISSION_PER_LOT": "US500=0; XAUUSD=0", "SPREAD_MAX_PRICE": "US500=1.0; XAUUSD=0.5",
              "MARKET_HOURS": "US500=MON 01:05-23:15; XAUUSD=MON 01:05-23:58"}


def repo(tmp_path, preregistration=True, addendum=True):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    if preregistration:
        (root / "docs" / "preregistro-ordenes-demo.md").write_text("# Pre-registro\n", encoding="utf-8")
    text = "## Adenda (2026-11-15, RF-58)\n" if addendum else "# Reglas\n"
    (root / "docs" / "p0-reglas-opcion2.md").write_text(text, encoding="utf-8")
    return str(root)


def missing(tmp_path, env=STAGE0_ENV, **docs):
    return stage0_missing(load_execution_config(env), repo_root=repo(tmp_path, **docs), symbol_map=SYMBOLS)


def test_stage_0_complete(tmp_path):
    assert missing(tmp_path) == []


@pytest.mark.parametrize("change, item", [
    (dict(COMMISSION_PER_LOT="US500=0"), "COMMISSION_PER_LOT XAUUSD"),
    (dict(SPREAD_MAX_PRICE="US500=1.0"), "SPREAD_MAX_PRICE XAUUSD"),
    (dict(MARKET_HOURS="XAUUSD=MON 01:05-23:58"), "MARKET_HOURS US500"),
])
def test_stage_0_incomplete_by_configuration(tmp_path, change, item):
    assert missing(tmp_path, env=dict(STAGE0_ENV, **change)) == [item]


def test_stage_0_needs_the_two_documents(tmp_path):
    assert missing(tmp_path, preregistration=False, addendum=False) == [
        "docs/preregistro-ordenes-demo.md", "RF-58 addendum in docs/p0-reglas-opcion2.md"]


def review(matches, plan=1000001):
    return {"kind": "plan_review", "plan_number": plan, "matches": matches}


def reviews(matches, plans):
    return [review(matches, 1000000 + n) for n in plans]


def test_ten_reviews_in_a_row():
    assert reviewed_plans_in_a_row(reviews(True, range(1, 11))) == 10


def test_a_difference_restarts_the_count():
    assert reviewed_plans_in_a_row(reviews(True, range(1, 7)) + [review(False, 1000007)] + reviews(True, range(8, 12))) == 4
    assert reviewed_plans_in_a_row([{"kind": "kill_switch"}, review(True)]) == 1


def event(plan, kind):
    return StoredEvent(f"{plan}-{kind}", plan, "t", "blast_master", kind, datetime(2026, 11, 2, tzinfo=UTC), None, {})


def test_reconciled_orders_count_only_without_differences():
    rows = {"000": AccountRows(events=[event(1, "reconciled"), event(2, "reconcile_mismatch"),
                                       event(3, "reconcile_mismatch"), event(3, "reconciled")]),
            "001": AccountRows(events=[event(1000001, "reconciled"), event(1000002, "filled")])}
    assert reconciled_orders_without_diff(rows) == 2


def test_current_stage_with_the_records(tmp_path):
    data = str(tmp_path / "data")
    root = repo(tmp_path)
    cfg = load_execution_config(STAGE0_ENV)
    stage = current_stage(data, cfg=cfg, repo_root=root, symbol_map=SYMBOLS, real_accounts={})
    assert stage.stage == 1 and stage.criteria[0].detail == "0/10"
    for n in range(10):
        append_control("plan_review", at=datetime(2026, 11, 10, 9, n), data_dir=data, plan_number=1000001 + n,
                       matches=True, note=None)
    assert current_stage(data, cfg=cfg, repo_root=root, symbol_map=SYMBOLS, real_accounts={}).stage == 2


def test_current_stage_shows_what_stage_0_is_missing(tmp_path):
    stage = current_stage(str(tmp_path / "data"), cfg=load_execution_config({}), repo_root=repo(tmp_path),
                          symbol_map=SYMBOLS, real_accounts={})
    assert stage.stage == 0 and stage.criteria[0].detail.startswith("missing: COMMISSION_PER_LOT US500, SPREAD_MAX_PRICE US500")



def test_the_stage_1_count_is_of_distinct_plans():
    """D32: 10 planes distintos seguidos. Anotar otra vez un plan no suma; una diferencia vuelve a cero."""
    from tools.execution_engine import reviewed_plans_in_a_row
    review = lambda plan, ok=True: {"kind": "plan_review", "plan_number": plan, "matches": ok}  # noqa: E731
    assert reviewed_plans_in_a_row([review(1), review(1)]) == 1
    assert reviewed_plans_in_a_row([review(1), review(2000001), review(1), review(1000001)]) == 3
    assert reviewed_plans_in_a_row([review(1), review(2), review(3, ok=False), review(4)]) == 1
