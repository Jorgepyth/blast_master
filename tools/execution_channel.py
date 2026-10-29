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
"""
import hashlib
import os
import re
import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Mapping, Optional, Union

from config.execution import BrokerAccount, ExecutionConfig

PROTOCOL_VERSION = 1
SUPPORTED_VERSIONS = frozenset({PROTOCOL_VERSION})
VERSION_KEY = "version"
CHECKSUM_KEY = "checksum"
MESSAGE_SUFFIX = ".txt"
INSTRUCTIONS = "instructions"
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

Value = Union[str, int, Decimal]


class ChannelFileError(ValueError):
    """Un mensaje del canal que no se puede usar; `code` es `malformed`, `bad_checksum` o `unsupported_version`."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


class ChannelWriteRefused(RuntimeError):
    """Escribir bajo `/mnt/c` desde los tests (RF-62)."""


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

    def __post_init__(self):
        if isinstance(self.plan_number, bool) or not isinstance(self.plan_number, int) or self.plan_number <= 0:
            raise ValueError(f"plan number {self.plan_number!r} must be a positive integer")
        if self.side not in SIDES:
            raise ValueError(f"side {self.side!r} must be one of {SIDES}")
        if not self.account_login.isdigit():
            raise ValueError(f"account login {self.account_login!r} must be digits only")
        if self.volume_half <= 0:
            raise ValueError(f"volume per half {self.volume_half} must be greater than 0")
        for moment in (self.anchor_utc, self.saved_utc, self.caps_checked_utc):
            utc_text(moment)


def instruction_expiry(saved_utc: datetime, written_utc: datetime, cfg: ExecutionConfig) -> datetime:
    """El menor entre el guardado + la ventana de confirmación y la escritura + la edad máxima de una orden (RF-28)."""
    return min(saved_utc + timedelta(minutes=cfg.confirm_window_min),
               written_utc + timedelta(seconds=cfg.instruction_max_age_s))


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
    }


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
        expires_utc = instruction_expiry(instruction.saved_utc, written_utc, cfg)
        if expires_utc <= written_utc:
            raise ValueError(f"plan {instruction.plan_number}: the instruction would expire at {utc_text(expires_utc)}, "
                             f"not after it is written at {utc_text(written_utc)}")
        self.write_message(f"{INSTRUCTIONS}/{instruction.plan_number}",
                           instruction_fields(instruction, written_utc=written_utc, expires_utc=expires_utc))
        return expires_utc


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
        data = encode(fields)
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
