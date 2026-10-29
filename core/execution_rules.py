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

T22: horario de mercado (RF-20, RF-57). Las sesiones están en hora del servidor del broker, como las informa MetaTrader
(`MON 01:05-23:15;TUE ...`, separadas por `;` o `,`; un día puede tener varias; `24:00` es el fin del día): así no se
mueven con el cambio de horario, porque el servidor cambia junto con Nueva York. La hora actual se pasa a hora del
servidor con el desfase en vivo que manda el programa automático (`server_utc_offset_s`), sin adivinar la regla de
horario de verano. Manda la sesión del estado; si falta, la de `MARKET_HOURS`. `market_closed` si el estado dice que no
se puede operar (`trade_open=0`), si la hora cae fuera de las sesiones, o si no hay horario o desfase (lado seguro).
`session_clock` arma la función `is_open` de T20.

T23: spread (RF-21, D39). Se envía solo si el spread (compra − venta, en precio) es menor o igual que el menor entre
`SPREAD_MAX_PCT_OF_RISK` % de la unidad de riesgo y el tope fijo del activo (`SPREAD_MAX_PRICE`, el percentil 99 del
pre-registro). Sin tope fijo para el activo (se mide en la Etapa 0) o sin spread, `spread_too_wide` (lado seguro).

T24: cuenta demo y contrato (RF-12, RF-22). La cuenta es la demo solo si el modo que informa el programa es `demo`, el
número es `DEMO_ACCOUNT_LOGIN` y el servidor es `DEMO_SERVER`; si algo difiere o falta, `not_demo_account`. El contrato
del activo tiene que coincidir con `config/contract_specs.py` (tamaño de contrato, lote mínimo y paso), el valor del
tick tiene que ser tick × tamaño de contrato (así se ve también un activo que no cotiza en USD, porque la tabla no
guarda la moneda del activo) y la moneda de la cuenta tiene que ser USD; si no, o si falta un dato, `contract_mismatch`.
Las dos reglas devuelven qué difiere, para el aviso.

T26: exposición (RF-23, D7, plan §3.4.5). Recibe los análisis expuestos de las cuentas de `REAL_ACCOUNTS`, como pares
(cuenta, análisis): los que tienen una posición abierta o una orden enviada sin resolver. Qué estado cuenta como
expuesto lo decide la máquina de estados (T30) y la lectura de las DBs es de T34. Varios planes del mismo análisis
cuentan una vez. Con `MAX_EXPOSED_ANALYSES` o más, `max_exposure`.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

BUY = "buy"
SELL = "sell"

REASON_LEVEL_ALREADY_TOUCHED = "level_already_touched"
REASON_TOUCH_UNKNOWN = "touch_unknown"
REASON_STALE_DATA = "stale_data"
REASON_MARKET_CLOSED = "market_closed"
REASON_SPREAD_TOO_WIDE = "spread_too_wide"
REASON_NOT_DEMO_ACCOUNT = "not_demo_account"
REASON_CONTRACT_MISMATCH = "contract_mismatch"
REASON_SYMBOL_NOT_VERIFIED = "symbol_not_verified"     # T25, en tools/execution_engine.py (lee el banco)
REASON_CLOCK_NOT_VERIFIED = "clock_not_verified"
REASON_MAX_EXPOSURE = "max_exposure"
DEMO_TRADE_MODE = "demo"
ACCOUNT_CURRENCY = "USD"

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


# --- T22: horario de mercado (RF-20, RF-57) ---------------------------------------------------------------------------

WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
Sessions = Dict[int, List[Tuple[int, int]]]     # día (0 = lunes) → [(minuto de inicio, minuto de fin)]


def _minutes(text: str) -> int:
    hours, sep, minutes = text.partition(":")
    if not sep or not hours.isdigit() or not minutes.isdigit() or len(minutes) != 2:
        raise ValueError(f"{text!r} is not HH:MM")
    value = int(hours) * 60 + int(minutes)
    if int(minutes) > 59 or value > 24 * 60:
        raise ValueError(f"{text!r} is not a time of day")
    return value


def parse_sessions(text: str) -> Sessions:
    """`MON 01:05-23:15;TUE 01:05-23:15` → sesiones por día, en hora del servidor."""
    sessions: Sessions = {}
    for part in text.replace(",", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        day, _, span = part.partition(" ")
        start, sep, end = span.strip().partition("-")
        if day not in WEEKDAYS or not sep:
            raise ValueError(f"session {part!r} must look like MON 01:05-23:15")
        start_min, end_min = _minutes(start), _minutes(end)
        if start_min >= end_min:
            raise ValueError(f"session {part!r} ends before it starts")
        sessions.setdefault(WEEKDAYS.index(day), []).append((start_min, end_min))
    if not sessions:
        raise ValueError("no sessions")
    return sessions


def session_clock(sessions_text: str, server_utc_offset_s: int) -> Callable[[datetime], bool]:
    """La función "¿el mercado está abierto en este momento UTC?" para unas sesiones y un desfase."""
    sessions = parse_sessions(sessions_text)
    offset = timedelta(seconds=server_utc_offset_s)

    def is_open(moment_utc: datetime) -> bool:
        server = moment_utc + offset
        minute = server.hour * 60 + server.minute
        return any(start <= minute < end for start, end in sessions.get(server.weekday(), ()))
    return is_open


def market_closed_reason(now_utc: datetime, *, status_sessions: Optional[str], configured_sessions: Optional[str],
                         server_utc_offset_s: Optional[int], trade_open: Optional[bool]) -> Optional[str]:
    """`market_closed` o `None` (RF-20)."""
    sessions = status_sessions or configured_sessions
    if trade_open is False or sessions is None or server_utc_offset_s is None:
        return REASON_MARKET_CLOSED
    return None if session_clock(sessions, server_utc_offset_s)(now_utc) else REASON_MARKET_CLOSED


# --- T23: spread (RF-21) ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class SpreadCheck:
    reason: Optional[str]          # None o spread_too_wide
    limit: Optional[Decimal]       # el menor de los dos topes, o None si falta el fijo


def spread_check(spread: Optional[Decimal], unit: Decimal, *, max_pct_of_risk: Decimal,
                 max_price: Optional[Decimal]) -> SpreadCheck:
    """`spread_too_wide` si el spread pasa el menor entre el % de la unidad y el tope fijo del activo (RF-21)."""
    if max_price is None:
        return SpreadCheck(REASON_SPREAD_TOO_WIDE, None)
    limit = min(unit * max_pct_of_risk / 100, max_price)
    ok = spread is not None and spread <= limit
    return SpreadCheck(None if ok else REASON_SPREAD_TOO_WIDE, limit)


# --- T24: cuenta demo y contrato (RF-12, RF-22) -----------------------------------------------------------------------

@dataclass(frozen=True)
class Check:
    reason: Optional[str]
    differences: Tuple[str, ...] = ()    # qué difiere o falta, para el aviso


def demo_account_check(*, trade_mode: Optional[str], login: Optional[str], server: Optional[str],
                       expected_login: Optional[str], expected_server: str) -> Check:
    """`not_demo_account` si el modo no es demo o el número o el servidor no son los configurados (RF-22)."""
    differences = []
    for name, value, expected in (("account_trade_mode", trade_mode, DEMO_TRADE_MODE),
                                  ("account_login", login, expected_login),
                                  ("account_server", server, expected_server)):
        if value is None or expected is None or value != expected:
            differences.append(f"{name}: {value!r} (expected {expected!r})")
    return Check(REASON_NOT_DEMO_ACCOUNT if differences else None, tuple(differences))


def contract_check(*, reported: Mapping[str, Optional[Decimal]], spec: Mapping[str, object],
                   account_currency: Optional[str]) -> Check:
    """`contract_mismatch` si el contrato que informa el programa difiere de `config/contract_specs.py` (RF-12).
    `reported`: `contract_size`, `tick_size`, `tick_value`, `volume_min`, `volume_step` del estado."""
    differences = []
    for name, spec_key in (("contract_size", "contract_size"), ("volume_min", "min_volume"),
                           ("volume_step", "volume_step")):
        value, expected = reported.get(name), spec.get(spec_key)
        if value is None or expected is None or value != expected:
            differences.append(f"{name}: {value} (expected {expected})")
    tick_size, tick_value, size = reported.get("tick_size"), reported.get("tick_value"), spec.get("contract_size")
    if tick_size is None or tick_value is None or size is None or tick_value != tick_size * size:
        differences.append(f"tick_value: {tick_value} (expected tick_size {tick_size} x contract_size {size})")
    if account_currency != ACCOUNT_CURRENCY:
        differences.append(f"currency: {account_currency!r} (expected {ACCOUNT_CURRENCY!r})")
    return Check(REASON_CONTRACT_MISMATCH if differences else None, tuple(differences))


# --- T26: exposición (RF-23) ------------------------------------------------------------------------------------------

def exposure_check(exposed: Iterable[Tuple[str, str]], *, max_exposed: int) -> Check:
    """`max_exposure` si ya hay `max_exposed` análisis distintos expuestos. `exposed`: pares (cuenta, análisis)."""
    analyses = sorted(set(exposed))
    detail = tuple(f"{account}:{trade_id[:8]}" for account, trade_id in analyses)
    return Check(REASON_MAX_EXPOSURE if len(analyses) >= max_exposed else None, detail)
