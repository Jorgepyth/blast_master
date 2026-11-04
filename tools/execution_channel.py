"""
tools/execution_channel.py — el intercambio con el programa automático de MetaTrader (spec 003, RF-17, RF-38, RF-53,
RF-62, NFR-4; plan.md §2.4, T4, T5, T27, T28). Se completa en T13 a T18.

T13: la base. `Channel` es la interfaz (T27): habla de mensajes con una dirección (`instructions/1000042`, `status`),
no de archivos, para que una implementación remota (spec futura) reemplace solo esta pieza. `FileChannel` la implementa
con archivos en `<MT5_COMMON_FILES_DIR>/BlastMaster/<número de cuenta>/`: la dirección `instructions/1000042` es el
archivo `instructions/1000042.txt`.

Formato de cada mensaje (T5, T28): ASCII, una línea `key=value` por clave, la primera `version=1` y la última
`checksum=<SHA-256 en hexadecimal>`. La suma cubre las líneas anteriores en forma canónica: cada una sin `\\r` y
terminada en `\\n`. Así da lo mismo si el programa automático escribe `\\r\\n`. Al leer se mira primero la versión (una
versión futura puede cambiar cómo se calcula la suma) y después la suma. Una versión desconocida es
`unsupported_version`, una suma que no coincide es `bad_checksum` y cualquier otra cosa rota es `malformed`. Nunca se
devuelve un mensaje a medias.

Escritura (NFR-4): el mensaje completo va a un temporal oculto en la misma carpeta (`.<nombre>.<pid>.<azar>.tmp`), se
baja al disco y se renombra con `os.replace`. Quien busque `*.txt` nunca ve uno a medias. Si algo falla, el archivo
anterior queda como estaba y el temporal se borra.

RF-62: dentro de los tests (`PYTEST_CURRENT_TEST` presente) el módulo se niega a escribir bajo `/mnt/c`, también a
través de un enlace simbólico, antes de tocar el disco. Es independiente de la guarda de `tests/conftest.py`.

T14: la orden (`instructions/<plan_number>.txt`, plan.md §2.4). Todas las horas del canal van en UTC con zona explícita
(`2026-11-02T12:45:24Z`, truncadas al segundo); una hora sin zona es un error, porque las DBs guardan la hora de
Guatemala sin zona y confundirlas correría la orden 6 horas. `expires_utc` es el menor entre el guardado +
`CONFIRM_WINDOW_MIN` y la escritura + `INSTRUCTION_MAX_AGE_S` (RF-28); una orden que ya nace vencida no se escribe.

T15: el estado (`status.txt`, RF-38) se lee como `AccountStatus`, con un `SymbolStatus` por activo (claves
`<símbolo>.<dato>`, separadas por el último punto: un símbolo puede tener puntos). Un dato que falta queda en `None` y
lo juzgan las reglas (T24); un número o una hora ilegible es `malformed`. `server_utc_offset_s` (T22) es la hora del
servidor del broker menos UTC, en segundos, medida en vivo por el programa; con ella se leen las sesiones, que vienen
en hora del servidor como las informa MetaTrader. Las posiciones abiertas propias del programa (T31) van como
`position.<n>.<dato>` (`ticket`, `magic`, `symbol`, `side`, `volume`, `price_open`, `sl`, `tp`; un stop u objetivo
`0` es "sin poner", como en MetaTrader). `symbols.txt` lleva los activos que el
programa informa y puede operar, en una sola clave separada por comas. `python -m tools.execution_channel status`
muestra el estado con su edad, sin abrir blast_master; sale con 1 si el canal no está configurado o no hay estado.

T16: los eventos (`events/<yyyymmdd>.log`, RF-37), una línea por evento con `clave=valor` separados por `|`
(`at=...|uid=...|plan=...|half=A|kind=filled|...`). Se leen los archivos en orden de nombre; la última línea sin salto
todavía se está escribiendo y se ignora (`pending`). Un `uid` ya visto no se repite. Una línea completa que no se puede
leer, o un `uid` repetido con otro contenido, no se descarta en silencio: va a `problems` para que el motor avise.

T17: pedidos y respuestas (RF-6, RF-38, RF-44). blast_master escribe `requests/<id>.txt` y espera
`responses/<id>.txt`, que el programa escribe con el mismo formato (NFR-4): `request_id`, `kind`, `status` (`ok` o
`error`, con `error`), `count` y los elementos. Velas de 1 minuto: `candle.<n>=<hora UTC>,<apertura>,<máximo>,<mínimo>,
<cierre>`, en orden y sin repetir hora (`MinuteCandle`, con `Decimal` y hora UTC con zona; no es la `Candle` del banco,
que usa hora de Guatemala sin zona). Transacciones: `deal.<n>.<dato>` (`Deal`). Al leer la respuesta se borran el
pedido y la respuesta; si se vence el tiempo máximo se borra el pedido y es `ResponseTimeout`. El reloj y la espera se
reciben como funciones, para los tests y para el programa falso de T19.

T18: el apagado de emergencia (RF-53, RF-54) es el archivo `kill_switch.flag` en la carpeta de la cuenta: el programa
automático solo mira si existe, antes de cada colocación. Encenderlo lo escribe de una vez (con la hora y quién, para
una persona que lo abra); apagarlo lo borra. El registro de la acción es de `tools/execution_store.py`.
"""
import hashlib
import os
import re
import secrets
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Callable, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Union

from config.execution import BrokerAccount, ChannelNotConfigured, ExecutionConfig

PROTOCOL_VERSION = 1
SUPPORTED_VERSIONS = frozenset({PROTOCOL_VERSION})
VERSION_KEY = "version"
CHECKSUM_KEY = "checksum"
MESSAGE_SUFFIX = ".txt"
INSTRUCTIONS = "instructions"
STATUS = "status"
SYMBOLS = "symbols"
EVENTS = "events"
REQUESTS = "requests"
RESPONSES = "responses"
REQUEST_CANDLES = "candles_1m"
REQUEST_DEALS = "deals"
KILL_SWITCH_FILE = "kill_switch.flag"
HALVES = ("A", "B")
SIDES = ("buy", "sell")

ERROR_MALFORMED = "malformed"
ERROR_BAD_CHECKSUM = "bad_checksum"
ERROR_UNSUPPORTED_VERSION = "unsupported_version"

WINDOWS_MOUNT = "/mnt/c"
_MAX_LINK_HOPS = 40

_KEY = re.compile(r"[A-Za-z0-9_.]+\Z")
_VALUE = re.compile(r"[\x20-\x7e]*\Z")                    # ASCII imprimible, sin saltos de línea
_VERSION_LINE = re.compile(r"version=([0-9]+)\Z")
_CHECKSUM_LINE = re.compile(r"checksum=([0-9a-fA-F]{64})\Z")
_ADDRESS = re.compile(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*\Z")
_SYMBOL = re.compile(r"[A-Za-z0-9._-]+\Z")
_EVENT_FILE = re.compile(r"\d{8}\.log\Z")
_UTC = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d{1,6})?Z\Z")

Value = Union[str, int, Decimal]


class ChannelFileError(ValueError):
    """Un mensaje del canal que no se puede usar; `code` es `malformed`, `bad_checksum` o `unsupported_version`."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


class ChannelWriteRefused(RuntimeError):
    """Escribir bajo `/mnt/c` desde los tests (RF-62)."""


class ResponseTimeout(TimeoutError):
    """El programa automático no respondió un pedido en el tiempo máximo."""


class RequestFailed(RuntimeError):
    """El programa automático respondió el pedido con `status=error`."""


# --- formato ----------------------------------------------------------------------------------------------------------

def _checksum(lines: List[str]) -> str:
    return hashlib.sha256("".join(line + "\n" for line in lines).encode("ascii")).hexdigest()


def _text(key: str, value: Value) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise TypeError(f"{key}: {type(value).__name__} is not a channel value (str, int or Decimal)")
    text = format(value, "f") if isinstance(value, Decimal) else str(value)
    if not _VALUE.match(text):
        raise ValueError(f"{key}: value {text!r} must be printable ASCII on one line")
    return text


def encode(fields: Mapping[str, Value]) -> bytes:
    """El mensaje completo, con la versión al principio y la suma al final."""
    lines = [f"{VERSION_KEY}={PROTOCOL_VERSION}"]
    for key, value in fields.items():
        if not isinstance(key, str) or not _KEY.match(key):
            raise ValueError(f"key {key!r} must be letters, digits, '_' or '.'")
        if key in (VERSION_KEY, CHECKSUM_KEY):
            raise ValueError(f"key {key!r} is reserved: the channel writes it")
        lines.append(f"{key}={_text(key, value)}")
    lines.append(f"{CHECKSUM_KEY}={_checksum(lines)}")
    return ("\n".join(lines) + "\n").encode("ascii")


def decode(data: bytes) -> Dict[str, str]:
    """Las claves del mensaje, sin la versión ni la suma. Acepta `\\n` y `\\r\\n`."""
    try:
        text = data.decode("ascii")
    except UnicodeDecodeError:
        raise ChannelFileError(ERROR_MALFORMED, "not ASCII")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    lines = [line[:-1] if line.endswith("\r") else line for line in lines]
    if not lines:
        raise ChannelFileError(ERROR_MALFORMED, "empty")

    version = _VERSION_LINE.match(lines[0])
    if version is None:
        raise ChannelFileError(ERROR_MALFORMED, "the first line is not version=<number>")
    if int(version.group(1)) not in SUPPORTED_VERSIONS:
        raise ChannelFileError(ERROR_UNSUPPORTED_VERSION, f"version {version.group(1)} is not supported")

    checksum = _CHECKSUM_LINE.match(lines[-1]) if len(lines) > 1 else None
    if checksum is None:
        raise ChannelFileError(ERROR_MALFORMED, "the last line is not checksum=<SHA-256>")
    if checksum.group(1).lower() != _checksum(lines[:-1]):
        raise ChannelFileError(ERROR_BAD_CHECKSUM, "the checksum does not match the content")

    fields: Dict[str, str] = {}
    for number, line in enumerate(lines[1:-1], start=2):
        key, sep, value = line.partition("=")
        if not sep or not _KEY.match(key) or not _VALUE.match(value):
            raise ChannelFileError(ERROR_MALFORMED, f"line {number} is not key=value")
        if key in (VERSION_KEY, CHECKSUM_KEY) or key in fields:
            raise ChannelFileError(ERROR_MALFORMED, f"line {number}: key {key!r} repeated or reserved")
        fields[key] = value
    return fields


# --- negativa a escribir bajo /mnt/c dentro de los tests (RF-62) ------------------------------------------------------

def _is_windows_mount(path: str) -> bool:
    return path == WINDOWS_MOUNT or path.startswith(WINDOWS_MOUNT + "/")


def _resolves_to_windows_mount(path: str) -> bool:
    """Si `path` cae bajo `/mnt/c`, siguiendo los enlaces simbólicos. Cada tramo se compara como texto antes de mirarlo
    en el disco, así nunca se toca nada bajo `/mnt/c`. Demasiados saltos cuenta como sí."""
    pending = [part for part in os.path.abspath(path).split("/") if part]
    current, hops = "/", 0
    while pending:
        candidate = os.path.normpath(os.path.join(current, pending.pop(0)))
        if _is_windows_mount(candidate):
            return True
        if os.path.islink(candidate):
            hops += 1
            if hops > _MAX_LINK_HOPS:
                return True
            target = os.path.normpath(os.path.join(current, os.readlink(candidate)))
            pending = [part for part in target.split("/") if part] + pending
            current = "/"
            continue
        current = candidate
    return False


def check_write_allowed(path: str) -> None:
    """Fuera de los tests no hace nada. Dentro, rechaza escribir bajo `/mnt/c` (RF-62)."""
    if "PYTEST_CURRENT_TEST" not in os.environ:
        return
    if _resolves_to_windows_mount(path):
        raise ChannelWriteRefused(f"refusing to write {path!r} under {WINDOWS_MOUNT} inside the tests (RF-62)")


# --- T14: la orden (RF-28; plan.md §2.4) ----------------------------------------------------------------------------

def utc_text(moment: datetime) -> str:
    """`2026-11-02T12:45:24Z`: la hora en UTC, truncada al segundo. Una hora sin zona es un error."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError(f"{moment!r} has no time zone: channel times must be aware (UTC)")
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Instruction:
    """Una orden para el programa automático: las dos mitades de un plan. El programa verifica y nunca recalcula
    (plan.md T23): el tamaño y el estado de los topes llegan acá."""
    plan_number: int
    trade_id: str
    account_login: str
    symbol: str                   # el símbolo de MetaTrader
    side: str                     # buy o sell
    volume_half: Decimal
    stop: Decimal
    tp_a: Decimal
    tp_b: Decimal
    level_validation: Decimal
    level_invalidation: Decimal
    anchor_utc: datetime
    saved_utc: datetime
    risk_pct: Decimal
    balance_used: Decimal
    caps_checked_utc: datetime    # cuándo se verificaron los topes (caps_state=ok@...)
    # T62: los límites con que el programa verifica la orden antes de colocar (RF-28). Llegan acá porque el programa no
    # tiene configuración propia (plan T23, T26): una sola copia de cada valor, la del `.env` y `config/contract_specs.py`.
    spread_max_price: Decimal      # tope fijo del spread del activo (D39)
    spread_max_pct_of_risk: Decimal  # tope del spread en % de la unidad de riesgo (RF-21)
    max_exposed_analyses: int      # análisis con exposición (RF-23)
    risk_cap_tolerance: Decimal    # margen sobre el riesgo del balance en vivo (D38)
    commission_per_lot: Decimal    # comisión de ida y vuelta por lote (RF-10)
    contract_size: Decimal         # datos del contrato que tiene que informar MetaTrader (RF-12)
    volume_min: Decimal
    volume_step: Decimal
    # T63: segundos para que cada mitad quede con stop y objetivo en el servidor; si no, se cierra (RF-29)
    protection_timeout_s: int

    def __post_init__(self):
        if isinstance(self.plan_number, bool) or not isinstance(self.plan_number, int) or self.plan_number <= 0:
            raise ValueError(f"plan number {self.plan_number!r} must be a positive integer")
        if self.side not in SIDES:
            raise ValueError(f"side {self.side!r} must be one of {SIDES}")
        if not self.account_login.isdigit():
            raise ValueError(f"account login {self.account_login!r} must be digits only")
        if self.volume_half <= 0:
            raise ValueError(f"volume per half {self.volume_half} must be greater than 0")
        for name in ("spread_max_price", "spread_max_pct_of_risk", "risk_cap_tolerance", "commission_per_lot",
                     "contract_size", "volume_min", "volume_step"):
            if not isinstance(getattr(self, name), Decimal) or getattr(self, name) < 0:
                raise ValueError(f"{name} must be a Decimal of 0 or more, not {getattr(self, name)!r}")
        for name in ("max_exposed_analyses", "protection_timeout_s"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} {value!r} must be a positive integer")
        for moment in (self.anchor_utc, self.saved_utc, self.caps_checked_utc):
            utc_text(moment)


def instruction_expiry(saved_utc: datetime, written_utc: datetime, cfg: ExecutionConfig) -> datetime:
    """El menor entre el guardado + la ventana de confirmación y la escritura + la edad máxima de una orden (RF-28)."""
    return min(saved_utc + timedelta(minutes=cfg.confirm_window_min),
               written_utc + timedelta(seconds=cfg.instruction_max_age_s))


def checked_expiry(instruction: Instruction, written_utc: datetime, cfg: ExecutionConfig) -> datetime:
    """El vencimiento de la orden escrita a esa hora; `ValueError` si ya nacería vencida (no se escribe)."""
    expires_utc = instruction_expiry(instruction.saved_utc, written_utc, cfg)
    if expires_utc <= written_utc:
        raise ValueError(f"plan {instruction.plan_number}: the instruction would expire at {utc_text(expires_utc)}, "
                         f"not after it is written at {utc_text(written_utc)}")
    return expires_utc


def instruction_fields(instruction: Instruction, *, written_utc: datetime,
                       expires_utc: datetime) -> Dict[str, Value]:
    """Las claves de la orden, en el orden de plan.md §2.4."""
    i = instruction
    return {
        "plan_number": i.plan_number,
        "trade_id": i.trade_id,
        "account_login": i.account_login,
        "symbol": i.symbol,
        "side": i.side,
        "volume_half": i.volume_half,
        "stop": i.stop,
        "tp_a": i.tp_a,
        "tp_b": i.tp_b,
        "level_validation": i.level_validation,
        "level_invalidation": i.level_invalidation,
        "anchor_utc": utc_text(i.anchor_utc),
        "saved_utc": utc_text(i.saved_utc),
        "written_utc": utc_text(written_utc),
        "expires_utc": utc_text(expires_utc),
        "risk_pct": i.risk_pct,
        "balance_used": i.balance_used,
        "caps_state": f"ok@{utc_text(i.caps_checked_utc)}",
        "spread_max_price": i.spread_max_price,
        "spread_max_pct_of_risk": i.spread_max_pct_of_risk,
        "max_exposed_analyses": i.max_exposed_analyses,
        "risk_cap_tolerance": i.risk_cap_tolerance,
        "commission_per_lot": i.commission_per_lot,
        "contract_size": i.contract_size,
        "volume_min": i.volume_min,
        "volume_step": i.volume_step,
        "protection_timeout_s": i.protection_timeout_s,
    }


# --- T15: el estado y la lista de activos (RF-7, RF-38; plan.md §2.4) --------------------------------------------------

def parse_utc(text: str) -> datetime:
    """`2026-11-02T12:45:20Z` o `2026-11-02T12:46:01.123Z` → hora con zona UTC."""
    match = _UTC.match(text)
    if match is None:
        raise ChannelFileError(ERROR_MALFORMED, f"{text!r} is not a UTC time like 2026-11-02T12:45:20Z")
    moment = datetime.strptime(match.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    if match.group(2):
        moment += timedelta(microseconds=int(match.group(2)[1:].ljust(6, "0")))
    return moment


def _number(key: str, text: Optional[str]) -> Optional[Decimal]:
    if text is None:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation:
        value = None
    if value is None or not value.is_finite():
        raise ChannelFileError(ERROR_MALFORMED, f"{key}={text!r} is not a number")
    return value


def _flag(key: str, text: Optional[str]) -> Optional[bool]:
    if text is None:
        return None
    if text not in ("0", "1"):
        raise ChannelFileError(ERROR_MALFORMED, f"{key}={text!r} must be 0 or 1")
    return text == "1"


_SYMBOL_NUMBERS = ("bid", "ask", "contract_size", "tick_value", "tick_size", "volume_min", "volume_step", "volume_max",
                   "stops_level")
_SYMBOL_FIELDS = _SYMBOL_NUMBERS + ("last_tick_server", "trade_open", "sessions")


@dataclass(frozen=True)
class SymbolStatus:
    symbol: str
    bid: Optional[Decimal] = None
    ask: Optional[Decimal] = None
    last_tick_server: Optional[str] = None   # hora del servidor del broker, no UTC (RF-38)
    contract_size: Optional[Decimal] = None
    tick_value: Optional[Decimal] = None
    tick_size: Optional[Decimal] = None
    volume_min: Optional[Decimal] = None
    volume_step: Optional[Decimal] = None
    volume_max: Optional[Decimal] = None
    stops_level: Optional[Decimal] = None
    trade_open: Optional[bool] = None
    sessions: Optional[str] = None           # se interpreta en T22

    @property
    def spread(self) -> Optional[Decimal]:
        return None if self.bid is None or self.ask is None else self.ask - self.bid


@dataclass(frozen=True)
class PositionStatus:
    """Una posición abierta propia del programa automático (T31)."""
    ticket: int
    magic: int
    symbol: str
    side: str
    volume: Decimal
    price_open: Decimal
    sl: Optional[Decimal]          # None si no tiene (MetaTrader informa 0)
    tp: Optional[Decimal]


@dataclass(frozen=True)
class AccountStatus:
    written_utc: Optional[datetime]
    account_login: Optional[str]
    account_server: Optional[str]
    account_trade_mode: Optional[str]
    margin_mode: Optional[str]
    currency: Optional[str]
    balance: Optional[Decimal]
    terminal_trade_allowed: Optional[bool]
    ea_trade_allowed: Optional[bool]
    server_utc_offset_s: Optional[int] = None    # hora del servidor − UTC, en vivo (T22)
    symbols: Mapping[str, SymbolStatus] = field(default_factory=dict)
    extra: Mapping[str, str] = field(default_factory=dict)   # claves que esta versión no interpreta
    positions: Sequence[PositionStatus] = ()

    def age_seconds(self, now_utc: datetime) -> Optional[float]:
        return None if self.written_utc is None else (now_utc - self.written_utc).total_seconds()


_ACCOUNT_TEXT = ("account_login", "account_server", "account_trade_mode", "margin_mode", "currency")


def parse_status(fields: Mapping[str, str]) -> AccountStatus:
    """El estado del programa automático (plan.md §2.4)."""
    per_symbol: Dict[str, Dict[str, str]] = {}
    extra: Dict[str, str] = {}
    known = set(_ACCOUNT_TEXT) | {"written_utc", "balance", "terminal_trade_allowed", "ea_trade_allowed",
                                  "server_utc_offset_s"}
    positions_raw: Dict[str, Dict[str, str]] = {}
    for key, value in fields.items():
        symbol, dot, name = key.rpartition(".")
        if key.startswith("position."):
            _, n, name = (key.split(".", 2) + ["", ""])[:3]
            positions_raw.setdefault(n, {})[name] = value
        elif dot and name in _SYMBOL_FIELDS and _SYMBOL.match(symbol):
            per_symbol.setdefault(symbol, {})[name] = value
        elif key not in known:
            extra[key] = value
    symbols = {}
    for symbol, values in sorted(per_symbol.items()):
        numbers = {name: _number(f"{symbol}.{name}", values.get(name)) for name in _SYMBOL_NUMBERS}
        symbols[symbol] = SymbolStatus(symbol=symbol, last_tick_server=values.get("last_tick_server"),
                                       trade_open=_flag(f"{symbol}.trade_open", values.get("trade_open")),
                                       sessions=values.get("sessions"), **numbers)
    written = fields.get("written_utc")
    return AccountStatus(
        positions=_parse_positions(positions_raw),
        written_utc=None if written is None else parse_utc(written),
        **{key: fields.get(key) for key in _ACCOUNT_TEXT},
        balance=_number("balance", fields.get("balance")),
        terminal_trade_allowed=_flag("terminal_trade_allowed", fields.get("terminal_trade_allowed")),
        ea_trade_allowed=_flag("ea_trade_allowed", fields.get("ea_trade_allowed")),
        server_utc_offset_s=_integer("server_utc_offset_s", fields.get("server_utc_offset_s")),
        symbols=symbols, extra=extra)


_POSITION_FIELDS = ("ticket", "magic", "symbol", "side", "volume", "price_open", "sl", "tp")


def _parse_positions(raw: Mapping[str, Mapping[str, str]]) -> List[PositionStatus]:
    count = len(raw)
    if set(raw) != {str(n) for n in range(1, count + 1)}:
        raise ChannelFileError(ERROR_MALFORMED, "position keys must be position.<1..n>.<field>")
    positions = []
    for n in range(1, count + 1):
        values = raw[str(n)]
        if set(values) != set(_POSITION_FIELDS) or values["side"] not in SIDES:
            raise ChannelFileError(ERROR_MALFORMED, f"position.{n} needs {', '.join(_POSITION_FIELDS)}")
        sl, tp = (_number(f"position.{n}.{k}", values[k]) for k in ("sl", "tp"))
        positions.append(PositionStatus(
            ticket=_integer(f"position.{n}.ticket", values["ticket"]),
            magic=_integer(f"position.{n}.magic", values["magic"]), symbol=values["symbol"], side=values["side"],
            volume=_number(f"position.{n}.volume", values["volume"]),
            price_open=_number(f"position.{n}.price_open", values["price_open"]),
            sl=sl or None, tp=tp or None))
    return positions


def symbols_fields(symbols: Iterable[str], *, written_utc: datetime) -> Dict[str, Value]:
    names = sorted(set(symbols))
    for name in names:
        if not isinstance(name, str) or not _SYMBOL.match(name) or "," in name:
            raise ValueError(f"symbol {name!r} must be letters, digits, '.', '_' or '-'")
    return {"written_utc": utc_text(written_utc), "symbols": ",".join(names)}


# --- T16: eventos (RF-37) --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Event:
    uid: str
    at_utc: datetime
    kind: str
    plan_number: Optional[int]
    half: Optional[str]
    fields: Mapping[str, str]     # la línea entera, para guardarla tal cual en `order_event.payload`


@dataclass(frozen=True)
class EventProblem:
    source: str                   # archivo y número de línea
    reason: str                   # bad_line o uid_conflict
    detail: str


@dataclass(frozen=True)
class EventsRead:
    events: List[Event]
    problems: List[EventProblem]
    pending: int                  # líneas todavía sin terminar (sin salto final)


def parse_event_line(text: str) -> Event:
    """Una línea `at=...|uid=...|kind=...|...` (sin el salto). `ValueError` si no se puede leer."""
    fields: Dict[str, str] = {}
    for part in text.split("|"):
        key, sep, value = part.partition("=")
        if not sep or not _KEY.match(key) or not _VALUE.match(value) or key in fields:
            raise ValueError(f"part {part!r} is not a new key=value")
        fields[key] = value
    for key in ("at", "uid", "kind"):
        if not fields.get(key):
            raise ValueError(f"missing {key}")
    try:
        at_utc = parse_utc(fields["at"])
    except ChannelFileError as e:
        raise ValueError(str(e)) from None
    plan = fields.get("plan")
    if plan is not None and not plan.isdigit():
        raise ValueError(f"plan {plan!r} is not a number")
    half = fields.get("half")
    if half is not None and half not in HALVES:
        raise ValueError(f"half {half!r} is not A or B")
    return Event(uid=fields["uid"], at_utc=at_utc, kind=fields["kind"], plan_number=None if plan is None else int(plan),
                 half=half, fields=fields)


def parse_event_logs(logs: Sequence[tuple]) -> EventsRead:
    """`logs`: pares (nombre, contenido en bytes), en orden. Junta los eventos completos sin repetir `uid`."""
    events: Dict[str, Event] = {}
    problems: List[EventProblem] = []
    pending = 0
    for name, data in logs:
        chunks = data.split(b"\n")
        if chunks[-1] != b"":
            pending += 1                                  # la última línea todavía no terminó
        for number, chunk in enumerate(chunks[:-1], start=1):
            source = f"{name}:{number}"
            if chunk.endswith(b"\r"):
                chunk = chunk[:-1]
            if not chunk:
                continue
            try:
                event = parse_event_line(chunk.decode("ascii"))
            except (UnicodeDecodeError, ValueError) as e:
                problems.append(EventProblem(source, "bad_line", str(e)))
                continue
            seen = events.get(event.uid)
            if seen is None:
                events[event.uid] = event
            elif dict(seen.fields) != dict(event.fields):
                problems.append(EventProblem(source, "uid_conflict", f"uid {event.uid} already read with other data"))
    return EventsRead(events=list(events.values()), problems=problems, pending=pending)


# --- T17: pedidos y respuestas (RF-6, RF-38, RF-44) ------------------------------------------------------------------

class MinuteCandle(NamedTuple):
    time: datetime                # apertura de la vela, UTC con zona
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


_DEAL_TEXT = ("type", "entry", "symbol", "reason", "comment")
_DEAL_NUMBERS = ("volume", "price", "profit", "commission", "swap", "fee")
_DEAL_INTEGERS = ("ticket", "magic", "position_id")


@dataclass(frozen=True)
class Deal:
    """Una transacción del historial de la cuenta (MetaTrader: `DEAL_*`)."""
    ticket: int
    time: datetime                # UTC con zona
    type: str                     # buy, sell, balance, ...
    entry: Optional[str] = None   # in, out, inout, out_by
    symbol: Optional[str] = None
    volume: Optional[Decimal] = None
    price: Optional[Decimal] = None
    profit: Optional[Decimal] = None
    commission: Optional[Decimal] = None
    swap: Optional[Decimal] = None
    fee: Optional[Decimal] = None
    magic: Optional[int] = None
    position_id: Optional[int] = None
    reason: Optional[str] = None
    comment: Optional[str] = None


def new_request_id(now_utc: datetime) -> str:
    return f"{now_utc.astimezone(timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(4)}"


def _count(fields: Mapping[str, str]) -> int:
    count = fields.get("count", "")
    if not count.isdigit():
        raise ChannelFileError(ERROR_MALFORMED, f"count={count!r} is not a number")
    return int(count)


def _integer(key: str, text: Optional[str]) -> Optional[int]:
    if text is None:
        return None
    if not re.fullmatch(r"-?\d+", text):
        raise ChannelFileError(ERROR_MALFORMED, f"{key}={text!r} is not an integer")
    return int(text)


def parse_candles(fields: Mapping[str, str]) -> List[MinuteCandle]:
    count = _count(fields)
    numbers = {str(n) for n in range(1, count + 1)}
    if any(key.startswith("candle.") and key[len("candle."):] not in numbers for key in fields):
        raise ChannelFileError(ERROR_MALFORMED, "candle keys do not match count")
    candles = []
    for n in range(1, count + 1):
        key = f"candle.{n}"
        parts = fields.get(key, "").split(",")
        if len(parts) != 5:
            raise ChannelFileError(ERROR_MALFORMED, f"{key} must be time,open,high,low,close")
        candle = MinuteCandle(parse_utc(parts[0]), *(_number(key, part) for part in parts[1:]))
        if candles and candle.time <= candles[-1].time:
            raise ChannelFileError(ERROR_MALFORMED, f"{key} is not after the previous candle")
        if not candle.low <= min(candle.open, candle.close) <= max(candle.open, candle.close) <= candle.high:
            raise ChannelFileError(ERROR_MALFORMED, f"{key} has open or close outside low-high")
        candles.append(candle)
    return candles


def parse_deals(fields: Mapping[str, str]) -> List[Deal]:
    count = _count(fields)
    numbers = {str(n) for n in range(1, count + 1)}
    known = set(_DEAL_TEXT) | set(_DEAL_NUMBERS) | set(_DEAL_INTEGERS) | {"time"}
    per_deal: Dict[str, Dict[str, str]] = {}
    for key, value in fields.items():
        if key.startswith("deal."):
            _, n, name = (key.split(".", 2) + ["", ""])[:3]
            if n not in numbers or name not in known:
                raise ChannelFileError(ERROR_MALFORMED, f"{key} is not deal.<1..count>.<field>")
            per_deal.setdefault(n, {})[name] = value
    deals = []
    for n in range(1, count + 1):
        values = per_deal.get(str(n), {})
        if "ticket" not in values or "time" not in values or "type" not in values:
            raise ChannelFileError(ERROR_MALFORMED, f"deal.{n} needs ticket, time and type")
        deals.append(Deal(
            time=parse_utc(values["time"]),
            **{name: values.get(name) for name in _DEAL_TEXT},
            **{name: _number(f"deal.{n}.{name}", values.get(name)) for name in _DEAL_NUMBERS},
            **{name: _integer(f"deal.{n}.{name}", values.get(name)) for name in _DEAL_INTEGERS}))
    return deals


# --- interfaz y canal por archivos --------------------------------------------------------------------------------

class Channel(ABC):
    """El intercambio con el programa automático (plan.md T27). Una dirección es una o más partes de letras, dígitos,
    `_` o `-` separadas por `/` (`status`, `instructions/1000042`)."""

    @abstractmethod
    def write_message(self, address: str, fields: Mapping[str, Value]) -> None:
        """Escribe el mensaje completo; reemplaza el anterior de esa dirección de una vez."""

    @abstractmethod
    def read_message(self, address: str) -> Optional[Dict[str, str]]:
        """El mensaje de esa dirección, o `None` si no hay. Uno roto es `ChannelFileError`."""

    def write_instruction(self, instruction: Instruction, *, written_utc: datetime, cfg: ExecutionConfig) -> datetime:
        """Escribe la orden en `instructions/<plan_number>` y devuelve su vencimiento. Una orden que ya nace vencida no
        se escribe (`ValueError`)."""
        utc_text(written_utc)
        expires_utc = checked_expiry(instruction, written_utc, cfg)
        self.write_message(f"{INSTRUCTIONS}/{instruction.plan_number}",
                           instruction_fields(instruction, written_utc=written_utc, expires_utc=expires_utc))
        return expires_utc

    @abstractmethod
    def read_events(self) -> EventsRead:
        """Todos los eventos completos del programa automático, sin repetir `uid`."""

    @abstractmethod
    def delete_message(self, address: str) -> None:
        """Borra el mensaje de esa dirección; no hace nada si no existe."""

    def request(self, kind: str, params: Mapping[str, Value], *, timeout_s: float,
                clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
                sleep: Callable[[float], None] = time.sleep, poll_s: float = 0.5) -> Dict[str, str]:
        """Escribe un pedido y espera su respuesta hasta `timeout_s`. Devuelve las claves de la respuesta."""
        request_id = new_request_id(clock())
        request, response = f"{REQUESTS}/{request_id}", f"{RESPONSES}/{request_id}"
        self.write_message(request, {"request_id": request_id, "kind": kind, **params,
                                     "written_utc": utc_text(clock())})
        deadline = clock() + timedelta(seconds=timeout_s)
        while True:
            fields = self.read_message(response)
            if fields is not None:
                break
            if clock() >= deadline:
                self.delete_message(request)
                raise ResponseTimeout(f"no response to {kind} request {request_id} in {timeout_s} s")
            sleep(poll_s)
        self.delete_message(request)
        self.delete_message(response)
        if fields.get("request_id") != request_id or fields.get("kind") != kind:
            raise ChannelFileError(ERROR_MALFORMED, f"response {request_id} does not answer this {kind} request")
        if fields.get("status") != "ok":
            raise RequestFailed(f"{kind} request {request_id}: {fields.get('error') or fields.get('status')}")
        return fields

    def request_candles(self, symbol: str, from_utc: datetime, to_utc: datetime, *, timeout_s: float,
                        **wait) -> List[MinuteCandle]:
        """Las velas de 1 minuto de `symbol` que abren entre `from_utc` y `to_utc` (RF-6)."""
        return parse_candles(self.request(REQUEST_CANDLES, {"symbol": symbol, "from_utc": utc_text(from_utc),
                                                            "to_utc": utc_text(to_utc)}, timeout_s=timeout_s, **wait))

    def request_deals(self, since_utc: datetime, *, timeout_s: float, **wait) -> List[Deal]:
        """Las transacciones de la cuenta desde `since_utc` (RF-44, topes de §3.4)."""
        return parse_deals(self.request(REQUEST_DEALS, {"since_utc": utc_text(since_utc)}, timeout_s=timeout_s,
                                        **wait))

    @abstractmethod
    def set_kill_switch(self, on: bool, *, at_utc: datetime, by: str) -> None:
        """Enciende o apaga el apagado de emergencia (RF-53, RF-54). Repetir el mismo estado no cambia nada."""

    @abstractmethod
    def kill_switch_on(self) -> bool:
        """Si el apagado de emergencia está encendido."""

    def read_status(self) -> Optional[AccountStatus]:
        """El último estado del programa automático, o `None` si todavía no escribió ninguno."""
        fields = self.read_message(STATUS)
        return None if fields is None else parse_status(fields)

    def write_symbols(self, symbols: Iterable[str], *, written_utc: datetime) -> None:
        """Los activos que el programa informa y puede operar (D5, RF-7). Cuáles están verificados lo decide T25."""
        self.write_message(SYMBOLS, symbols_fields(symbols, written_utc=written_utc))


def _check_address(address: str) -> List[str]:
    if not isinstance(address, str) or not _ADDRESS.match(address):
        raise ValueError(f"channel address {address!r} must be parts of letters, digits, '_' or '-' joined by '/'")
    return address.split("/")


class FileChannel(Channel):
    """El canal por archivos en la carpeta `root` (plan.md §2.4)."""

    def __init__(self, root: str):
        self.root = root

    @classmethod
    def for_account(cls, account: BrokerAccount) -> "FileChannel":
        """La carpeta del canal de esa cuenta; `ChannelNotConfigured` si falta `MT5_COMMON_FILES_DIR` o el login."""
        return cls(account.channel_dir)

    def path_of(self, address: str) -> str:
        return os.path.join(self.root, *_check_address(address)) + MESSAGE_SUFFIX

    def write_message(self, address: str, fields: Mapping[str, Value]) -> None:
        path = self.path_of(address)
        check_write_allowed(path)
        self._write_atomic(path, encode(fields))

    def _write_atomic(self, path: str, data: bytes) -> None:
        check_write_allowed(path)
        folder = os.path.dirname(path)
        os.makedirs(folder, exist_ok=True)
        tmp = os.path.join(folder, f".{os.path.basename(path)}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "xb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise

    def read_message(self, address: str) -> Optional[Dict[str, str]]:
        path = self.path_of(address)
        try:
            with open(path, "rb") as f:
                data = f.read()
        except FileNotFoundError:
            return None
        return decode(data)

    def delete_message(self, address: str) -> None:
        self._remove(self.path_of(address))

    @staticmethod
    def _remove(path: str) -> None:
        check_write_allowed(path)
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    @property
    def kill_switch_path(self) -> str:
        return os.path.join(self.root, KILL_SWITCH_FILE)

    def set_kill_switch(self, on: bool, *, at_utc: datetime, by: str) -> None:
        if not on:
            self._remove(self.kill_switch_path)
        elif not self.kill_switch_on():
            self._write_atomic(self.kill_switch_path, encode({"state": "on", "at_utc": utc_text(at_utc), "by": by}))

    def kill_switch_on(self) -> bool:
        return os.path.exists(self.kill_switch_path)

    def read_events(self) -> EventsRead:
        folder = os.path.join(self.root, EVENTS)
        try:
            names = sorted(name for name in os.listdir(folder) if _EVENT_FILE.match(name))
        except FileNotFoundError:
            names = []
        logs = []
        for name in names:
            with open(os.path.join(folder, name), "rb") as f:
                logs.append((f"{EVENTS}/{name}", f.read()))
        return parse_event_logs(logs)


# --- python -m tools.execution_channel status (plan.md §4.1) ---------------------------------------------------------

def format_status(status: AccountStatus, now_utc: datetime) -> List[str]:
    age = status.age_seconds(now_utc)
    lines = [
        f"Account {status.account_login} on {status.account_server} ({status.account_trade_mode}, {status.margin_mode}, "
        f"{status.currency}), balance {status.balance}",
        f"Written {utc_text(status.written_utc) if status.written_utc else 'unknown'}"
        + ("" if age is None else f", {age:.0f} s ago"),
        f"Trading allowed: terminal {status.terminal_trade_allowed}, program {status.ea_trade_allowed}",
    ]
    for symbol in status.symbols.values():
        lines.append(f"  {symbol.symbol}: bid {symbol.bid} ask {symbol.ask} spread {symbol.spread} "
                     f"open {symbol.trade_open} last tick (server) {symbol.last_tick_server}")
    return lines


def market_hours_line(status: "AccountStatus") -> str:
    """T69 (RF-57): la línea `MARKET_HOURS` del `.env` con las sesiones que informa el programa, en hora del servidor:
    `;` entre activos y `,` entre días (el estado separa los días con `;`)."""
    parts = [f"{symbol}={info.sessions.replace(';', ',')}" for symbol, info in sorted(status.symbols.items())
             if info.sessions]
    return "MARKET_HOURS=" + ";".join(parts)


def main(argv: Optional[Sequence[str]] = None, *, account: Optional[BrokerAccount] = None,
         now_utc: Optional[datetime] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["status"], ["symbols"], ["market-hours"]):
        print("usage: python -m tools.execution_channel status | symbols | market-hours", file=sys.stderr)
        return 2
    if account is None:
        from config.execution import BROKER_ACCOUNT
        account = BROKER_ACCOUNT
    try:
        channel = FileChannel.for_account(account)
        if args == ["symbols"]:               # T60: la lista de activos verificados, sin abrir blast_master
            from tools.execution_engine import write_symbols_list
            symbols = write_symbols_list(channel, now_utc=now_utc or datetime.now(timezone.utc))
            print(f"symbols.txt: {', '.join(symbols) or '(no verified symbol)'}")
            return 0
        status = channel.read_status()
    except ChannelNotConfigured as e:
        print(f"Channel not configured: {e}", file=sys.stderr)
        return 1
    except ChannelFileError as e:
        print(f"Status file unusable: {e}", file=sys.stderr)
        return 1
    if status is None:
        print(f"No status yet in {channel.root}", file=sys.stderr)
        return 1
    if args == ["market-hours"]:
        print(market_hours_line(status))
        return 0
    print("\n".join(format_status(status, now_utc or datetime.now(timezone.utc))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
