"""
config/execution.py — configuración de las órdenes automáticas en la cuenta demo (spec 003, RF-11, RF-14; spec.md
"Configuración"; plan.md §1, §2.6).

Las claves se leen del `.env` del repo (anclado vía `__file__`, como `config/auto_resolution.py`) con sus valores por
defecto. Los límites que vienen de decisiones del usuario (D4, D7, D10/D30, D17, D18, D38) se pueden ajustar más
estrictos, nunca más flojos: un valor más flojo es un error y el sistema no arranca (RF-11).

`load_execution_config(env)` es una función pura sobre un diccionario, para que los tests no tengan que recargar el
módulo; `CONFIG` es esa misma función aplicada al entorno real al importar.

`BrokerAccount` junta los datos de la cuenta del broker (T3, plan.md T29) y deriva la carpeta del canal,
`MT5_COMMON_FILES_DIR/BlastMaster/<número de cuenta>` (plan.md §2.4, T25). Sin carpeta o sin número, el canal queda
desactivado: nunca se arma una ruta por defecto (RF-62). Esta spec solo admite cuentas demo (D24, D26).
"""
import os
import posixpath
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Callable, Dict, Mapping, Optional, Tuple

from dotenv import load_dotenv

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))

EXECUTION_MODES = ("off", "suggest", "confirm", "auto")
DEFAULT_DEMO_SERVER = "ICMarketsSC-Demo"
DEFAULT_METAEDITOR_PATH = r"C:\Program Files\MetaTrader 5\MetaEditor64.exe"

# Número mágico de las posiciones (plan.md §2.5). Es parte del protocolo con el programa automático, no se configura:
# cambiarlo dejaría sin dueño a las posiciones ya abiertas.
MAGIC_BASE = 300300000000
# Los números de plan de las pruebas a mano de T76 en la demo (`tools/demo_t76_orders.py`): fuera del rango de cualquier
# cuenta real [000-003] o del probador [999]. El panel de apertura no muestra sus avisos (U8, D1 = convivir).
RESERVED_TEST_PLAN_FIRST = 998_000_001
RESERVED_TEST_PLAN_LAST = 998_000_099


class ExecutionConfigError(ValueError):
    """Un valor del `.env` inválido o más flojo que una decisión del usuario."""


class ChannelNotConfigured(ExecutionConfigError):
    """Falta `MT5_COMMON_FILES_DIR` o `DEMO_ACCOUNT_LOGIN`: el canal con el programa automático está desactivado."""


# --- Número de plan y número mágico (T7, RF-35; plan.md §2.5) ------------------------------------------------------
# plan_number = índice de la cuenta × 1 000 000 + id del plan en su DB (cuentas 000 a 999, hasta un millón de planes
# cada una). Número mágico = MAGIC_BASE + plan × 10 + mitad (1 = A, 2 = B). Propio: MAGIC_BASE ≤ número < MAGIC_BASE +
# 10^10. El programa automático usa la misma cuenta del lado de MQL5.
PLANS_PER_ACCOUNT = 1_000_000
MAX_ACCOUNT_INDEX = 999
MAX_PLAN_NUMBER = MAX_ACCOUNT_INDEX * PLANS_PER_ACCOUNT + PLANS_PER_ACCOUNT - 1
OWN_MAGIC_SPAN = 10 ** 10
HALF_CODES = {"A": 1, "B": 2}


def plan_number_for(account_key: str, local_id: int) -> int:
    """`plan_number` de un plan: `"001"` y `id` 42 dan `1000042`."""
    if not (account_key.isdigit() and 0 <= int(account_key) <= MAX_ACCOUNT_INDEX):
        raise ExecutionConfigError(f"account key {account_key!r} must be a number from 000 to 999")
    if not 1 <= local_id < PLANS_PER_ACCOUNT:
        raise ExecutionConfigError(f"plan id {local_id} is out of range 1..{PLANS_PER_ACCOUNT - 1}")
    return int(account_key) * PLANS_PER_ACCOUNT + local_id


def account_key_of(plan_number: int) -> str:
    """La cuenta del diario a la que pertenece un plan: `1000042` es de `"001"`."""
    return f"{plan_number // PLANS_PER_ACCOUNT:03d}"


def magic_for(plan_number: int, half: str) -> int:
    """Número mágico de una mitad: plan `1000042` y mitad `A` dan `300310000421`."""
    if half not in HALF_CODES:
        raise ExecutionConfigError(f"half {half!r} must be A or B")
    if not 1 <= plan_number <= MAX_PLAN_NUMBER:
        raise ExecutionConfigError(f"plan number {plan_number} is out of range 1..{MAX_PLAN_NUMBER}")
    return MAGIC_BASE + plan_number * 10 + HALF_CODES[half]


def is_own_magic(magic: int) -> bool:
    """Si una posición u orden es del programa automático de blast_master (RF-35)."""
    return MAGIC_BASE <= magic < MAGIC_BASE + OWN_MAGIC_SPAN


def decode_magic(magic: int) -> Tuple[int, str]:
    """`(plan_number, mitad)` de un número mágico propio; error si es ajeno o está mal formado."""
    if not is_own_magic(magic):
        raise ExecutionConfigError(f"magic number {magic} is not ours")
    plan_number, code = divmod(magic - MAGIC_BASE, 10)
    halves = {v: k for k, v in HALF_CODES.items()}
    if code not in halves or plan_number < 1:
        raise ExecutionConfigError(f"magic number {magic} does not encode a plan and a half")
    return plan_number, halves[code]


@dataclass(frozen=True)
class ExecutionConfig:
    mode: str
    risk_pct: Decimal
    risk_cap_tolerance: Decimal
    max_exposed_analyses: int
    daily_loss_cap_pct: Decimal
    weekly_loss_cap_pct: Decimal
    confirm_window_min: int
    instruction_max_age_s: int
    data_max_age_s: int
    clock_skew_max_s: int
    account_status_interval_s: int
    protection_timeout_s: int
    status_check_timeout_s: int
    unreconciled_after_h: int
    spread_max_pct_of_risk: Decimal
    shadow_limit_expiry_h: int
    demo_server: str
    mt5_metaeditor_path: str
    commission_per_lot: Mapping[str, Decimal] = field(default_factory=dict)  # por activo; se confirma en la Etapa 0 (T70)
    demo_account_login: Optional[str] = None
    mt5_common_files_dir: Optional[str] = None     # sin valor por defecto (RF-62)
    notion_origin_property: Optional[str] = None   # Notion recibe el origen solo si existe la propiedad (plan T17)
    spread_max_price: Mapping[str, Decimal] = field(default_factory=dict)   # percentil 99 del pre-registro (D39)
    market_hours: Mapping[str, str] = field(default_factory=dict)           # texto por activo; se interpreta en T22


def _blank_to_none(raw: Optional[str]) -> Optional[str]:
    if raw is None:
        return None
    raw = raw.strip()
    return raw or None


def _decimal(key: str, raw: str) -> Decimal:
    try:
        value = Decimal(raw)
    except InvalidOperation:
        raise ExecutionConfigError(f"{key}={raw!r} is not a number") from None
    if not value.is_finite():
        raise ExecutionConfigError(f"{key}={raw!r} is not a number")
    return value


def _int(key: str, raw: str) -> int:
    value = _decimal(key, raw)
    if value != value.to_integral_value():
        raise ExecutionConfigError(f"{key}={raw!r} must be a whole number")
    return int(value)


# clave → (atributo, conversión, valor por defecto, tope decidido o None). El tope es inclusivo: se acepta un valor
# igual o más estricto (más chico) y se rechaza uno más grande.
_NUMERIC: Tuple[Tuple[str, str, Callable[[str, str], object], str, Optional[str]], ...] = (
    ("RISK_PCT", "risk_pct", _decimal, "1.0", "1.0"),                       # D4
    ("RISK_CAP_TOLERANCE", "risk_cap_tolerance", _decimal, "0.05", "0.05"),  # D38
    ("MAX_EXPOSED_ANALYSES", "max_exposed_analyses", _int, "3", "3"),        # D7
    ("DAILY_LOSS_CAP_PCT", "daily_loss_cap_pct", _decimal, "3", "3"),        # D10, D30
    ("WEEKLY_LOSS_CAP_PCT", "weekly_loss_cap_pct", _decimal, "6", "6"),      # D10, D30
    ("CONFIRM_WINDOW_MIN", "confirm_window_min", _int, "15", "15"),          # D17
    ("INSTRUCTION_MAX_AGE_S", "instruction_max_age_s", _int, "60", "60"),    # RF-28
    ("DATA_MAX_AGE_S", "data_max_age_s", _int, "60", "60"),                  # D18
    ("CLOCK_SKEW_MAX_S", "clock_skew_max_s", _int, "5", None),
    ("ACCOUNT_STATUS_INTERVAL_S", "account_status_interval_s", _int, "10", None),
    ("PROTECTION_TIMEOUT_S", "protection_timeout_s", _int, "10", None),
    ("STATUS_CHECK_TIMEOUT_S", "status_check_timeout_s", _int, "10", None),
    ("UNRECONCILED_AFTER_H", "unreconciled_after_h", _int, "24", None),
    ("SPREAD_MAX_PCT_OF_RISK", "spread_max_pct_of_risk", _decimal, "10", None),
    ("SHADOW_LIMIT_EXPIRY_H", "shadow_limit_expiry_h", _int, "4", None),
)


def _symbol_map(key: str, raw: Optional[str], convert: Callable[[str, str], object]) -> Dict[str, object]:
    """`SÍMBOLO=valor; SÍMBOLO=valor` → diccionario. Vacío si la clave no está."""
    out: Dict[str, object] = {}
    if raw is None:
        return out
    for part in raw.split(";"):
        part = part.strip()
        if not part:
            continue
        symbol, sep, value = part.partition("=")
        symbol, value = symbol.strip(), value.strip()
        if not sep or not symbol or not value:
            raise ExecutionConfigError(f"{key}: {part!r} must look like SYMBOL=value")
        out[symbol] = convert(key, value)
    return out


def _non_negative_money(key: str, raw: str) -> Decimal:
    """T70: la comisión de ida y vuelta por lote de un activo, en USD; 0 si la cuenta no cobra comisión."""
    value = _decimal(key, raw)
    if value < 0:
        raise ExecutionConfigError(f"{key}: {raw!r} must not be negative")
    return value


def _positive_price(key: str, raw: str) -> Decimal:
    value = _decimal(key, raw)
    if value <= 0:
        raise ExecutionConfigError(f"{key}: {raw!r} must be greater than 0")
    return value


def load_execution_config(env: Mapping[str, str]) -> ExecutionConfig:
    """La configuración a partir de un entorno (`os.environ` o un diccionario de prueba). Levanta
    `ExecutionConfigError` ante un valor inválido o más flojo que una decisión del usuario."""
    get = lambda key: _blank_to_none(env.get(key))  # noqa: E731

    mode = (get("EXECUTION_MODE") or "off").lower()
    if mode not in EXECUTION_MODES:
        raise ExecutionConfigError(f"EXECUTION_MODE={mode!r} must be one of {EXECUTION_MODES}")

    values = {"mode": mode}
    for key, attr, convert, default, cap in _NUMERIC:
        value = convert(key, get(key) or default)
        if value <= 0:
            raise ExecutionConfigError(f"{key}={value} must be greater than 0")
        if cap is not None and value > convert(key, cap):
            raise ExecutionConfigError(f"{key}={value} is looser than the decided limit {cap}; only stricter values "
                                       "are allowed")
        values[attr] = value

    return ExecutionConfig(
        **values,
        demo_server=get("DEMO_SERVER") or DEFAULT_DEMO_SERVER,
        mt5_metaeditor_path=get("MT5_METAEDITOR_PATH") or DEFAULT_METAEDITOR_PATH,
        commission_per_lot=_symbol_map("COMMISSION_PER_LOT", get("COMMISSION_PER_LOT"), _non_negative_money),
        demo_account_login=get("DEMO_ACCOUNT_LOGIN"),
        mt5_common_files_dir=get("MT5_COMMON_FILES_DIR"),
        notion_origin_property=get("NOTION_ORIGIN_PROPERTY"),
        spread_max_price=_symbol_map("SPREAD_MAX_PRICE", get("SPREAD_MAX_PRICE"), _positive_price),
        market_hours=_symbol_map("MARKET_HOURS", get("MARKET_HOURS"), lambda _key, raw: raw),
    )


# Todas las claves que lee este módulo (las documenta `.env.template`).
ENV_KEYS = ("EXECUTION_MODE",) + tuple(key for key, *_ in _NUMERIC) + (
    "COMMISSION_PER_LOT", "SPREAD_MAX_PRICE", "MARKET_HOURS", "DEMO_ACCOUNT_LOGIN", "DEMO_SERVER",
    "MT5_COMMON_FILES_DIR", "MT5_METAEDITOR_PATH", "NOTION_ORIGIN_PROPERTY",
)

CONFIG = load_execution_config(os.environ)


ACCOUNT_KINDS = ("demo",)   # la cuenta real será otra spec (D24)
CHANNEL_ROOT = "BlastMaster"


@dataclass(frozen=True)
class BrokerAccount:
    """Una cuenta del broker y la carpeta del canal de su programa automático. Agregar otra cuenta (la real, en una spec
    futura) es agregar otro objeto: el cálculo y el envío no cambian (plan.md T29, §10)."""
    login: Optional[str]
    server: str
    kind: str
    mode: str
    common_files_dir: Optional[str]

    def __post_init__(self):
        if self.kind not in ACCOUNT_KINDS:
            raise ExecutionConfigError(f"account kind {self.kind!r} is not supported: only demo accounts (spec 003, D24)")
        if self.login is not None and not self.login.isdigit():
            raise ExecutionConfigError(f"DEMO_ACCOUNT_LOGIN={self.login!r} must be the account number (digits only)")

    @property
    def channel_enabled(self) -> bool:
        return self.login is not None and self.common_files_dir is not None

    @property
    def channel_dir(self) -> str:
        """`<MT5_COMMON_FILES_DIR>/BlastMaster/<número de cuenta>`, ruta de WSL."""
        if self.common_files_dir is None:
            raise ChannelNotConfigured("MT5_COMMON_FILES_DIR is not set: the channel with MetaTrader is disabled")
        if self.login is None:
            raise ChannelNotConfigured("DEMO_ACCOUNT_LOGIN is not set: the channel with MetaTrader is disabled")
        return posixpath.join(self.common_files_dir.rstrip("/"), CHANNEL_ROOT, self.login)


def broker_account_from_config(cfg: ExecutionConfig) -> BrokerAccount:
    return BrokerAccount(login=cfg.demo_account_login, server=cfg.demo_server, kind="demo", mode=cfg.mode,
                         common_files_dir=cfg.mt5_common_files_dir)


BROKER_ACCOUNT = broker_account_from_config(CONFIG)
