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

T27: topes diario y semanal (RF-24 a RF-26, D10, D19, D29, D30; plan §3.4). Día y semana son de Guatemala (UTC−6, sin
horario de verano): el día empieza a las 06:00 UTC y la semana el lunes a esa hora. Balance de referencia = balance
actual − lo que movió el balance desde el inicio del período (resultado, comisión, swap, fee y movimientos de balance
de todas las transacciones de la cuenta desde esa hora). Resultado del período = suma del resultado neto de las
operaciones del programa cuya última mitad cerró en el período, sobre el balance de referencia. Con −3% o menos en el
día, `daily_loss_cap`; con −6% o menos en la semana y sin un levantamiento vigente, `weekly_loss_cap`. Un levantamiento
vale hasta el lunes siguiente a las 00:00 de Guatemala (`next_monday_gt`). Un balance de referencia de 0 o menos cuenta
como tope alcanzado (lado seguro).

T28: duplicados (RF-27, RF-33; plan §3.5). Un análisis tiene como máximo una operación. Sus planes (`own_plans`, todos
los números de plan del análisis) bloquean un envío nuevo si hay una posición abierta o una transacción desde el ancla
con su número mágico, o un evento `placed` o `filled`, o un `sent` sin el rechazo del broker de las dos mitades. La
única excepción es ese rechazo doble sin transacción ni posición. Así, una mitad llenada cuyo evento no se llegó a
anotar (revisión 2) igual bloquea: su transacción está en el historial. El motivo es `already_processed`, el código de
la tabla de la spec para una orden ya procesada.

T29: elegibilidad (RF-2, RF-3, D35, D36). Una cuenta es real solo si su clave está en `REAL_ACCOUNTS` y su archivo de
DB es el de esa clave: así una sesión de prueba nunca envía, aunque comparta clave con una real. Si no, `test_session`
(el plan se calcula y se muestra, nunca se envía). Un análisis retroactivo o un clon con hora tipeada (los dos quedan con
`is_backdated`, `cli/main.py`) es `backdated`.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

from config.execution import decode_magic, is_own_magic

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
REASON_DAILY_LOSS_CAP = "daily_loss_cap"
REASON_WEEKLY_LOSS_CAP = "weekly_loss_cap"
REASON_ALREADY_PROCESSED = "already_processed"
REASON_TEST_SESSION = "test_session"
REASON_BACKDATED = "backdated"
GUATEMALA = timezone(timedelta(hours=-6))      # sin horario de verano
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


# --- T27: topes diario y semanal (RF-24 a RF-26; plan §3.4) -----------------------------------------------------------

class BalanceDeal(Protocol):
    time: datetime                      # UTC con zona
    profit: Optional[Decimal]
    commission: Optional[Decimal]
    swap: Optional[Decimal]
    fee: Optional[Decimal]


@dataclass(frozen=True)
class ClosedTrade:
    """Una operación del programa automático ya cerrada: la hora de cierre de cada mitad y su resultado neto
    (resultado + comisión + swap de las dos mitades, T33)."""
    plan_number: int
    close_times_utc: Tuple[datetime, ...]
    net: Decimal


def day_start_utc(now_utc: datetime) -> datetime:
    """Las 00:00 de Guatemala del día de `now_utc`, en UTC."""
    local = now_utc.astimezone(GUATEMALA)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def week_start_utc(now_utc: datetime) -> datetime:
    """El lunes a las 00:00 de Guatemala de la semana de `now_utc`, en UTC."""
    start = day_start_utc(now_utc)
    return start - timedelta(days=start.astimezone(GUATEMALA).weekday())


def next_monday_gt(moment_gt: datetime) -> datetime:
    """El lunes siguiente a las 00:00, en hora de Guatemala sin zona (el vencimiento de un levantamiento, D29)."""
    day = moment_gt.replace(hour=0, minute=0, second=0, microsecond=0)
    return day + timedelta(days=7 - day.weekday())


def _moved(deal: BalanceDeal) -> Decimal:
    return sum((value for value in (deal.profit, deal.commission, deal.swap, deal.fee) if value is not None),
               Decimal("0"))


def reference_balance(balance: Decimal, deals: Iterable[BalanceDeal], since_utc: datetime) -> Decimal:
    """El balance que había en `since_utc`: el actual menos todo lo que lo movió desde entonces (plan §3.4.1)."""
    return balance - sum((_moved(d) for d in deals if d.time >= since_utc), Decimal("0"))


@dataclass(frozen=True)
class CapsCheck:
    reason: Optional[str]               # None, daily_loss_cap o weekly_loss_cap
    day_pct: Optional[Decimal]
    week_pct: Optional[Decimal]
    day_balance: Decimal
    week_balance: Decimal
    weekly_lifted: bool


def _period_pct(trades: Sequence[ClosedTrade], start: datetime, end: datetime,
                reference: Decimal) -> Optional[Decimal]:
    if reference <= 0:
        return None
    net = sum((t.net for t in trades if start <= max(t.close_times_utc) < end), Decimal("0"))
    return net / reference * 100


def loss_caps_check(now_utc: datetime, *, balance: Decimal, deals: Sequence[BalanceDeal],
                    closed_trades: Sequence[ClosedTrade], daily_cap_pct: Decimal, weekly_cap_pct: Decimal,
                    weekly_lift_until_utc: Optional[datetime] = None) -> CapsCheck:
    """Los topes en % del balance (RF-24, RF-25). El diario manda sobre el semanal en el motivo."""
    day_start, week_start = day_start_utc(now_utc), week_start_utc(now_utc)
    day_balance = reference_balance(balance, deals, day_start)
    week_balance = reference_balance(balance, deals, week_start)
    day_pct = _period_pct(closed_trades, day_start, day_start + timedelta(days=1), day_balance)
    week_pct = _period_pct(closed_trades, week_start, week_start + timedelta(days=7), week_balance)
    lifted = weekly_lift_until_utc is not None and now_utc < weekly_lift_until_utc
    if day_pct is None or day_pct <= -daily_cap_pct:
        reason: Optional[str] = REASON_DAILY_LOSS_CAP
    elif not lifted and (week_pct is None or week_pct <= -weekly_cap_pct):
        reason = REASON_WEEKLY_LOSS_CAP
    else:
        reason = None
    return CapsCheck(reason, day_pct, week_pct, day_balance, week_balance, lifted)


# --- T28: duplicados (RF-27, RF-33; plan §3.5) ------------------------------------------------------------------------

class PlanEvent(Protocol):
    plan_number: Optional[int]
    kind: str
    half: Optional[str]


class MagicDeal(Protocol):
    ticket: int
    time: datetime                      # UTC con zona
    magic: Optional[int]


def _own_plan(magic: Optional[int], plans: set) -> Optional[Tuple[int, str]]:
    if magic is None or not is_own_magic(magic):
        return None
    try:
        plan, half = decode_magic(magic)
    except ValueError:
        return None
    return (plan, half) if plan in plans else None


def duplicate_check(own_plans: Iterable[int], *, anchor_utc: datetime, events: Iterable[PlanEvent],
                    deals: Iterable[MagicDeal], position_magics: Iterable[int] = ()) -> Check:
    """`already_processed` si el análisis ya tiene o pudo tener una operación (RF-27). `own_plans`: todos sus planes."""
    plans = set(own_plans)
    found = []
    for magic in position_magics:
        own = _own_plan(magic, plans)
        if own:
            found.append(f"open position of plan {own[0]} half {own[1]}")
    for deal in deals:
        own = _own_plan(deal.magic, plans)
        if own and deal.time >= anchor_utc:
            found.append(f"deal {deal.ticket} of plan {own[0]} half {own[1]}")
    by_plan: Dict[int, List[PlanEvent]] = {}
    for event in events:
        if event.plan_number in plans:
            by_plan.setdefault(event.plan_number, []).append(event)
    for plan, plan_events in sorted(by_plan.items()):
        kinds = {e.kind for e in plan_events}
        if kinds & {"placed", "filled"}:
            found.append(f"plan {plan} was placed")
        elif ("sent" in kinds and "send_failed" not in kinds
              and {e.half for e in plan_events if e.kind == "rejected"} != {"A", "B"}):
            found.append(f"plan {plan} was sent and not rejected on both halves")
    return Check(REASON_ALREADY_PROCESSED if found else None, tuple(found))


# --- T29: elegibilidad (RF-2, RF-3) -----------------------------------------------------------------------------------

def eligibility_reason(*, account_key: Optional[str], db_filename: Optional[str], is_backdated: Optional[bool],
                       real_accounts: Mapping[str, str]) -> Optional[str]:
    """`test_session`, `backdated` o `None`. `real_accounts`: `REAL_ACCOUNTS` (clave → archivo de la DB)."""
    if account_key is None or db_filename is None or real_accounts.get(account_key) != db_filename:
        return REASON_TEST_SESSION
    if is_backdated or is_backdated is None:
        return REASON_BACKDATED
    return None
