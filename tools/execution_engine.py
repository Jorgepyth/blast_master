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

T35: el plan al guardar (`plan_on_save`, RF-1 a RF-3, RF-14). En `off` no calcula ni guarda nada. En los demás modos
calcula el plan con todas las reglas, en este orden: elegibilidad (`test_session`, `backdated`), dirección y niveles sin
precio (`choppy`, `no_levels`), activo verificado; el estado del programa (`stale_data` si no hay canal o estado, edad
y relojes, cuenta demo, contrato, mercado); el cálculo (entrada al precio de compra o venta, niveles contra la entrada,
objetivos, tamaño, spread, orden límite en paralelo); y lo que pide datos al programa (toque desde el ancla, exposición
de todas las cuentas, topes con las transacciones, duplicados, apagado de emergencia). Queda el primer motivo; el
cálculo sigue mientras haya datos, así el plan se muestra completo aunque no se pueda enviar (RF-2), pero los pedidos
al programa se saltean cuando ya hay un motivo. En `suggest`, sin otro motivo, `suggest_mode`. Cada cálculo se guarda
en `order_plan` (`tools/execution_store.insert_plan`). La comisión por lote es obligatoria fuera de `off`
(`ExecutionConfigError`): se carga en la Etapa 0. Las horas de la DB son de Guatemala sin zona; las reglas trabajan en
UTC con zona.

T36: el modo `confirm` (RF-15, RF-16, RF-18). `confirm_plan` recalcula todo con el precio de ese momento en un plan
nuevo (`on_confirm`); el stop y el precio de validación no cambian porque salen del análisis. Pasados
`CONFIRM_WINDOW_MIN` desde el guardado registra `confirmation_expired` y no calcula. Pide el nivel de ansiedad (1 a 5);
desde `ANXIETY_JUSTIFICATION_FROM` (4, el mismo umbral que `cli/main.ANXIETY_GATE_THRESHOLD`) la justificación es
obligatoria, sin bloquear el envío; los dos quedan en un evento `confirmed` del plan, para la fila del Tactical Audit
(T49). `decline_plan` registra `declined_by_operator`. Los eventos de blast_master llevan `event_uid` `bm-<uuid4>`.

T37: el envío (RF-19, RF-21, RF-28, RF-33). `send_plan` escribe la orden (`Channel.write_instruction`, T14) y registra
`sent` con su vencimiento. `confirm_plan` envía al confirmar; `plan_on_save` en `auto` envía al guardar si no hay
motivo. `send_with_retries` (para `auto`) recalcula en un plan `retry` ante `stale_data` o `spread_too_wide`, esperando
`ACCOUNT_STATUS_INTERVAL_S` entre intentos (lo que tarda un estado fresco), hasta que se envía o se cierra la ventana.
`retry_rejected` vuelve a intentar cuando el broker rechazó las dos mitades del último envío, dentro de la ventana; la
regla de duplicados (T28) decide si se puede.

T38: `load_saved_analysis` lee el análisis de `unified_department` y `build_context` arma el contexto con la
configuración del `.env`, para el proceso de fondo (`tools/execution_worker.py`) y el gancho del wizard (T41).

T39: apagado de emergencia y pausa semanal (RF-25, RF-53, RF-54). `set_kill_switch` escribe o borra la bandera, lo
anota en el registro de control y, al encender, cancela con un evento `kill_switch` los planes que esperan confirmación o
envío en todas las cuentas de `REAL_ACCOUNTS` y en la activa. `send_plan` vuelve a mirar la bandera justo antes de
escribir: si se encendió después del cálculo, no envía y deja el evento `kill_switch`. `lift_weekly_pause` anota el
levantamiento con su motivo, válido hasta el lunes siguiente a las 00:00 de Guatemala; `live_caps` calcula los topes
en vivo (estado y transacciones del programa, operaciones cerradas de todas las cuentas), para saber si hay una pausa.

U6 (sección O, propuesta §6.3): `PlanOutcome` trae, como campos y solo para mostrar, la edad del estado de MetaTrader,
si el mercado está abierto, el tope de spread que aplicó la regla, la exposición, el resultado del día y de la semana con
sus topes, el apagado de emergencia, el riesgo configurado, el tamaño del contrato, la comisión, y del análisis
`market_bias` y `calc_edge`. Las reglas y el cálculo no cambian: los campos se llenan donde ya se medían.

T41, T32b: `current_stage` arma la etapa (T32) con lo registrado (plan T31): la Etapa 0 sale de la configuración
(`COMMISSION_PER_LOT`, `SPREAD_MAX_PRICE` y `MARKET_HOURS` de cada símbolo) y de los dos documentos (el pre-registro y
la adenda de RF-58, que la cita); la Etapa 1, de los `plan_review` del registro de control (los seguidos sin
diferencias desde el último que difirió); la Etapa 2, de las órdenes conciliadas sin diferencias en las DBs (T49) y de
las pruebas `stage2_test`. Mientras falte algo, `auto` trabaja como `confirm` (RF-60).

T43: la verificación al abrir (RF-40 a RF-42). `run_opening_check` corre `opening_check` en un hilo con tiempo máximo
(`STATUS_CHECK_TIMEOUT_S`); el informe se llena paso a paso, así que si se vence se muestra lo que haya y el menú sale
igual. Pasos: estado del programa (`program offline`) y bandera; ingesta de eventos (T40); los planes de todas las
cuentas, cerrando con `confirmation_expired` los que pasaron la ventana (RF-42) y armando una línea por análisis que no
esté cerrado y conciliado (los `not sent` solo de las últimas `UNRECONCILED_AFTER_H` horas); las alertas sobre las
posiciones (T31); y los topes en vivo, si el programa está en línea.

U2 (sección O, propuesta §6.1): además de `lines`, que queda igual, el informe trae una fila por análisis
(`PlanRow`: cuenta, activo, dirección, plan, estado, sección, si es urgente, niveles, hora y resultado de cada mitad
cerrada), los datos del encabezado (edad del estado, frenos, topes) y los avisos técnicos agrupados por causa
(`problem_groups`). Solo presentación: los estados, las reglas y el envío no cambian.

U4: cada ítem de `needs_reason` trae además lo que muestra la tarjeta de la intervención (`manual_card_facts`): las
intervenciones sin motivo del plan (`ManualTouch`), los niveles y el tamaño del plan, y `market_bias`, `calc_edge` y la
hora del guardado del análisis. `record_manual_reason` no cambia: usa solo la cuenta, el análisis y el plan.

T44: `record_manual_reason` anota el motivo de una intervención manual (RF-43) como evento `manual_reason` en la DB de
la cuenta de esa operación; con el motivo, la máquina de estados deja de pedirlo. Un motivo vacío no anota nada.
"""
import json
import logging
import os
import re
import sqlite3
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple, Set

from sqlalchemy.orm import Session

from config import auto_resolution as ar_cfg
from config.contract_specs import CONTRACT_SPECS, SYMBOL_ALIASES
from config.execution import (BrokerAccount, ChannelNotConfigured, ExecutionConfig, ExecutionConfigError, decode_magic,
                              is_own_magic)
from tools.execution_channel import FileChannel
from core import execution_rules as rules
from core import order_plan
from core.execution_rules import REASON_CLOCK_NOT_VERIFIED, REASON_SYMBOL_NOT_VERIFIED
from core.execution_status import analysis_state
from core.outcome_metrics import analysis_anchor
from tools.auto_resolution import bank_clock_reason
from tools.execution_channel import (
    AccountStatus,
    Channel,
    ChannelFileError,
    Instruction,
    RequestFailed,
    ResponseTimeout,
    checked_expiry,
    utc_text,
)
from tools.database import OrderEvent, OrderPlan, UnifiedDepartment, init_db
from tools.execution_store import (
    CONTROL_GOLDEN_MASTER_PASSED,
    CONTROL_KILL_SWITCH,
    CONTROL_PLAN_REVIEW,
    CONTROL_STAGE2_TEST,
    CONTROL_WEEKLY_PAUSE_LIFTED,
    append_control,
    closed_trades,
    exposed_analyses,
    insert_event,
    insert_plan,
    plan_record,
    read_accounts,
    read_control_log,
)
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


def write_symbols_list(channel: Channel, *, now_utc: datetime, bank_root: Optional[str] = None,
                       symbol_map: Optional[Mapping[str, str]] = None) -> List[str]:
    """Escribe `symbols.txt` con los activos verificados (T25): los que el programa informa en su estado (T60). Lo
    llaman la verificación al abrir y `python -m tools.execution_channel symbols`. Devuelve la lista."""
    symbols = verified_mt5_symbols(bank_root=bank_root, symbol_map=symbol_map)
    channel.write_symbols(symbols, written_utc=now_utc)
    return symbols


# --- T35: plan al guardar (RF-1 a RF-3, RF-14) ------------------------------------------------------------------------

REASON_SUGGEST_MODE = "suggest_mode"
REASON_GOLDEN_MASTER_PENDING = "golden_master_pending"
MODES_THAT_PLAN = ("suggest", "confirm", "auto")
SENDING_MODES = ("confirm", "auto")


def golden_master_passed(data_dir: Optional[str] = None) -> bool:
    """Si el registro de control tiene un golden master aprobado (RF-61, T37b; lo deja T67)."""
    return any(e["kind"] == CONTROL_GOLDEN_MASTER_PASSED for e in read_control_log(data_dir))


def gt_to_utc(moment: datetime) -> datetime:
    """Hora de Guatemala sin zona (la de la DB) → UTC con zona."""
    if moment.tzinfo is not None:
        raise ValueError(f"{moment!r}: DB times are Guatemala local time without a zone")
    return moment.replace(tzinfo=rules.GUATEMALA).astimezone(timezone.utc)


def utc_to_gt(moment: datetime) -> datetime:
    return moment.astimezone(rules.GUATEMALA).replace(tzinfo=None)


@dataclass(frozen=True)
class SavedAnalysis:
    """Lo que el plan necesita del análisis recién guardado (`unified_department`)."""
    trade_id: str
    asset: str
    market_bias: str
    validation_price: Optional[Decimal]
    invalidation_price: Optional[Decimal]
    created_at: datetime                       # Guatemala, sin zona
    analysis_start_time: Optional[datetime]    # Guatemala, sin zona
    is_backdated: bool
    calc_edge: Optional[Decimal] = None        # solo para mostrar (U6); el plan no lo usa


@dataclass
class EngineContext:
    """Todo lo que el motor usa de afuera; los tests lo arman con el programa falso y DBs en `tmp_path`."""
    cfg: ExecutionConfig
    account: BrokerAccount
    channel: Optional[Channel]                 # None si el canal no está configurado
    session: Session                           # la DB de la cuenta del diario activa
    account_key: str
    db_filename: str
    data_dir: str                              # ACCOUNTS_DATA_DIR: las otras cuentas y el registro de control
    bank_root: str
    real_accounts: Mapping[str, str] = field(default_factory=lambda: dict(ar_cfg.REAL_ACCOUNTS))
    symbol_map: Mapping[str, str] = field(default_factory=lambda: dict(ar_cfg.MT5_SYMBOL_MAP))
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    sleep: Callable[[float], None] = time.sleep
    windows_clock: Callable[[], "WindowsClock"] = read_windows_utc
    request_timeout_s: float = 10.0


@dataclass
class PlanOutcome:
    """El resultado de un cálculo: el motivo (o None) y los valores que se pudieron calcular, para mostrar."""
    mode: str
    reason: Optional[str] = None
    detail: str = ""
    plan_number: Optional[int] = None
    symbol: Optional[str] = None               # el de MetaTrader
    direction: Optional[str] = None
    entry: Optional[Decimal] = None
    stop: Optional[Decimal] = None
    tp_a: Optional[Decimal] = None
    tp_b: Optional[Decimal] = None
    unit: Optional[Decimal] = None
    volume_total: Optional[Decimal] = None
    volume_half: Optional[Decimal] = None
    balance: Optional[Decimal] = None
    spread: Optional[Decimal] = None
    shadow_limit_entry: Optional[Decimal] = None
    anchor_utc: Optional[datetime] = None
    caps: Dict[str, Any] = field(default_factory=dict)
    # Los niveles del análisis que este cálculo juzgó: se guardan en `order_plan` junto con el detalle del motivo, para
    # poder ver después por qué un plan no salió aunque el análisis se corrija.
    validation_price: Optional[Decimal] = None
    invalidation_price: Optional[Decimal] = None
    # U6 (sección O, propuesta §6.3): lo que la pantalla del plan muestra, como campos. Solo presentación: el cálculo y
    # las reglas no los leen. None = no se llegó a medir (por ejemplo, sin estado del programa).
    market_bias: Optional[str] = None          # del análisis (INV-4: nunca el P0 sistemático)
    calc_edge: Optional[Decimal] = None
    status_age_s: Optional[float] = None       # edad del estado de MetaTrader al calcular
    market_open: Optional[bool] = None
    spread_max: Optional[Decimal] = None       # el tope de spread que aplicó la regla (RF-21)
    exposed: Optional[int] = None              # análisis expuestos de todas las cuentas, y el máximo (RF-23)
    max_exposed: Optional[int] = None
    day_pct: Optional[Decimal] = None          # resultado del día y de la semana, en % del balance (RF-24, RF-25)
    week_pct: Optional[Decimal] = None
    daily_cap_pct: Optional[Decimal] = None
    weekly_cap_pct: Optional[Decimal] = None
    kill_switch: Optional[bool] = None
    risk_pct: Optional[Decimal] = None         # el riesgo configurado (RF-10)
    contract_size: Optional[Decimal] = None    # para los escenarios en USD
    commission_per_lot: Optional[Decimal] = None

    def fail(self, reason: Optional[str], detail: str = "") -> None:
        if reason is not None and self.reason is None:
            self.reason, self.detail = reason, detail


@dataclass(frozen=True)
class LiveMark:
    """El precio vivo de un activo, tal como lo informó MetaTrader en su último estado."""
    symbol: str                   # el de MetaTrader
    price: Decimal                # el precio de venta (bid): es el de las velas del banco, así que cuadra con ellas
    at_gt: datetime               # cuándo escribió el programa ese estado, en Guatemala y sin zona


def read_live_mark_price(asset: str, *, channel: Optional[Channel], symbol_map: Mapping[str, str], now_utc: datetime,
                         max_age_s: int, max_skew_s: int) -> Tuple[Optional[LiveMark], str]:
    """`(LiveMark, "")` con el precio vivo de `asset`, o `(None, motivo)` si no hay uno confiable. Sirve de Mark Price al
    guardar un análisis: solo lee el estado del programa automático (nunca escribe ni envía), y nunca levanta. Un
    estado más viejo que `max_age_s` (o del futuro más allá de `max_skew_s`) no sirve: el precio ya no es el de ahora."""
    if channel is None:
        return None, "the channel with MetaTrader is not configured"
    symbol = symbol_map.get(asset)
    if symbol is None:
        return None, f"{asset} has no MetaTrader symbol"
    try:
        status = channel.read_status()
    except ChannelFileError as e:
        return None, f"status file unusable: {e}"
    if status is None or status.written_utc is None:
        return None, "the program has not written a status yet"
    age = status.age_seconds(now_utc)
    if age > max_age_s or age < -max_skew_s:
        return None, f"MetaTrader data is {age:.0f} s old (limit {max_age_s} s)"
    reported = status.symbols.get(symbol)
    if reported is None or reported.bid is None or reported.bid <= 0:
        return None, f"no price for {symbol} in the status"
    return LiveMark(symbol=symbol, price=reported.bid, at_gt=utc_to_gt(status.written_utc)), ""


def _spec_for(asset: str) -> Mapping[str, Any]:
    return CONTRACT_SPECS.get(SYMBOL_ALIASES.get(asset, asset), {})


def _read_status(ctx: EngineContext, out: PlanOutcome) -> Optional[AccountStatus]:
    if ctx.channel is None:
        out.fail(rules.REASON_STALE_DATA, "the channel with MetaTrader is not configured")
        return None
    try:
        status = ctx.channel.read_status()
    except ChannelFileError as e:
        out.fail(rules.REASON_STALE_DATA, f"status file unusable: {e}")
        return None
    if status is None:
        out.fail(rules.REASON_STALE_DATA, "the program has not written a status yet")
    return status


def _check_status(ctx: EngineContext, status: AccountStatus, symbol: str, analysis: SavedAnalysis,
                  out: PlanOutcome, now: datetime) -> None:
    windows = ctx.windows_clock()
    age = rules.data_age_check(status.written_utc, now, windows.windows_utc, max_age_s=ctx.cfg.data_max_age_s,
                               max_skew_s=ctx.cfg.clock_skew_max_s)
    out.status_age_s = age.age_s
    out.fail(age.reason, f"status age {age.age_s} s, clock skew {age.skew_s} s")
    demo = rules.demo_account_check(trade_mode=status.account_trade_mode, login=status.account_login,
                                    server=status.account_server, expected_login=ctx.account.login,
                                    expected_server=ctx.account.server)
    out.fail(demo.reason, "; ".join(demo.differences))
    reported = status.symbols.get(symbol)
    values = {name: getattr(reported, name, None) for name in ("contract_size", "tick_size", "tick_value",
                                                               "volume_min", "volume_step")}
    contract = rules.contract_check(reported=values, spec=_spec_for(analysis.asset), account_currency=status.currency)
    out.fail(contract.reason, "; ".join(contract.differences))
    closed = rules.market_closed_reason(
        now, status_sessions=getattr(reported, "sessions", None),
        configured_sessions=ctx.cfg.market_hours.get(symbol), server_utc_offset_s=status.server_utc_offset_s,
        trade_open=getattr(reported, "trade_open", None))
    out.market_open = closed is None
    out.fail(closed)


def _calculate(ctx: EngineContext, status: AccountStatus, symbol: str, analysis: SavedAnalysis,
               out: PlanOutcome) -> None:
    reported = status.symbols.get(symbol)
    if reported is None or reported.bid is None or reported.ask is None or status.balance is None:
        out.fail(rules.REASON_STALE_DATA, f"no price or balance for {symbol}")
        return
    out.entry = order_plan.entry_price_for(out.direction, reported.bid, reported.ask)
    out.spread, out.balance = reported.spread, status.balance
    check = order_plan.check_direction_and_levels(analysis.market_bias, analysis.validation_price,
                                                  analysis.invalidation_price, out.entry)
    out.fail(check.reason, f"entry {out.entry}, validation {analysis.validation_price}, "
                           f"invalidation {analysis.invalidation_price}")
    if check.reason is not None:
        return
    targets = order_plan.compute_targets(out.direction, out.entry, analysis.validation_price,
                                         analysis.invalidation_price)
    out.stop, out.tp_a, out.tp_b, out.unit = targets.stop, targets.tp_a, targets.tp_b, targets.unit
    spec = _spec_for(analysis.asset)
    sizing = order_plan.compute_size(out.entry, out.stop, balance=status.balance, risk_pct=ctx.cfg.risk_pct,
                                     contract_size=spec["contract_size"],
                                     commission_per_lot=ctx.cfg.commission_per_lot[symbol],
                                     min_volume=spec["min_volume"], volume_step=spec["volume_step"])
    out.volume_total, out.volume_half = sizing.volume_total, sizing.volume_half
    out.fail(sizing.reason, f"{sizing.risk_money} USD at risk, {sizing.risk_per_lot} USD per lot")
    spread = rules.spread_check(out.spread, out.unit, max_pct_of_risk=ctx.cfg.spread_max_pct_of_risk,
                                max_price=ctx.cfg.spread_max_price.get(symbol))
    out.spread_max = spread.limit
    out.fail(spread.reason, f"spread {out.spread}, limit {spread.limit}")
    if reported.tick_size:
        out.shadow_limit_entry = order_plan.shadow_limit_entry(out.entry, analysis.validation_price,
                                                               analysis.invalidation_price,
                                                               tick_size=reported.tick_size)


def _weekly_lift_until(ctx: EngineContext) -> Optional[datetime]:
    lifts = [e for e in read_control_log(ctx.data_dir) if e["kind"] == CONTROL_WEEKLY_PAUSE_LIFTED]
    return gt_to_utc(datetime.fromisoformat(lifts[-1]["valid_until"])) if lifts else None


def fresh_rows(ctx: EngineContext) -> Dict[str, Any]:
    """Las filas de las cuentas de `REAL_ACCOUNTS` después de ingerir los eventos del programa (revisión A1): la
    exposición, los topes y los duplicados nunca se calculan sin los eventos que el programa ya escribió."""
    from tools.execution_reconcile import ingest_events
    if ctx.channel is not None:
        accounts = dict(ctx.real_accounts)
        accounts.setdefault(ctx.account_key, ctx.db_filename)
        ingest_events(ctx.channel, accounts, data_dir=ctx.data_dir, sessions={ctx.account_key: ctx.session})
    return read_accounts(ctx.real_accounts, data_dir=ctx.data_dir)


def live_plan_numbers(positions: Sequence[Any], deals: Sequence[Any] = ()) -> FrozenSet[int]:
    """Los planes con una posición abierta o una transacción propia, por su número mágico, tengan eventos o no
    (revisión A1). Los números ajenos o mal formados no cuentan."""
    plans = set()
    for magic in [p.magic for p in positions] + [d.magic for d in deals]:
        if magic and is_own_magic(magic):
            try:
                plans.add(decode_magic(magic)[0])
            except ExecutionConfigError:
                continue
    return frozenset(plans)


def _caps(ctx: EngineContext, balance: Decimal, deals: Sequence[Any], rows: Mapping[str, Any],
          now: datetime) -> rules.CapsCheck:
    week_start = rules.week_start_utc(now)
    return rules.loss_caps_check(now, balance=balance, deals=[d for d in deals if d.time >= week_start],
                                 closed_trades=closed_trades(rows, now_utc=now, cfg=ctx.cfg),
                                 daily_cap_pct=ctx.cfg.daily_loss_cap_pct, weekly_cap_pct=ctx.cfg.weekly_loss_cap_pct,
                                 weekly_lift_until_utc=_weekly_lift_until(ctx))


def _ask_the_program(ctx: EngineContext, status: AccountStatus, symbol: str, analysis: SavedAnalysis,
                     out: PlanOutcome, now: datetime) -> None:
    """Las reglas que piden datos al programa o leen las otras cuentas."""
    wait = dict(timeout_s=ctx.request_timeout_s, clock=ctx.clock, sleep=ctx.sleep)
    reported = status.symbols.get(symbol)
    sessions = getattr(reported, "sessions", None) or ctx.cfg.market_hours.get(symbol)
    is_open = (rules.session_clock(sessions, status.server_utc_offset_s)
               if sessions and status.server_utc_offset_s is not None else None)
    try:
        candles = ctx.channel.request_candles(symbol, rules.floor_minute(out.anchor_utc), now, **wait)
        week_start = rules.week_start_utc(now)
        deals = ctx.channel.request_deals(min(week_start, out.anchor_utc), **wait)
    except (ResponseTimeout, RequestFailed, ChannelFileError) as e:
        out.fail(rules.REASON_TOUCH_UNKNOWN, f"the program did not answer: {e}")
        return
    out.fail(rules.level_touch_reason(out.direction, analysis.validation_price, analysis.invalidation_price,
                                      out.anchor_utc, now, candles, is_open=is_open),
             f"from anchor {out.anchor_utc:%Y-%m-%d %H:%M}Z to {now:%H:%M}Z: validation "
             f"{analysis.validation_price}, invalidation {analysis.invalidation_price}")
    if out.reason is not None:
        return
    rows = fresh_rows(ctx)
    exposure = rules.exposure_check(exposed_analyses(rows, now_utc=now, cfg=ctx.cfg,
                                                     live_plans=live_plan_numbers(status.positions, deals)),
                                    max_exposed=ctx.cfg.max_exposed_analyses)
    out.fail(exposure.reason, ", ".join(exposure.differences))
    out.exposed = len(exposure.differences)
    caps = _caps(ctx, status.balance, deals, rows, now)
    out.day_pct, out.week_pct = caps.day_pct, caps.week_pct
    out.caps = {"day_pct": None if caps.day_pct is None else str(caps.day_pct.quantize(Decimal("0.01"))),
                "week_pct": None if caps.week_pct is None else str(caps.week_pct.quantize(Decimal("0.01"))),
                "exposed": len(exposure.differences), "weekly_lifted": caps.weekly_lifted,
                "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    out.fail(caps.reason, f"day {out.caps['day_pct']}%, week {out.caps['week_pct']}%")
    own = rows.get(ctx.account_key)
    own_plans = [p["plan_number"] for p in own.plans if p["trade_id"] == analysis.trade_id] if own else []
    own_events = [e for e in own.events if e.trade_id == analysis.trade_id] if own else []
    duplicate = rules.duplicate_check(own_plans, anchor_utc=out.anchor_utc, events=own_events, deals=deals,
                                      position_magics=[p.magic for p in status.positions])
    out.fail(duplicate.reason, "; ".join(duplicate.differences))
    out.kill_switch = ctx.channel.kill_switch_on()
    if out.kill_switch:
        out.fail("kill_switch")


def compute_plan(analysis: SavedAnalysis, ctx: EngineContext, *, mode: str) -> PlanOutcome:
    """El plan con todas las reglas, sin guardarlo."""
    now = ctx.clock()
    out = PlanOutcome(mode=mode, validation_price=analysis.validation_price,
                      invalidation_price=analysis.invalidation_price, market_bias=analysis.market_bias,
                      calc_edge=analysis.calc_edge, max_exposed=ctx.cfg.max_exposed_analyses,
                      daily_cap_pct=ctx.cfg.daily_loss_cap_pct, weekly_cap_pct=ctx.cfg.weekly_loss_cap_pct,
                      risk_pct=ctx.cfg.risk_pct)
    out.anchor_utc = gt_to_utc(analysis_anchor(analysis.analysis_start_time, analysis.created_at,
                                               analysis.is_backdated))
    out.fail(rules.eligibility_reason(account_key=ctx.account_key, db_filename=ctx.db_filename,
                                      is_backdated=analysis.is_backdated, real_accounts=ctx.real_accounts))
    if mode in SENDING_MODES and not golden_master_passed(ctx.data_dir):
        out.fail(REASON_GOLDEN_MASTER_PENDING, "no approved golden master yet (RF-61, T67)")
    out.direction = order_plan.direction_for(analysis.market_bias)
    if out.direction is None:
        out.fail(order_plan.REASON_CHOPPY)
        return out
    if analysis.validation_price is None or analysis.invalidation_price is None:
        out.fail(order_plan.REASON_NO_LEVELS)
        return out
    checked = symbol_check(analysis.asset, bank_root=ctx.bank_root, symbol_map=ctx.symbol_map)
    out.symbol = checked.mt5_symbol
    out.fail(checked.reason, checked.detail)
    if out.symbol is None or checked.reason == REASON_SYMBOL_NOT_VERIFIED:
        return out
    if out.symbol not in ctx.cfg.commission_per_lot:
        raise ExecutionConfigError(f"COMMISSION_PER_LOT must be set for {out.symbol} before planning its orders "
                                   "(stage 0, T70)")
    out.commission_per_lot = ctx.cfg.commission_per_lot[out.symbol]
    out.contract_size = _spec_for(analysis.asset).get("contract_size")
    status = _read_status(ctx, out)
    if status is None:
        return out
    _check_status(ctx, status, out.symbol, analysis, out, now)
    _calculate(ctx, status, out.symbol, analysis, out)
    if out.reason is None:
        _ask_the_program(ctx, status, out.symbol, analysis, out, now)
    return out


def save_plan(outcome: PlanOutcome, analysis: SavedAnalysis, ctx: EngineContext, *, kind: str) -> PlanOutcome:
    """Guarda el cálculo en `order_plan` y le pone su número."""
    saved_gt = utc_to_gt(ctx.clock())
    plan = insert_plan(
        ctx.session, account_key=ctx.account_key, trade_id=analysis.trade_id, kind=kind, mode=outcome.mode,
        created_at=saved_gt, anchor_at=utc_to_gt(outcome.anchor_utc), saved_at=analysis.created_at,
        symbol=outcome.symbol, direction=outcome.direction, entry_ref=outcome.entry, stop=outcome.stop,
        tp_a=outcome.tp_a, tp_b=outcome.tp_b, unit=outcome.unit, volume_total=outcome.volume_total,
        volume_half=outcome.volume_half, balance_used=outcome.balance, risk_pct=ctx.cfg.risk_pct,
        commission_per_lot=ctx.cfg.commission_per_lot.get(outcome.symbol or ""), spread_at_calc=outcome.spread,
        reason=outcome.reason, detail=outcome.detail or None,
        validation_price=outcome.validation_price, invalidation_price=outcome.invalidation_price,
        caps_snapshot=json.dumps(outcome.caps, sort_keys=True), shadow_limit_entry=outcome.shadow_limit_entry)
    outcome.plan_number = plan.plan_number
    return outcome


class AutoNotAllowed(RuntimeError):
    """`auto` sin los criterios de la Etapa 2 (RF-60): el motor no envía en ese modo."""


def allowed_mode(ctx: EngineContext) -> Tuple[str, Optional[str]]:
    """El modo con el que trabaja el motor y el aviso, si cambió: `auto` sin la Etapa 2 cumplida trabaja como `confirm`
    (RF-60). Está en el motor y no solo en el CLI, así ningún camino envía en `auto` antes de tiempo (revisión M2)."""
    if ctx.cfg.mode != "auto":
        return ctx.cfg.mode, None
    from core.execution_status import effective_mode
    return effective_mode("auto", current_stage(ctx.data_dir, cfg=ctx.cfg, symbol_map=ctx.symbol_map,
                                                real_accounts=ctx.real_accounts))


def plan_on_save(analysis: SavedAnalysis, ctx: EngineContext) -> Optional[PlanOutcome]:
    """El plan al guardar un análisis (RF-1). `None` en `off`: no calcula ni guarda nada (RF-14). `auto` sin la Etapa 2
    trabaja como `confirm` (RF-60)."""
    mode, _ = allowed_mode(ctx)
    if mode not in MODES_THAT_PLAN:
        return None
    outcome = compute_plan(analysis, ctx, mode=mode)
    if mode == "suggest":
        outcome.fail(REASON_SUGGEST_MODE)
    save_plan(outcome, analysis, ctx, kind="on_save")
    if mode == "auto" and outcome.reason is None:
        send_plan(outcome, analysis, ctx)
    return outcome


# --- T36: modo confirm (RF-15, RF-16, RF-18) --------------------------------------------------------------------------

ANXIETY_JUSTIFICATION_FROM = 4
EVENT_CONFIRMED = "confirmed"
EVENT_CONFIRMATION_EXPIRED = "confirmation_expired"
EVENT_DECLINED = "declined_by_operator"


def record_event(ctx: EngineContext, plan_number: int, trade_id: str, kind: str, *, half: Optional[str] = None,
                 payload: Optional[Mapping[str, Any]] = None) -> None:
    """Un evento de blast_master en `order_event`."""
    insert_event(ctx.session, event_uid=f"bm-{uuid.uuid4()}", plan_number=plan_number, trade_id=trade_id,
                 source="blast_master", kind=kind, at_utc=ctx.clock(), half=half, payload=payload)


def latest_plan(ctx: EngineContext, trade_id: str) -> Optional[OrderPlan]:
    return (ctx.session.query(OrderPlan).filter(OrderPlan.trade_id == trade_id).order_by(OrderPlan.id.desc())
            .first())


def confirmation_deadline(analysis: SavedAnalysis, cfg: ExecutionConfig) -> datetime:
    """Guardado + `CONFIRM_WINDOW_MIN`, en UTC (RF-16)."""
    return gt_to_utc(analysis.created_at) + timedelta(minutes=cfg.confirm_window_min)


def _close_waiting_plan(ctx: EngineContext, analysis: SavedAnalysis, kind: str) -> PlanOutcome:
    plan = latest_plan(ctx, analysis.trade_id)
    if plan is None:
        raise ValueError(f"analysis {analysis.trade_id} has no plan to close")
    already = ctx.session.query(OrderEvent).filter(OrderEvent.trade_id == analysis.trade_id,
                                                   OrderEvent.kind.in_((EVENT_CONFIRMATION_EXPIRED, EVENT_DECLINED)))
    if already.first() is None:
        record_event(ctx, plan.plan_number, analysis.trade_id, kind)
    return PlanOutcome(mode="confirm", reason=kind, plan_number=plan.plan_number)


def expire_confirmation(analysis: SavedAnalysis, ctx: EngineContext) -> PlanOutcome:
    """Cierra un plan que esperaba confirmación con `confirmation_expired` (RF-16, RF-42)."""
    return _close_waiting_plan(ctx, analysis, EVENT_CONFIRMATION_EXPIRED)


def decline_plan(analysis: SavedAnalysis, ctx: EngineContext) -> PlanOutcome:
    """El operador rechazó el plan (RF-16)."""
    return _close_waiting_plan(ctx, analysis, EVENT_DECLINED)


def check_anxiety(anxiety_level: int, justification: Optional[str]) -> Optional[str]:
    """El nivel de ansiedad (1 a 5) y, desde 4, la justificación obligatoria (RF-18). Devuelve la justificación."""
    if isinstance(anxiety_level, bool) or not isinstance(anxiety_level, int) or not 1 <= anxiety_level <= 5:
        raise ValueError(f"anxiety level {anxiety_level!r} must be 1 to 5")
    text = (justification or "").strip()
    if anxiety_level >= ANXIETY_JUSTIFICATION_FROM and not text:
        raise ValueError(f"anxiety level {anxiety_level} needs a justification (RF-18)")
    return text or None


def confirm_plan(analysis: SavedAnalysis, ctx: EngineContext, *, anxiety_level: int,
                 justification: Optional[str] = None) -> PlanOutcome:
    """El operador confirmó: recalcula con el precio de ahora y deja el plan listo para enviar (RF-15)."""
    if ctx.clock() > confirmation_deadline(analysis, ctx.cfg):
        return expire_confirmation(analysis, ctx)
    justification = check_anxiety(anxiety_level, justification)
    outcome = save_plan(compute_plan(analysis, ctx, mode="confirm"), analysis, ctx, kind="on_confirm")
    if outcome.reason is None:
        record_event(ctx, outcome.plan_number, analysis.trade_id, EVENT_CONFIRMED,
                     payload={"anxiety_level": anxiety_level, "justification": justification})
        send_plan(outcome, analysis, ctx)
    return outcome


# --- T37: envío y reintentos (RF-19, RF-21, RF-33) --------------------------------------------------------------------

EVENT_SENT = "sent"
EVENT_SEND_FAILED = "send_failed"
RETRY_ON = frozenset({rules.REASON_STALE_DATA, rules.REASON_SPREAD_TOO_WIDE})


def send_plan(outcome: PlanOutcome, analysis: SavedAnalysis, ctx: EngineContext) -> Optional[datetime]:
    """Registra `sent` y escribe la orden de un plan sin motivo. Devuelve el vencimiento de la orden, o `None` si el
    apagado de emergencia se encendió después del cálculo (y entonces `outcome.reason` pasa a `kill_switch`).
    Revisión M1: `sent` va antes del archivo, así una orden escrita nunca queda sin anotar; si la escritura falla y la
    orden no quedó en el canal, se anota `send_failed` y el error sigue."""
    if outcome.reason is not None or outcome.plan_number is None:
        raise ValueError(f"plan {outcome.plan_number} cannot be sent: {outcome.reason}")
    if ctx.channel is None or ctx.account.login is None:
        raise ChannelNotConfigured("the channel with MetaTrader is not configured")
    now = ctx.clock()
    if ctx.channel.kill_switch_on():                 # se encendió después del cálculo (RF-53)
        record_event(ctx, outcome.plan_number, analysis.trade_id, EVENT_KILL_SWITCH)
        outcome.reason = EVENT_KILL_SWITCH
        return None
    spec = _spec_for(analysis.asset)
    instruction = Instruction(
        plan_number=outcome.plan_number, trade_id=analysis.trade_id, account_login=ctx.account.login,
        symbol=outcome.symbol, side=outcome.direction, volume_half=outcome.volume_half, stop=outcome.stop,
        tp_a=outcome.tp_a, tp_b=outcome.tp_b, level_validation=analysis.validation_price,
        level_invalidation=analysis.invalidation_price, anchor_utc=outcome.anchor_utc,
        saved_utc=gt_to_utc(analysis.created_at), risk_pct=ctx.cfg.risk_pct, balance_used=outcome.balance,
        caps_checked_utc=datetime.strptime(outcome.caps["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc),
        spread_max_price=ctx.cfg.spread_max_price[outcome.symbol],
        spread_max_pct_of_risk=ctx.cfg.spread_max_pct_of_risk, max_exposed_analyses=ctx.cfg.max_exposed_analyses,
        risk_cap_tolerance=ctx.cfg.risk_cap_tolerance,
        commission_per_lot=ctx.cfg.commission_per_lot[outcome.symbol],
        contract_size=spec["contract_size"], volume_min=spec["min_volume"], volume_step=spec["volume_step"],
        protection_timeout_s=ctx.cfg.protection_timeout_s)
    expires = checked_expiry(instruction, now, ctx.cfg)
    record_event(ctx, outcome.plan_number, analysis.trade_id, EVENT_SENT, payload={"expires_utc": utc_text(expires)})
    try:
        ctx.channel.write_instruction(instruction, written_utc=now, cfg=ctx.cfg)
    except Exception as e:
        if _instruction_landed(ctx, outcome.plan_number):
            logging.warning("plan %s: the instruction was written although the write reported %s", outcome.plan_number, e)
            return expires
        try:
            record_event(ctx, outcome.plan_number, analysis.trade_id, EVENT_SEND_FAILED,
                         payload={"error": f"{type(e).__name__}: {e}"})
        except Exception:  # noqa: BLE001 -- queda el `sent`: el lado seguro (cuenta como enviada hasta vencer)
            logging.exception("plan %s: send_failed could not be recorded", outcome.plan_number)
        raise
    return expires


def _instruction_landed(ctx: EngineContext, plan_number: int) -> bool:
    """Si la orden quedó en el canal pese al error (una rota también cuenta: el programa la rechaza con su motivo)."""
    try:
        return ctx.channel.read_message(f"instructions/{plan_number}") is not None
    except ChannelFileError:
        return True


def send_with_retries(analysis: SavedAnalysis, ctx: EngineContext, *, kind: str = "retry") -> PlanOutcome:
    """Modo `auto`: calcula y envía; ante `stale_data` o `spread_too_wide` espera un estado fresco y vuelve a
    intentar, hasta enviar o hasta que se cierre la ventana (RF-19, RF-21). Sin la Etapa 2, `AutoNotAllowed` (RF-60)."""
    mode, warning = allowed_mode(ctx)
    if mode != "auto":
        raise AutoNotAllowed(warning or f"EXECUTION_MODE={ctx.cfg.mode}: only auto sends from the background")
    deadline = confirmation_deadline(analysis, ctx.cfg)
    interval = ctx.cfg.account_status_interval_s
    while True:
        outcome = save_plan(compute_plan(analysis, ctx, mode="auto"), analysis, ctx, kind=kind)
        if outcome.reason is None:
            send_plan(outcome, analysis, ctx)
            return outcome
        if outcome.reason not in RETRY_ON or ctx.clock() + timedelta(seconds=interval) >= deadline:
            return outcome
        ctx.sleep(interval)
        kind = "retry"


def rejected_by_broker(ctx: EngineContext, plan_number: int) -> bool:
    """Si el broker rechazó las dos mitades de un plan enviado (eventos ya ingeridos, T40)."""
    halves = {e.half for e in ctx.session.query(OrderEvent).filter(OrderEvent.plan_number == plan_number,
                                                                  OrderEvent.kind == "rejected")}
    return halves == {"A", "B"}


def retry_rejected(analysis: SavedAnalysis, ctx: EngineContext) -> Optional[PlanOutcome]:
    """Un reintento después de que el broker rechazó las dos mitades, dentro de la ventana (RF-33). `None` si no
    corresponde."""
    plan = latest_plan(ctx, analysis.trade_id)
    if plan is None or not rejected_by_broker(ctx, plan.plan_number):
        return None
    if ctx.clock() >= confirmation_deadline(analysis, ctx.cfg):
        return None
    return send_with_retries(analysis, ctx, kind="retry")


# --- Reintento a mano en modo confirm (RF-19, RF-21, RF-33; D18, D21, D39) ---------------------------------------------

def manual_retry_refusal(analysis: SavedAnalysis, ctx: EngineContext) -> Optional[str]:
    """Por qué el operador no puede reintentar ahora el plan de un análisis, o `None` si puede. En `confirm` se
    reintenta a mano dentro de los 15 minutos de RF-16: cuando el último plan no salió por un motivo de `RETRY_ON`
    (datos viejos, spread ancho) o cuando el broker rechazó las dos mitades de lo enviado (RF-33). En `auto` el proceso
    de fondo ya reintenta solo. Solo lee (y trae los eventos del programa, para ver un rechazo)."""
    mode, _ = allowed_mode(ctx)
    if mode != "confirm":
        if mode == "auto":
            return "auto mode retries by itself in the background"
        return f"retries are by hand only in confirm mode (EXECUTION_MODE={ctx.cfg.mode})"
    plan = latest_plan(ctx, analysis.trade_id)
    if plan is None:
        return "this analysis has no order plan"
    deadline = confirmation_deadline(analysis, ctx.cfg)
    if ctx.clock() >= deadline:
        return f"the {ctx.cfg.confirm_window_min}-minute window closed at {utc_to_gt(deadline):%H:%M} GT"
    if plan.reason in RETRY_ON:
        return None
    if plan.reason is None:
        if ctx.channel is not None:
            fresh_rows(ctx)
        if rejected_by_broker(ctx, plan.plan_number):
            return None
        return f"plan {plan.plan_number} has no reason to retry (it was sent or is waiting for your confirmation)"
    return f"plan {plan.plan_number} was not sent for a reason that cannot be retried ({plan.reason})"


def replan_for_confirmation(analysis: SavedAnalysis, ctx: EngineContext) -> PlanOutcome:
    """El reintento a mano de `confirm`: vuelve a calcular el plan con el estado de ahora y lo guarda como un plan nuevo
    `retry`. No envía nada: sin motivo, el envío pasa por la confirmación de siempre (`confirm_plan`, que recalcula otra
    vez y revisa duplicados). Levanta `ValueError` si `manual_retry_refusal` no lo deja."""
    refusal = manual_retry_refusal(analysis, ctx)
    if refusal is not None:
        raise ValueError(refusal)
    return save_plan(compute_plan(analysis, ctx, mode="confirm"), analysis, ctx, kind="retry")


def retryable_analyses(ctx: EngineContext) -> List[SavedAnalysis]:
    """Los análisis de la cuenta activa que el operador puede reintentar ahora (más nuevo primero): los que tienen un
    plan guardado dentro de la ventana y pasan `manual_retry_refusal`."""
    since = utc_to_gt(ctx.clock() - timedelta(minutes=ctx.cfg.confirm_window_min))
    rows = ctx.session.query(OrderPlan.trade_id).filter(OrderPlan.saved_at >= since).order_by(OrderPlan.saved_at.desc(),
                                                                                              OrderPlan.id.desc())
    trade_ids = list(dict.fromkeys(row[0] for row in rows))
    found = []
    for trade_id in trade_ids:
        analysis = load_saved_analysis(ctx.session, trade_id)
        if analysis is not None and manual_retry_refusal(analysis, ctx) is None:
            found.append(analysis)
    return found


# --- T38: contexto para el proceso de fondo y el wizard ---------------------------------------------------------------

def _decimal_or_none(value: Any) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def load_saved_analysis(session: Session, trade_id: str) -> Optional[SavedAnalysis]:
    row = session.get(UnifiedDepartment, trade_id)
    if row is None:
        return None
    return SavedAnalysis(trade_id=row.id, asset=row.asset, market_bias=row.market_bias,
                         validation_price=_decimal_or_none(row.edge_validation_price),
                         invalidation_price=_decimal_or_none(row.structural_invalidation), created_at=row.created_at,
                         analysis_start_time=row.analysis_start_time, is_backdated=bool(row.is_backdated),
                         calc_edge=_decimal_or_none(row.calc_edge))


def build_context(account_key: str, db_filename: str, *, cfg: Optional[ExecutionConfig] = None,
                  account: Optional[BrokerAccount] = None, data_dir: Optional[str] = None,
                  bank_root: Optional[str] = None) -> EngineContext:
    """El contexto real: configuración del `.env`, la cuenta del broker, su canal y la DB de la cuenta del diario."""
    from config.execution import BROKER_ACCOUNT, CONFIG
    cfg = CONFIG if cfg is None else cfg
    account = BROKER_ACCOUNT if account is None else account
    data_dir = ar_cfg.ACCOUNTS_DATA_DIR if data_dir is None else data_dir
    engine = init_db(f"sqlite:///{os.path.join(data_dir, db_filename)}")
    return EngineContext(cfg=cfg, account=account,
                         channel=FileChannel.for_account(account) if account.channel_enabled else None,
                         session=Session(engine), account_key=account_key, db_filename=db_filename, data_dir=data_dir,
                         bank_root=ar_cfg.CANDLE_BANK_DIR if bank_root is None else bank_root)


# --- T39: apagado de emergencia y pausa semanal (RF-25, RF-53, RF-54) -------------------------------------------------

EVENT_KILL_SWITCH = "kill_switch"


def _account_sessions(ctx: EngineContext) -> Dict[str, Session]:
    """Una sesión por cuenta de `REAL_ACCOUNTS` cuyo archivo exista, más la activa."""
    sessions = {ctx.account_key: ctx.session}
    for key, filename in ctx.real_accounts.items():
        path = os.path.join(ctx.data_dir, filename)
        if key not in sessions and os.path.exists(path):
            sessions[key] = Session(init_db(f"sqlite:///{path}"))
    return sessions


def cancel_waiting_plans(ctx: EngineContext) -> List[int]:
    """Cancela con `kill_switch` los planes que esperan confirmación o envío, en todas las cuentas (RF-53)."""
    now, cancelled = ctx.clock(), []
    accounts = dict(ctx.real_accounts)
    accounts.setdefault(ctx.account_key, ctx.db_filename)
    rows = read_accounts(accounts, data_dir=ctx.data_dir)
    sessions = None
    for key, account_rows in sorted(rows.items()):
        by_trade: Dict[str, List[Any]] = {}
        for row in account_rows.plans:
            by_trade.setdefault(row["trade_id"], []).append(plan_record(row))
        for trade_id, plans in sorted(by_trade.items()):
            events = [e for e in account_rows.events if e.trade_id == trade_id]
            state = analysis_state(plans, events, now_utc=now, cfg=ctx.cfg)
            if not state.label.startswith("awaiting"):
                continue
            sessions = sessions or _account_sessions(ctx)
            insert_event(sessions[key], event_uid=f"bm-{uuid.uuid4()}", plan_number=state.plan_number,
                         trade_id=trade_id, source="blast_master", kind=EVENT_KILL_SWITCH, at_utc=now)
            cancelled.append(state.plan_number)
    return cancelled


def set_kill_switch(ctx: EngineContext, on: bool, *, by: str) -> List[int]:
    """Enciende o apaga el apagado de emergencia y lo anota; al encender, cancela los planes que esperan. Devuelve los
    planes cancelados."""
    if ctx.channel is None:
        raise ChannelNotConfigured("the channel with MetaTrader is not configured: MT5_COMMON_FILES_DIR is not set")
    now = ctx.clock()
    ctx.channel.set_kill_switch(on, at_utc=now, by=by)
    append_control(CONTROL_KILL_SWITCH, at=utc_to_gt(now), data_dir=ctx.data_dir, state="on" if on else "off", by=by)
    return cancel_waiting_plans(ctx) if on else []


def live_caps(ctx: EngineContext) -> rules.CapsCheck:
    """Los topes en vivo, con el estado y las transacciones del programa (para `orders lift-weekly-pause`, T45)."""
    status = ctx.channel.read_status() if ctx.channel is not None else None
    if status is None or status.balance is None:
        raise ChannelNotConfigured("no status from the program: the caps cannot be checked")
    now = ctx.clock()
    deals = ctx.channel.request_deals(rules.week_start_utc(now), timeout_s=ctx.request_timeout_s, clock=ctx.clock,
                                      sleep=ctx.sleep)
    return _caps(ctx, status.balance, deals, fresh_rows(ctx), now)


def lift_weekly_pause(ctx: EngineContext, reason: str) -> datetime:
    """Anota el levantamiento de la pausa semanal (RF-25, D29). Devuelve hasta cuándo vale (Guatemala, sin zona)."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("lifting the weekly pause needs a reason (RF-25)")
    now_gt = utc_to_gt(ctx.clock())
    valid_until = rules.next_monday_gt(now_gt)
    append_control(CONTROL_WEEKLY_PAUSE_LIFTED, at=now_gt, data_dir=ctx.data_dir, reason=reason,
                   valid_until=valid_until)
    return valid_until


# --- T41, T32b: la etapa con lo registrado (RF-59, RF-60; plan T31) ---------------------------------------------------

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PREREGISTRATION_DOC = os.path.join("docs", "preregistro-ordenes-demo.md")    # RF-55, T71
P0_RULES_DOC = os.path.join("docs", "p0-reglas-opcion2.md")                  # RF-58, T72: la adenda cita "RF-58"


def stage0_missing(cfg: ExecutionConfig, *, repo_root: str = ROOT_DIR,
                   symbol_map: Optional[Mapping[str, str]] = None) -> List[str]:
    """Lo que le falta a la Etapa 0 (RF-55 a RF-58): la comisión, el tope de spread y el horario de cada símbolo, el
    pre-registro y la adenda de RF-58. Vacío = terminada."""
    missing = []
    for symbol in sorted(set((ar_cfg.MT5_SYMBOL_MAP if symbol_map is None else symbol_map).values())):
        if symbol not in cfg.commission_per_lot:
            missing.append(f"COMMISSION_PER_LOT {symbol}")
        if symbol not in cfg.spread_max_price:
            missing.append(f"SPREAD_MAX_PRICE {symbol}")
        if symbol not in cfg.market_hours:
            missing.append(f"MARKET_HOURS {symbol}")
    if not os.path.exists(os.path.join(repo_root, PREREGISTRATION_DOC)):
        missing.append(PREREGISTRATION_DOC)
    try:
        with open(os.path.join(repo_root, P0_RULES_DOC), encoding="utf-8") as f:
            has_addendum = "RF-58" in f.read()
    except FileNotFoundError:
        has_addendum = False
    if not has_addendum:
        missing.append(f"RF-58 addendum in {P0_RULES_DOC}")
    return missing


def plans_reviewed_in_a_row(entries: Sequence[Mapping[str, Any]]) -> Set[int]:
    """Los planes distintos revisados a mano sin diferencias desde el último que difirió (Etapa 1, D32). Anotar otra vez
    un plan que ya está no lo suma: el 2026-11-06 el operador anotó dos veces el mismo plan y el conteo daba 2."""
    plans: Set[int] = set()
    for entry in entries:
        if entry["kind"] == CONTROL_PLAN_REVIEW:
            plans = plans | {entry.get("plan_number")} if entry.get("matches") else set()
    return plans


def reviewed_plans_in_a_row(entries: Sequence[Mapping[str, Any]]) -> int:
    """Cuántos planes distintos van revisados sin diferencias, seguidos (Etapa 1)."""
    return len(plans_reviewed_in_a_row(entries))


def reconciled_orders_without_diff(rows: Mapping[str, Any]) -> int:
    """Las órdenes del programa conciliadas sin ninguna diferencia, en todas las cuentas (Etapa 2, T49)."""
    total = 0
    for account_rows in rows.values():
        kinds: Dict[int, set] = {}
        for e in account_rows.events:
            kinds.setdefault(e.plan_number, set()).add(e.kind)
        total += sum(1 for k in kinds.values() if "reconciled" in k and "reconcile_mismatch" not in k)
    return total


def current_stage(data_dir: Optional[str] = None, *, cfg: Optional[ExecutionConfig] = None,
                  repo_root: str = ROOT_DIR, symbol_map: Optional[Mapping[str, str]] = None,
                  real_accounts: Optional[Mapping[str, str]] = None):
    """La etapa en curso (RF-59): la Etapa 0 derivada de la configuración y los documentos, las revisiones de la Etapa 1
    del registro de control, y las órdenes conciliadas y las pruebas de la Etapa 2 (plan T31)."""
    from config.execution import CONFIG
    from core.execution_status import stage_status
    log = read_control_log(data_dir)
    missing = stage0_missing(CONFIG if cfg is None else cfg, repo_root=repo_root, symbol_map=symbol_map)
    rows = read_accounts(ar_cfg.REAL_ACCOUNTS if real_accounts is None else real_accounts, data_dir=data_dir)
    return stage_status(stage0_done=not missing, reviewed_plans_in_a_row=reviewed_plans_in_a_row(log),
                        reconciled_orders_without_diff=reconciled_orders_without_diff(rows),
                        tests_done=[e.get("name") for e in log if e["kind"] == CONTROL_STAGE2_TEST],
                        stage0_detail=("missing: " + ", ".join(missing)) if missing else "done")


# --- T43: verificación al abrir (RF-40 a RF-42) -----------------------------------------------------------------------

SECTION_NEEDS_YOU = "needs_you"
SECTION_OPEN = "open"
SECTION_NOT_SENT = "not_sent"
SECTION_CLOSED = "closed"
SECTIONS = (SECTION_NEEDS_YOU, SECTION_OPEN, SECTION_NOT_SENT, SECTION_CLOSED)     # el orden fijo del panel (U3)


@dataclass
class PlanRow:
    """Una fila del panel de apertura (U2, propuesta §6.1): lo que dice la línea de RF-40 de un análisis, en campos.
    Las horas, de Guatemala sin zona."""
    account: str
    symbol: str
    direction: Optional[str]                   # buy, sell, o None (Choppy y otros sin dirección)
    trade_id: str
    plan_number: Optional[int]
    state: str                                 # la etiqueta de RF-40, la misma de `lines`
    section: str                               # una de SECTIONS
    urgent: bool                               # va en NEEDS YOU (§6.1, regla 2)
    since_gt: Optional[datetime]               # el guardado, o el evento que la puso en ese estado
    saved_gt: Optional[datetime]               # el guardado del análisis
    entry: Optional[Decimal] = None            # el precio de llenado si entró; si no, el de referencia del plan
    stop: Optional[Decimal] = None
    tp_a: Optional[Decimal] = None
    tp_b: Optional[Decimal] = None
    reason: Optional[str] = None               # el motivo de un `not sent`
    detail: Optional[str] = None               # lo que midió la regla (T76e) o lo que informó el programa
    filled: Tuple[str, ...] = ()               # las mitades llenadas
    closed_profit: Dict[str, Decimal] = field(default_factory=dict)    # mitad cerrada → `profit` de su cierre
    b_stop_at_entry: bool = False              # el programa movió el stop de B a la entrada (evento sl_to_entry)
    alerts: Tuple[str, ...] = ()               # las alertas de RF-41 de este análisis

    @property
    def short_id(self) -> str:
        return self.trade_id[:8]


@dataclass(frozen=True)
class ProblemGroup:
    """Los avisos técnicos de una misma causa, con su total (U2): la causa sin el id del evento ni el número de plan."""
    cause: str
    count: int
    first: str                                 # el primero, entero


_EVENT_PREFIX = re.compile(r"\A(?:ea|bm)-\S*: ")
_PLAN_NOT_IN_ACCOUNT = re.compile(r"\Aplan (\d+) is not in account (\S+)\Z")
_LONG_NUMBER = re.compile(r"\d{5,}")


_PLAN_IN_PROBLEM = re.compile(r"\bplan (\d+)\b")


def is_test_plan_problem(problem: str) -> bool:
    """Un aviso de un plan de prueba de T76 (998…, `RESERVED_TEST_PLAN_FIRST`…`LAST`): el panel no lo muestra, solo
    `orders status --technical` (U8, D1 = convivir, decidido por el usuario el 2026-12-13)."""
    from config.execution import RESERVED_TEST_PLAN_FIRST, RESERVED_TEST_PLAN_LAST
    match = _PLAN_IN_PROBLEM.search(_EVENT_PREFIX.sub("", problem, count=1))
    return match is not None and RESERVED_TEST_PLAN_FIRST <= int(match.group(1)) <= RESERVED_TEST_PLAN_LAST


def problem_cause(problem: str) -> str:
    """La causa de un aviso técnico, para agruparlos: `ea-…-1: plan 5000001 is not in account 005` y el del plan
    5000002 dan los dos `plan 005… is not in account 005`."""
    text = _EVENT_PREFIX.sub("", problem, count=1)
    match = _PLAN_NOT_IN_ACCOUNT.match(text)
    if match:
        return f"plan {match.group(2)}… is not in account {match.group(2)}"
    return _LONG_NUMBER.sub("…", text)


def group_problems(problems: Sequence[str]) -> List[ProblemGroup]:
    """Los avisos técnicos agrupados por causa, en el orden en que aparece cada causa por primera vez."""
    groups: Dict[str, List[str]] = {}
    for problem in problems:
        groups.setdefault(problem_cause(problem), []).append(problem)
    return [ProblemGroup(cause, len(items), items[0]) for cause, items in groups.items()]


@dataclass
class OpeningReport:
    lines: List[str] = field(default_factory=list)
    alerts: List[Any] = field(default_factory=list)
    brakes: List[str] = field(default_factory=list)
    needs_reason: List[Dict[str, Any]] = field(default_factory=list)    # (cuenta, análisis, plan) para T44
    problems: List[str] = field(default_factory=list)
    offline: bool = False
    complete: bool = False
    # U2 (propuesta §6.1): lo mismo en campos, para el panel por secciones. `lines` se queda para quien lo lee.
    rows: List[PlanRow] = field(default_factory=list)
    account_login: Optional[str] = None
    checked_at_gt: Optional[datetime] = None
    status_age_s: Optional[float] = None       # la edad del último estado del programa; None si no hay estado
    kill_switch: bool = False
    day_pct: Optional[Decimal] = None          # los topes en vivo, si el programa está en línea
    week_pct: Optional[Decimal] = None
    daily_cap_pct: Optional[Decimal] = None
    weekly_cap_pct: Optional[Decimal] = None

    def section(self, name: str) -> List[PlanRow]:
        """Las filas de una sección, en su orden (§6.1, regla 4): NEEDS YOU, la más vieja primero; OPEN, por cuenta;
        NOT SENT y CLOSED, la más nueva primero. Una fila sin hora va al final."""
        rows = [r for r in self.rows if r.section == name]
        if name == SECTION_OPEN:
            return sorted(rows, key=lambda r: (r.account, r.since_gt or datetime.max))
        newest_first = name in (SECTION_NOT_SENT, SECTION_CLOSED)
        dated = sorted((r for r in rows if r.since_gt is not None), key=lambda r: r.since_gt, reverse=newest_first)
        return dated + [r for r in rows if r.since_gt is None]

    @property
    def offline_with_open(self) -> bool:
        """El programa no informa y hay operaciones abiertas o enviadas: es urgente (§6.1, regla 2), y los estados de
        OPEN son los últimos conocidos."""
        return self.offline and any(r.section == SECTION_OPEN for r in self.rows)

    @property
    def orphan_alerts(self) -> List[Any]:
        """Las alertas de RF-41 que no son de ninguna fila del panel (una posición de un plan que no está en el diario)."""
        trades = {r.trade_id for r in self.rows}
        return [a for a in self.alerts if a.trade_id not in trades]

    @property
    def urgent_count(self) -> int:
        """Lo que va en NEEDS YOU y cuenta en el encabezado: las filas urgentes, los frenos activos y las alertas
        sueltas. El aviso de MetaTrader fuera de línea va en la sección, pero no suma (§6.1, escenario A)."""
        return len(self.section(SECTION_NEEDS_YOU)) + len(self.brakes) + len(self.orphan_alerts)

    @property
    def panel_problems(self) -> List[str]:
        """Los avisos técnicos que cuenta el panel: todos menos los de los planes de prueba 998… (U8)."""
        return [p for p in self.problems if not is_test_plan_problem(p)]

    @property
    def problem_groups(self) -> List[ProblemGroup]:
        """Los avisos del panel, agrupados por causa. `problems` sigue entero para `--technical`."""
        return group_problems(self.panel_problems)


def _plan_facts(row: Mapping[str, Any], events: Sequence[Any]) -> Any:
    from core.execution_status import FIRST_TARGET, PlanFacts
    spec = CONTRACT_SPECS.get(row["symbol"] or "", {})
    number = lambda value: Decimal(str(value)) if value is not None else Decimal("0")  # noqa: E731
    return PlanFacts(plan_number=row["plan_number"], trade_id=row["trade_id"], balance_used=number(row["balance_used"]),
                     risk_pct=number(row["risk_pct"]), contract_size=number(spec.get("contract_size")),
                     commission_per_lot=number(row["commission_per_lot"]),
                     first_target_hit=any(e.kind == FIRST_TARGET and e.plan_number == row["plan_number"]
                                          for e in events))


_CLOSING_KINDS = frozenset({"first_target", "final_target", "stop", "breakeven_missed", "protection_failed",
                            "stop_out"})
_NOT_SENT_PREFIX = "not sent: "


def _gt_moment(value: Any) -> Optional[datetime]:
    """Una hora de `order_plan` (Guatemala sin zona, texto o datetime) como datetime."""
    if value is None:
        return None
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def _section_of(state: Any) -> Tuple[str, bool]:
    from core.execution_status import LABEL_MISSING_PROTECTION, LABEL_UNRECONCILED
    if state.needs_reason or state.label in (LABEL_UNRECONCILED, LABEL_MISSING_PROTECTION):
        return SECTION_NEEDS_YOU, True
    if state.label.startswith(_NOT_SENT_PREFIX):
        return SECTION_NOT_SENT, False
    if state.closed:
        return SECTION_CLOSED, False
    return SECTION_OPEN, False


def _plan_row(account: str, trade_id: str, plan_rows: Sequence[Mapping[str, Any]], events: Sequence[Any],
              state: Any) -> PlanRow:
    """La fila del panel de un análisis (U2), con el plan que manda su línea."""
    plan = next((r for r in plan_rows if r["plan_number"] == state.plan_number), plan_rows[-1])
    own = sorted((e for e in events if e.plan_number == plan["plan_number"]), key=lambda e: e.at_utc)
    fills = {e.half: e for e in own if e.kind == "filled" and e.half in ("A", "B")}
    closes: Dict[str, Any] = {}
    for e in own:
        closing = e.kind in _CLOSING_KINDS or (e.kind == "manual_intervention" and e.payload.get("action") == "close")
        if closing and e.half in fills:
            closes.setdefault(e.half, e)
    fill_price = next((_decimal_or_none(f.payload.get("price")) for f in fills.values()
                       if f.payload.get("price") not in (None, "")), None)
    section, urgent = _section_of(state)
    saved_gt = _gt_moment(plan["saved_at"])
    if state.needs_reason:
        since_utc = None
        for e in own:                          # la primera intervención después del último motivo anotado
            if e.kind == "manual_reason":
                since_utc = None
            elif e.kind == "manual_intervention" and since_utc is None:
                since_utc = e.at_utc
        since = utc_to_gt(since_utc) if since_utc else saved_gt
    elif state.closed and state.closed_at_utc is not None:
        since = utc_to_gt(state.closed_at_utc)
    elif section == SECTION_OPEN and own:
        since = utc_to_gt(own[-1].at_utc)
    else:
        since = saved_gt
    reason = detail = None
    if state.label.startswith(_NOT_SENT_PREFIX):
        reason = state.label[len(_NOT_SENT_PREFIX):]
        if reason == plan["reason"]:
            detail = plan.get("detail")
        else:
            detail = next((str(e.payload["reason"]) for e in reversed(own)
                           if e.kind in ("rejected", "not_placed") and e.payload.get("reason")), None)
    return PlanRow(account=account, symbol=next((r["symbol"] for r in reversed(plan_rows) if r["symbol"]), "?"),
                   direction=plan["direction"], trade_id=trade_id, plan_number=state.plan_number, state=state.label,
                   section=section, urgent=urgent, since_gt=since, saved_gt=saved_gt,
                   entry=fill_price if fill_price is not None else _decimal_or_none(plan["entry_ref"]),
                   stop=_decimal_or_none(plan["stop"]), tp_a=_decimal_or_none(plan["tp_a"]),
                   tp_b=_decimal_or_none(plan["tp_b"]), reason=reason, detail=detail or None,
                   filled=tuple(sorted(fills)),
                   closed_profit={half: _decimal_or_none(e.payload.get("profit")) or Decimal("0")
                                  for half, e in sorted(closes.items())},
                   b_stop_at_entry=any(e.kind == "sl_to_entry" for e in own))


def _attach_alerts(report: OpeningReport) -> None:
    """Una fila con una alerta de RF-41 pasa a NEEDS YOU (§6.1, regla 2)."""
    for row in report.rows:
        kinds = tuple(a.kind for a in report.alerts if a.trade_id == row.trade_id)
        if kinds:
            row.alerts, row.urgent, row.section = kinds, True, SECTION_NEEDS_YOU


@dataclass(frozen=True)
class ManualTouch:
    """Un evento `manual_intervention` del programa (U4): una posición suya cerrada (`close`, con precio, volumen y
    resultado) o con el stop u objetivo cambiado a mano (`modify`, con los nuevos)."""
    action: str
    half: Optional[str]
    at_gt: datetime
    price: Optional[Decimal] = None
    volume: Optional[Decimal] = None
    profit: Optional[Decimal] = None
    sl: Optional[Decimal] = None
    tp: Optional[Decimal] = None


def _payload_decimal(payload: Mapping[str, Any], key: str) -> Optional[Decimal]:
    value = payload.get(key)
    if value in (None, ""):
        return None
    number = Decimal(str(value))
    return None if key in ("sl", "tp") and number == 0 else number         # 0 = sin stop u objetivo en MetaTrader


def pending_touches(events: Sequence[Any], plan_number: Optional[int]) -> List[ManualTouch]:
    """Las intervenciones manuales de un plan que todavía no tienen motivo (las posteriores al último anotado)."""
    touches: List[ManualTouch] = []
    for e in sorted((e for e in events if e.plan_number == plan_number), key=lambda e: e.at_utc):
        if e.kind == EVENT_MANUAL_REASON:
            touches = []
        elif e.kind == "manual_intervention":
            p = e.payload
            touches.append(ManualTouch(action=str(p.get("action") or "?"), half=e.half, at_gt=utc_to_gt(e.at_utc),
                                       price=_payload_decimal(p, "price"), volume=_payload_decimal(p, "volume"),
                                       profit=_payload_decimal(p, "profit"), sl=_payload_decimal(p, "sl"),
                                       tp=_payload_decimal(p, "tp")))
    return touches


def _analysis_judgement(db_path: str, trade_id: str) -> Tuple[Optional[str], Optional[Decimal]]:
    """`market_bias` y `calc_edge` del análisis, en solo lectura; (None, None) si no se pueden leer (nunca levanta: la
    tarjeta se muestra igual)."""
    if not os.path.exists(db_path):
        return None, None
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            found = con.execute("SELECT market_bias, calc_edge FROM unified_department WHERE id = ?",
                                (trade_id,)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None, None
    if found is None:
        return None, None
    return found[0], _decimal_or_none(found[1])


def manual_card_facts(row: PlanRow, events: Sequence[Any], plan_rows: Sequence[Mapping[str, Any]],
                      db_path: str) -> Dict[str, Any]:
    """Lo que la tarjeta de una intervención manual muestra (U4, propuesta §6.2): las intervenciones sin motivo del
    plan, los niveles y el tamaño del plan, y del análisis el bias, el edge y la hora del guardado. INV-4: nada del P0
    sistemático; el Tier no existe todavía en una operación automática."""
    plan = next((r for r in plan_rows if r["plan_number"] == row.plan_number), plan_rows[-1])
    bias, edge = _analysis_judgement(db_path, row.trade_id)
    spec = CONTRACT_SPECS.get(SYMBOL_ALIASES.get(row.symbol, row.symbol), {})
    return {"symbol": row.symbol, "direction": row.direction, "touches": pending_touches(events, row.plan_number),
            "entry": row.entry, "stop": row.stop, "tp_a": row.tp_a, "tp_b": row.tp_b,
            "unit": _decimal_or_none(plan["unit"]), "volume_half": _decimal_or_none(plan["volume_half"]),
            "contract_size": spec.get("contract_size"), "filled": row.filled, "closed_halves": tuple(row.closed_profit),
            "b_stop_at_entry": row.b_stop_at_entry, "market_bias": bias, "calc_edge": edge, "saved_gt": row.saved_gt}


def opening_check(ctx: EngineContext, report: OpeningReport) -> OpeningReport:
    """Llena `report` con el estado de los planes y las operaciones (RF-40 a RF-42)."""
    from core.execution_status import brake_lines, program_offline, rule_alerts
    from tools.execution_reconcile import ingest_events
    now = ctx.clock()
    status = None
    if ctx.channel is not None:
        try:
            status = ctx.channel.read_status()
        except ChannelFileError as e:
            report.problems.append(f"status: {e}")
    report.offline = ctx.channel is not None and program_offline(getattr(status, "written_utc", None), now, ctx.cfg)
    kill = ctx.channel is not None and ctx.channel.kill_switch_on()
    report.brakes = brake_lines(kill_switch_on=kill, caps_reason=None)
    report.account_login, report.checked_at_gt, report.kill_switch = ctx.account.login, utc_to_gt(now), kill
    report.daily_cap_pct, report.weekly_cap_pct = ctx.cfg.daily_loss_cap_pct, ctx.cfg.weekly_loss_cap_pct
    report.status_age_s = status.age_seconds(now) if status is not None else None
    accounts = dict(ctx.real_accounts)
    accounts.setdefault(ctx.account_key, ctx.db_filename)
    if ctx.channel is not None:
        try:                                  # la lista de activos que el programa informa (T60)
            write_symbols_list(ctx.channel, now_utc=now, bank_root=ctx.bank_root, symbol_map=ctx.symbol_map)
        except (OSError, ValueError) as e:
            report.problems.append(f"symbols.txt not written: {e}")
        report.problems += ingest_events(ctx.channel, accounts, data_dir=ctx.data_dir,
                                         sessions={ctx.account_key: ctx.session}).problems
    rows = read_accounts(accounts, data_dir=ctx.data_dir)
    if status is not None and not report.offline and reconcile_closed_operations(ctx, rows, now):
        rows = read_accounts(accounts, data_dir=ctx.data_dir)
    sessions = None
    facts = {}
    recent = now - timedelta(hours=ctx.cfg.unreconciled_after_h)
    positions = status.positions if status is not None else ()
    live = live_plan_numbers(positions)
    unprotected = live_plan_numbers([p for p in positions if p.sl is None or p.tp is None])
    for key, account_rows in sorted(rows.items()):
        by_trade: Dict[str, List[Dict[str, Any]]] = {}
        for row in account_rows.plans:
            by_trade.setdefault(row["trade_id"], []).append(row)
        for trade_id, plan_rows in sorted(by_trade.items()):
            plans = [plan_record(r) for r in plan_rows]
            events = [e for e in account_rows.events if e.trade_id == trade_id]
            reconciled = any(e.kind == "reconciled" for e in events)
            numbers = {p.plan_number for p in plans}
            state = analysis_state(plans, events, now_utc=now, cfg=ctx.cfg, reconciled=reconciled,
                                   has_position_or_deal=bool(numbers & live),
                                   missing_protection=bool(numbers & unprotected))
            if state.label == "not sent: confirmation_expired" and not any(
                    e.kind == EVENT_CONFIRMATION_EXPIRED for e in events):
                sessions = sessions or _account_sessions(ctx)
                insert_event(sessions[key], event_uid=f"bm-{uuid.uuid4()}", plan_number=state.plan_number,
                             trade_id=trade_id, source="blast_master", kind=EVENT_CONFIRMATION_EXPIRED, at_utc=now)
            for row in plan_rows:
                facts[row["plan_number"]] = _plan_facts(row, events)
            if state.label.startswith("not sent") and max(p.saved_utc for p in plans) < recent:
                continue
            if state.closed and (reconciled or (state.label != "unreconciled" and state.closed_at_utc < recent)):
                continue
            symbol = next((r["symbol"] for r in reversed(plan_rows) if r["symbol"]), "?")
            report.lines.append(f"{key} {symbol} {trade_id[:8]} plan {state.plan_number}: {state.label}")
            report.rows.append(_plan_row(key, trade_id, plan_rows, events, state))
            if state.needs_reason:
                item = {"account": key, "db": accounts[key], "trade_id": trade_id, "plan_number": state.plan_number}
                item.update(manual_card_facts(report.rows[-1], events, plan_rows,
                                              os.path.join(ctx.data_dir, accounts[key])))
                report.needs_reason.append(item)
    if status is not None:
        report.alerts = rule_alerts(status.positions, facts, offline=report.offline)
        _attach_alerts(report)
    if status is not None and not report.offline:
        try:
            caps = live_caps(ctx)
            report.brakes = brake_lines(kill_switch_on=kill, caps_reason=caps.reason)
            report.day_pct, report.week_pct = caps.day_pct, caps.week_pct
        except (ResponseTimeout, RequestFailed, ChannelFileError, ChannelNotConfigured) as e:
            report.problems.append(f"caps not checked: {e}")
    report.complete = True
    return report


def reconcile_closed_operations(ctx: EngineContext, rows: Mapping[str, Any], now: datetime) -> int:
    """Concilia las operaciones cerradas sin conciliar de todas las cuentas con las transacciones de la cuenta demo
    (T49). Devuelve cuántas miró."""
    from tools.execution_reconcile import half_results, reconcile_operation
    pending = []
    for key, account_rows in rows.items():
        for plan_row in account_rows.plans:
            events = [e for e in account_rows.events if e.plan_number == plan_row["plan_number"]]
            if any(e.kind == "reconciled" for e in events) or half_results(events) is None:
                continue
            pending.append((key, plan_row, events))
    if not pending:
        return 0
    since = min(e.at_utc for _, _, events in pending for e in events) - timedelta(hours=1)
    deals = ctx.channel.request_deals(since, timeout_s=ctx.request_timeout_s, clock=ctx.clock, sleep=ctx.sleep)
    sessions = _account_sessions(ctx)
    for key, plan_row, events in pending:
        reconcile_operation(sessions[key], plan_row, events, deals, now_utc=now,
                            unreconciled_after_h=ctx.cfg.unreconciled_after_h)
    return len(pending)


def run_opening_check(make_context: Callable[[], EngineContext], *, timeout_s: float) -> OpeningReport:
    """`opening_check` con tiempo máximo: devuelve lo que haya llegado a armar (RF-42)."""
    import threading
    report = OpeningReport()

    def work() -> None:
        try:
            opening_check(make_context(), report)
        except Exception as e:  # noqa: BLE001 -- la verificación nunca impide llegar al menú
            report.problems.append(f"status check failed: {e}")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(timeout_s)
    return report


# --- T44: motivo de una intervención manual (RF-43) -------------------------------------------------------------------

EVENT_MANUAL_REASON = "manual_reason"


def record_manual_reason(item: Mapping[str, Any], reason: Optional[str], *, data_dir: Optional[str] = None,
                         clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> bool:
    """Anota el motivo en la cuenta de la operación (`item` de `OpeningReport.needs_reason`). `False` si está vacío."""
    reason = (reason or "").strip()
    if not reason:
        return False
    path = os.path.join(ar_cfg.ACCOUNTS_DATA_DIR if data_dir is None else data_dir, item["db"])
    with Session(init_db(f"sqlite:///{path}")) as session:
        insert_event(session, event_uid=f"bm-{uuid.uuid4()}", plan_number=item["plan_number"],
                     trade_id=item["trade_id"], source="blast_master", kind=EVENT_MANUAL_REASON, at_utc=clock(),
                     payload={"reason": reason})
    return True
