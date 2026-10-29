"""
tools/execution_engine.py — orquestación de las órdenes (spec 003, RF-1 a RF-3, RF-14 a RF-27, RF-33, RF-53, RF-54;
plan.md §1).

Plan al guardar, modos, confirmación con ventana de 15 minutos, envío, reintentos y apagado de emergencia. Se completa
en T35 a T39.

T21: la hora UTC de Windows (RF-19, plan §3.3) se lee aparte con `powershell.exe`, al abrir blast_master y antes de
cada envío. Se toma la hora de WSL antes y después de la llamada y se usa el punto medio, para que el arranque de
PowerShell (medio segundo o más) no cuente como desfase. El comando se recibe como función: los tests nunca llaman a
PowerShell. Si la llamada falla, no hay hora de Windows y la regla da `stale_data`.
"""
import logging
import re
import subprocess
from datetime import datetime, timedelta, timezone
from typing import Callable, NamedTuple, Optional, Sequence

logger = logging.getLogger(__name__)

WINDOWS_UTC_COMMAND = ("powershell.exe", "-NoProfile", "-Command", "[DateTime]::UtcNow.ToString('o')")
_DOTNET_UTC = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?Z\Z")


class WindowsClock(NamedTuple):
    windows_utc: Optional[datetime]   # la hora de Windows, o None si no se pudo leer
    wsl_utc: datetime                 # la hora de WSL en el punto medio de la llamada


def parse_dotnet_utc(text: str) -> datetime:
    """`2026-11-02T12:45:20.1234567Z` (formato `o` de .NET, hasta 7 decimales) → hora UTC con zona."""
    match = _DOTNET_UTC.match(text.strip())
    if match is None:
        raise ValueError(f"{text!r} is not a .NET round-trip UTC time")
    moment = datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    fraction = (match.group(2) or ".")[1:]
    return moment + timedelta(microseconds=int(fraction[:6].ljust(6, "0"))) if fraction else moment


def _run_command(command: Sequence[str], timeout_s: float) -> str:
    return subprocess.run(list(command), capture_output=True, text=True, timeout=timeout_s, check=True).stdout


def read_windows_utc(*, run: Callable[[Sequence[str], float], str] = _run_command,
                     clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                     timeout_s: float = 5.0) -> WindowsClock:
    """La hora UTC de Windows y la de WSL en el mismo instante (el punto medio de la llamada)."""
    before = clock()
    try:
        output = run(WINDOWS_UTC_COMMAND, timeout_s)
        windows_utc: Optional[datetime] = parse_dotnet_utc(output)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        logger.warning("could not read the Windows UTC time: %s", e)
        windows_utc = None
    after = clock()
    return WindowsClock(windows_utc, before + (after - before) / 2)
