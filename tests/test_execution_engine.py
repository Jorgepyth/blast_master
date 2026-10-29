"""
tests/test_execution_engine.py — orquestación de las órdenes (spec 003, T21, T35 a T39).

T21: la lectura de la hora UTC de Windows con `powershell.exe`, reemplazada por una función: los tests nunca la llaman.
"""
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from tools.execution_engine import WINDOWS_UTC_COMMAND, parse_dotnet_utc, read_windows_utc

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
