"""
core/execution_rules.py — reglas puras al enviar una orden (spec 003, RF-6, RF-7, RF-12, RF-19 a RF-28; plan.md §3.2 a
§3.5).

Toque de nivel, edad de los datos y relojes, horario de mercado, spread, cuenta demo, exposición, topes, duplicados.
Se completa en T20 a T29. Sin disco, sin consola y sin MetaTrader: cada regla recibe los datos ya leídos y devuelve
`None` (se puede seguir) o el código del motivo.

T20: "el precio ya tocó un nivel" (RF-6, plan §3.2) con las velas de 1 minuto que manda el programa automático, desde la
vela que contiene el ancla hasta ahora. En una compra hay toque si algún máximo llega al precio de validación o algún
mínimo al de invalidación; en una venta, al revés. Un toque visto es `level_already_touched` aunque falten velas. Sin
toque, la cobertura tiene que estar completa o es `touch_unknown`: un hueco es una seguidilla de minutos sin vela
mientras el mercado está abierto, y se tolera de 1 minuto (MetaTrader no crea la vela de un minuto sin ticks, y sin
ticks no hay toque). La regla vale igual al principio (del ancla a la primera vela) y al final (de la última vela a
ahora): con el mercado abierto equivale a "primera vela a no más de 1 minuto del ancla, última a no más de 2 minutos de
ahora" (plan §3.2), y no bloquea por error un ancla que cayó en la pausa diaria. Si el mercado está abierto lo dice
`is_open` (T22); sin esa función todo minuto cuenta como abierto, que es el lado seguro.

T21: edad de los datos y relojes (RF-19, plan §3.3). Edad = ahora (WSL, UTC) − `written_utc` del estado; desfase =
ahora (WSL) − hora UTC de Windows, leída aparte por `tools/execution_engine.read_windows_utc`. `stale_data` si la edad
pasa `DATA_MAX_AGE_S`, si es negativa en más de `CLOCK_SKEW_MAX_S`, si el desfase pasa `CLOCK_SKEW_MAX_S` en valor
absoluto, o si falta alguna de las dos horas (lado seguro).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Callable, Optional, Protocol, Sequence

BUY = "buy"
SELL = "sell"

REASON_LEVEL_ALREADY_TOUCHED = "level_already_touched"
REASON_TOUCH_UNKNOWN = "touch_unknown"
REASON_STALE_DATA = "stale_data"

MINUTE = timedelta(minutes=1)
MAX_HOLE_MINUTES = 1


class MinuteBar(Protocol):
    time: datetime        # apertura, UTC con zona
    high: Decimal
    low: Decimal


def floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _touched(direction: str, bar: MinuteBar, validation: Decimal, invalidation: Decimal) -> bool:
    if direction == BUY:
        return bar.high >= validation or bar.low <= invalidation
    return bar.low <= validation or bar.high >= invalidation


def _has_long_hole(minutes_with_bar: set, start: datetime, end: datetime,
                   is_open: Callable[[datetime], bool]) -> bool:
    """Si entre `start` y `end` (minutos, inclusive) hay más de `MAX_HOLE_MINUTES` minutos seguidos sin vela con el
    mercado abierto."""
    run = 0
    minute = start
    while minute <= end:
        if minute not in minutes_with_bar and is_open(minute):
            run += 1
            if run > MAX_HOLE_MINUTES:
                return True
        else:
            run = 0
        minute += MINUTE
    return False


def level_touch_reason(direction: str, validation: Decimal, invalidation: Decimal, anchor_utc: datetime,
                       now_utc: datetime, bars: Sequence[MinuteBar],
                       is_open: Optional[Callable[[datetime], bool]] = None) -> Optional[str]:
    """`level_already_touched`, `touch_unknown` o `None` (RF-6, plan §3.2)."""
    if direction not in (BUY, SELL):
        raise ValueError(f"direction {direction!r} must be buy or sell")
    start, end = floor_minute(anchor_utc), floor_minute(now_utc)
    window = [bar for bar in bars if start <= bar.time <= end]
    if any(_touched(direction, bar, validation, invalidation) for bar in window):
        return REASON_LEVEL_ALREADY_TOUCHED
    # El minuto de ahora todavía se está formando: puede no tener vela sin que falte nada.
    if _has_long_hole({bar.time for bar in window}, start, end - MINUTE, is_open or (lambda minute: True)):
        return REASON_TOUCH_UNKNOWN
    return None


# --- T21: edad de los datos y relojes (RF-19, plan §3.3) ----------------------------------------------------------------

@dataclass(frozen=True)
class DataAge:
    reason: Optional[str]          # None o stale_data
    age_s: Optional[float]         # ahora − written_utc del estado
    skew_s: Optional[float]        # ahora (WSL) − hora de Windows


def data_age_check(written_utc: Optional[datetime], now_utc: datetime, windows_utc: Optional[datetime], *,
                   max_age_s: int, max_skew_s: int) -> DataAge:
    """`stale_data` si el estado es viejo, viene del futuro o los relojes no coinciden (RF-19)."""
    age = None if written_utc is None else (now_utc - written_utc).total_seconds()
    skew = None if windows_utc is None else (now_utc - windows_utc).total_seconds()
    stale = (age is None or skew is None or age > max_age_s or age < -max_skew_s or abs(skew) > max_skew_s)
    return DataAge(REASON_STALE_DATA if stale else None, age, skew)
