"""
tools/execution_store.py — planes y eventos en las DBs de cuenta (spec 003, RF-1, RF-23 a RF-25, RF-49, RF-53, NFR-1;
plan.md §2.1 a §2.3).

Guarda y lee `order_plan` y `order_event` de cada cuenta, suma entre las cuentas de `REAL_ACCOUNTS` y lleva el registro
de control global. Se completa en T34.

T18: el registro de control global (`<ACCOUNTS_DATA_DIR>/execution/control_log.jsonl`, plan.md §2.3), una línea JSON
por acción del operador: encender o apagar el apagado de emergencia, levantar la pausa semanal, registrar una prueba de
la Etapa 2. Solo se agregan líneas, con el archivo tomado (`fcntl.flock`), como `.data/p2_model_log.jsonl`. Las horas
son de Guatemala sin zona, como en la DB; una hora con zona es un error, para no mezclar. Si una escritura anterior
quedó cortada, la línea nueva empieza en su propio renglón y la cortada se saltea al leer.
"""
import fcntl
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from config.auto_resolution import ACCOUNTS_DATA_DIR

EXECUTION_DIR = "execution"
CONTROL_LOG_NAME = "control_log.jsonl"
CONTROL_KILL_SWITCH = "kill_switch"
CONTROL_WEEKLY_PAUSE_LIFTED = "weekly_pause_lifted"
CONTROL_STAGE2_TEST = "stage2_test"
CONTROL_KINDS = (CONTROL_KILL_SWITCH, CONTROL_WEEKLY_PAUSE_LIFTED, CONTROL_STAGE2_TEST)

logger = logging.getLogger(__name__)


def control_log_path(data_dir: Optional[str] = None) -> str:
    return os.path.join(ACCOUNTS_DATA_DIR if data_dir is None else data_dir, EXECUTION_DIR, CONTROL_LOG_NAME)


def _local_text(key: str, moment: datetime) -> str:
    if moment.tzinfo is not None:
        raise ValueError(f"{key}: control log times are Guatemala local time without a zone, got {moment!r}")
    return moment.isoformat(timespec="seconds")


def append_control(kind: str, *, at: datetime, data_dir: Optional[str] = None, **fields: Any) -> Dict[str, Any]:
    """Agrega una acción del operador y la devuelve tal como quedó escrita."""
    if kind not in CONTROL_KINDS:
        raise ValueError(f"control kind {kind!r} must be one of {CONTROL_KINDS}")
    entry: Dict[str, Any] = {"at": _local_text("at", at), "kind": kind}
    for key, value in fields.items():
        entry[key] = _local_text(key, value) if isinstance(value, datetime) else value
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    path = control_log_path(data_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            handle.seek(0)
            text = handle.read()
            if text and not text.endswith("\n"):
                handle.write("\n")   # una escritura anterior quedó cortada: esa línea queda sola
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
    return entry


def read_control_log(data_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Las acciones registradas, en orden. Salta la línea que todavía se está escribiendo y las ilegibles."""
    try:
        with open(control_log_path(data_dir), encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return []
    entries = []
    for number, line in enumerate(text.split("\n")[:-1], start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            logger.warning("control log line %d is not JSON; skipped", number)
            continue
        if isinstance(entry, dict) and entry.get("kind") in CONTROL_KINDS:
            entries.append(entry)
        else:
            logger.warning("control log line %d has no known kind; skipped", number)
    return entries
