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

T34: planes y eventos de cada cuenta.
- `insert_plan` escribe un plan con su número (`plan_number_for`, T7). `order_plan` solo acepta inserciones y el número
  depende del `id`, así que se calcula el próximo `id` y se escriben los dos de una vez; si otro proceso tomó ese `id`,
  la clave lo rechaza y se reintenta.
- `insert_event` agrega un evento; un `event_uid` repetido no hace nada (devuelve `False`).
- Horas: los planes guardan la hora de Guatemala sin zona, como el resto de la DB; los eventos, UTC sin zona.
  `plan_record` y `status_event` los pasan a lo que leen las reglas (UTC con zona).
- `read_accounts` lee los planes y eventos de varias cuentas en solo lectura (`mode=ro`, columnas explícitas, sin
  migrar); una DB sin las tablas nuevas cuenta como "sin planes". Las cuatro cuentas del diario operan en la misma
  cuenta demo, así que la exposición (`exposed_analyses`, RF-23) y las operaciones cerradas para los topes
  (`closed_trades`, RF-24) se suman entre todas las de `REAL_ACCOUNTS`.

T47: `sent_plan_numbers` da los planes enviados de un análisis (con evento `sent`); la reparación no deja purgar un
análisis que tenga alguno (RF-49). Los planes y eventos no tienen clave foránea: si el análisis se purga, quedan como
historial con su `trade_id`.
"""
import fcntl
import json
import logging
import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import AbstractSet, Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config.auto_resolution import ACCOUNTS_DATA_DIR
from config.execution import ExecutionConfig, plan_number_for
from core.execution_rules import ClosedTrade
from core.execution_status import PlanRecord, analysis_state
from tools.database import OrderEvent, OrderPlan

EXECUTION_DIR = "execution"
CONTROL_LOG_NAME = "control_log.jsonl"
CONTROL_KILL_SWITCH = "kill_switch"
CONTROL_WEEKLY_PAUSE_LIFTED = "weekly_pause_lifted"
CONTROL_STAGE2_TEST = "stage2_test"
CONTROL_PLAN_REVIEW = "plan_review"                  # T32b, T45b: un plan revisado a mano en la Etapa 1
CONTROL_GOLDEN_MASTER_PASSED = "golden_master_passed"  # T37b: lo deja T67 al aprobar el golden master (RF-61)
CONTROL_KINDS = (CONTROL_KILL_SWITCH, CONTROL_WEEKLY_PAUSE_LIFTED, CONTROL_STAGE2_TEST, CONTROL_PLAN_REVIEW,
                 CONTROL_GOLDEN_MASTER_PASSED)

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


# --- T34: planes y eventos de cada cuenta (RF-1, RF-23) ---------------------------------------------------------------

GUATEMALA_OFFSET = timedelta(hours=6)          # UTC = hora de Guatemala + 6 h (sin horario de verano)
PLAN_COLUMNS = ("plan_number", "trade_id", "account_key", "kind", "mode", "created_at", "anchor_at", "saved_at",
                "symbol", "direction", "entry_ref", "stop", "tp_a", "tp_b", "unit", "volume_total", "volume_half",
                "balance_used", "risk_pct", "commission_per_lot", "spread_at_calc", "reason", "caps_snapshot",
                "shadow_limit_entry", "detail")
# Columnas agregadas después de crear la tabla (T76e): una DB que el CLI todavía no migró no las tiene, y se leen como
# None en vez de fallar (la lectura es de solo lectura y nunca migra).
OPTIONAL_PLAN_COLUMNS = frozenset({"detail"})
EVENT_COLUMNS = ("event_uid", "plan_number", "trade_id", "source", "kind", "at_utc", "half", "payload")
_INSERT_ATTEMPTS = 5


def insert_plan(session: Session, *, account_key: str, **columns: Any) -> OrderPlan:
    """Agrega un plan con su `plan_number` y lo devuelve. Las horas, de Guatemala sin zona."""
    for name in ("created_at", "anchor_at", "saved_at"):
        if columns[name].tzinfo is not None:
            raise ValueError(f"{name}: plan times are Guatemala local time without a zone")
    for attempt in range(_INSERT_ATTEMPTS):
        next_id = (session.execute(select(func.max(OrderPlan.id))).scalar() or 0) + 1
        plan = OrderPlan(id=next_id, plan_number=plan_number_for(account_key, next_id), account_key=account_key,
                         **columns)
        session.add(plan)
        try:
            session.commit()
            return plan
        except IntegrityError:                      # otro proceso tomó ese id: se vuelve a calcular
            session.rollback()
    raise RuntimeError(f"could not insert a plan for account {account_key} after {_INSERT_ATTEMPTS} attempts")


def insert_event(session: Session, *, event_uid: str, plan_number: int, trade_id: str, source: str, kind: str,
                 at_utc: datetime, half: Optional[str] = None, payload: Optional[Mapping[str, Any]] = None) -> bool:
    """Agrega un evento; `False` si ese `event_uid` ya estaba."""
    if at_utc.tzinfo is None:
        raise ValueError("event times must be aware (UTC)")
    session.add(OrderEvent(event_uid=event_uid, plan_number=plan_number, trade_id=trade_id, source=source, kind=kind,
                           at_utc=at_utc.astimezone(timezone.utc).replace(tzinfo=None), half=half,
                           payload=json.dumps(dict(payload or {}), default=str, sort_keys=True)))
    try:
        session.commit()
        return True
    except IntegrityError:
        session.rollback()
        return False


@dataclass(frozen=True)
class StoredEvent:
    """Un evento leído de la DB, con la hora en UTC con zona y el payload como diccionario."""
    event_uid: str
    plan_number: int
    trade_id: str
    source: str
    kind: str
    at_utc: datetime
    half: Optional[str]
    payload: Mapping[str, Any]


def status_event(row: Mapping[str, Any]) -> StoredEvent:
    at = row["at_utc"]
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    payload = row["payload"]
    return StoredEvent(row["event_uid"], row["plan_number"], row["trade_id"], row["source"], row["kind"],
                       at.replace(tzinfo=timezone.utc), row["half"],
                       json.loads(payload) if isinstance(payload, str) else dict(payload or {}))


def plan_record(row: Mapping[str, Any]) -> PlanRecord:
    saved = row["saved_at"]
    saved = datetime.fromisoformat(saved) if isinstance(saved, str) else saved
    return PlanRecord(plan_number=row["plan_number"], trade_id=row["trade_id"], mode=row["mode"], reason=row["reason"],
                      saved_utc=(saved + GUATEMALA_OFFSET).replace(tzinfo=timezone.utc))


@dataclass(frozen=True)
class AccountRows:
    plans: List[Dict[str, Any]] = field(default_factory=list)
    events: List[StoredEvent] = field(default_factory=list)


def _read_table(con: sqlite3.Connection, table: str, columns: Sequence[str],
                optional: AbstractSet[str] = frozenset()) -> List[Dict[str, Any]]:
    """Las filas de `table` con `columns`. Una columna de `optional` que la tabla no tiene se lee como None."""
    present = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
    if not present:
        return []
    asked = [c for c in columns if c in present or c not in optional]
    cursor = con.execute(f"SELECT {', '.join(asked)} FROM {table} ORDER BY id")
    return [{**dict.fromkeys(columns), **dict(zip(asked, row))} for row in cursor]


def read_accounts(accounts: Mapping[str, str], data_dir: Optional[str] = None) -> Dict[str, AccountRows]:
    """Planes y eventos de cada cuenta (clave → archivo de la DB), en solo lectura. Una DB que no existe se saltea."""
    out: Dict[str, AccountRows] = {}
    for key, filename in sorted(accounts.items()):
        path = os.path.join(ACCOUNTS_DATA_DIR if data_dir is None else data_dir, filename)
        if not os.path.exists(path):
            continue
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            plans = _read_table(con, "order_plan", PLAN_COLUMNS, OPTIONAL_PLAN_COLUMNS)
            events = [status_event(row) for row in _read_table(con, "order_event", EVENT_COLUMNS)]
        finally:
            con.close()
        out[key] = AccountRows(plans, events)
    return out


def _by_analysis(rows: AccountRows) -> Dict[str, Tuple[List[PlanRecord], List[StoredEvent]]]:
    grouped: Dict[str, Tuple[List[PlanRecord], List[StoredEvent]]] = {}
    for row in rows.plans:
        grouped.setdefault(row["trade_id"], ([], []))[0].append(plan_record(row))
    for e in rows.events:
        if e.trade_id in grouped:
            grouped[e.trade_id][1].append(e)
    return grouped


def exposed_analyses(accounts_rows: Mapping[str, AccountRows], *, now_utc: datetime, cfg: ExecutionConfig,
                     live_plans: AbstractSet[int] = frozenset()) -> List[Tuple[str, str]]:
    """Los análisis expuestos de todas las cuentas, como pares (cuenta, análisis), para `exposure_check` (RF-23).
    `live_plans`: los planes con posición o transacción propia en la cuenta; una orden enviada de esos planes no vence
    por falta de eventos (revisión A1)."""
    exposed = []
    for key, rows in sorted(accounts_rows.items()):
        for trade_id, (plans, events) in sorted(_by_analysis(rows).items()):
            live = any(p.plan_number in live_plans for p in plans)
            if analysis_state(plans, events, now_utc=now_utc, cfg=cfg, has_position_or_deal=live).exposed:
                exposed.append((key, trade_id))
    return exposed


def _money(payload: Mapping[str, Any]) -> Decimal:
    return sum((Decimal(str(payload[k])) for k in ("profit", "commission", "swap") if payload.get(k) is not None),
               Decimal("0"))


def closed_trades(accounts_rows: Mapping[str, AccountRows], *, now_utc: datetime,
                  cfg: ExecutionConfig) -> List[ClosedTrade]:
    """Las operaciones del programa ya cerradas, de todas las cuentas, para los topes (RF-24, RF-25): la hora en que
    cerró la última mitad (la de la máquina de estados) y la suma de resultado, comisión y swap de sus eventos."""
    trades = []
    for rows in accounts_rows.values():
        for trade_id, (plans, events) in _by_analysis(rows).items():
            state = analysis_state(plans, events, now_utc=now_utc, cfg=cfg)
            if not state.closed or state.plan_number is None:
                continue
            plan_events = [e for e in events if e.plan_number == state.plan_number]
            trades.append(ClosedTrade(state.plan_number, (state.closed_at_utc,),
                                      sum((_money(e.payload) for e in plan_events), Decimal("0"))))
    return sorted(trades, key=lambda t: t.plan_number)


def sent_plan_numbers(session: Session, trade_id: str) -> List[int]:
    """Los planes de un análisis que llegaron a enviarse (RF-49): con `sent` o con algún evento del programa."""
    rows = session.query(OrderEvent.plan_number).filter(
        OrderEvent.trade_id == trade_id, (OrderEvent.kind == "sent") | (OrderEvent.source == "ea")).distinct()
    return sorted(r[0] for r in rows)
