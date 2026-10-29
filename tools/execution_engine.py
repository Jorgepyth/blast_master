"""
tools/execution_engine.py — orquestación de las órdenes (spec 003, RF-1 a RF-3, RF-14 a RF-27, RF-33, RF-53, RF-54;
plan.md §1).

Plan al guardar, modos, confirmación con ventana de 15 minutos, envío, reintentos y apagado de emergencia. Se completa
en T35 a T39.

T21: la hora UTC de Windows (RF-19, plan §3.3) se lee aparte con `powershell.exe`, al abrir blast_master y antes de
cada envío. Se toma la hora de WSL antes y después de la llamada y se usa el punto medio, para que el arranque de
PowerShell (medio segundo o más) no cuente como desfase. El comando se recibe como función: los tests nunca llaman a
PowerShell. Si la llamada falla, no hay hora de Windows y la regla da `stale_data`.

T25: un activo se puede operar si tiene símbolo de MetaTrader (`MT5_SYMBOL_MAP`), contrato `VERIFICADO` en
`config/contract_specs.py` (`tools.pnl_calculator.resolve_spec`) y reloj verificado en el banco de velas
(`tools.auto_resolution.bank_clock_reason`, el `status.json` de su carpeta); si no, `symbol_not_verified` o
`clock_not_verified` (RF-7, D5). La lista de los que pasan es la que va a `symbols.txt` (T15).
"""
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable, List, Mapping, NamedTuple, Optional, Sequence

from config import auto_resolution as ar_cfg
from core.execution_rules import REASON_CLOCK_NOT_VERIFIED, REASON_SYMBOL_NOT_VERIFIED
from tools.auto_resolution import bank_clock_reason
from tools.pnl_calculator import UnknownSymbolError, UnverifiedSymbolError, resolve_spec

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


# --- T25: activo verificado (RF-7) ------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SymbolCheck:
    asset: str
    mt5_symbol: Optional[str]
    reason: Optional[str]          # None, symbol_not_verified o clock_not_verified
    detail: str = ""


def symbol_check(asset: str, *, bank_root: Optional[str] = None,
                 symbol_map: Optional[Mapping[str, str]] = None) -> SymbolCheck:
    """Si el activo de la DB (`XAUUSDT.P`, `US100`, ...) se puede operar."""
    symbol = (ar_cfg.MT5_SYMBOL_MAP if symbol_map is None else symbol_map).get(asset)
    if symbol is None:
        return SymbolCheck(asset, None, REASON_SYMBOL_NOT_VERIFIED, "no MetaTrader symbol in MT5_SYMBOL_MAP")
    try:
        resolve_spec(asset)
    except (UnknownSymbolError, UnverifiedSymbolError) as e:
        return SymbolCheck(asset, symbol, REASON_SYMBOL_NOT_VERIFIED, str(e))
    clock = bank_clock_reason(os.path.join(ar_cfg.CANDLE_BANK_DIR if bank_root is None else bank_root, symbol))
    if clock is not None:
        return SymbolCheck(asset, symbol, REASON_CLOCK_NOT_VERIFIED, clock)
    return SymbolCheck(asset, symbol, None)


def verified_mt5_symbols(assets: Optional[Iterable[str]] = None, *, bank_root: Optional[str] = None,
                         symbol_map: Optional[Mapping[str, str]] = None) -> List[str]:
    """Los símbolos de MetaTrader de los activos que se pueden operar, para `symbols.txt`. Por defecto, todos los de
    `MT5_SYMBOL_MAP`."""
    symbol_map = ar_cfg.MT5_SYMBOL_MAP if symbol_map is None else symbol_map
    checks = (symbol_check(asset, bank_root=bank_root, symbol_map=symbol_map)
              for asset in (symbol_map if assets is None else assets))
    return sorted({check.mt5_symbol for check in checks if check.reason is None})
