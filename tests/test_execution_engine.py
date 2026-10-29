"""
tests/test_execution_engine.py — orquestación de las órdenes (spec 003, T21, T35 a T39).

T21: la lectura de la hora UTC de Windows con `powershell.exe`, reemplazada por una función: los tests nunca la llaman.
T25: activo verificado (contrato y reloj del banco), con `status.json` de prueba en `tmp_path`.
"""
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from core.execution_rules import REASON_CLOCK_NOT_VERIFIED, REASON_SYMBOL_NOT_VERIFIED
from tools.execution_channel import FileChannel
from tools.execution_engine import (
    WINDOWS_UTC_COMMAND,
    parse_dotnet_utc,
    read_windows_utc,
    symbol_check,
    verified_mt5_symbols,
)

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


def test_symbols_list_follows_the_bank(bank):
    (bank / "BTCUSD" / "status.json").write_text(json.dumps({"symbol": "BTCUSD", "clock": "verified"}),
                                                 encoding="utf-8")
    assert verified_mt5_symbols(bank_root=str(bank)) == ["BTCUSD", "US500", "XAUUSD"]
