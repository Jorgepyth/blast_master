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
"""
import hashlib
import os
import re
import secrets
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Dict, List, Mapping, Optional, Union

from config.execution import BrokerAccount

PROTOCOL_VERSION = 1
SUPPORTED_VERSIONS = frozenset({PROTOCOL_VERSION})
VERSION_KEY = "version"
CHECKSUM_KEY = "checksum"
MESSAGE_SUFFIX = ".txt"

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
