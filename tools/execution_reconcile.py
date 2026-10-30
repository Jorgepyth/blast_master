"""
tools/execution_reconcile.py — eventos del programa automático, conciliación y Tactical Audit (spec 003, RF-37,
RF-43 a RF-46; plan.md §1, §3.8).

T40: `ingest_events` lleva los eventos completos del programa (`Channel.read_events`, T16) a `order_event` de la cuenta
del diario que corresponde: la cuenta sale del número de plan (`config.execution.account_key_of`) y el análisis, del
plan guardado en esa cuenta. El resto de las claves de la línea queda en el `payload`. Un `event_uid` ya ingerido no se
repite (la tabla lo tiene único). Un evento sin plan, o de un plan que no está en su cuenta, no se descarta en silencio:
va a `problems`, junto con las líneas ilegibles que informa el canal.

T49: la conciliación y la fila `demo_auto` (RF-44 a RF-46; plan §2.2, §3.8). `half_results` arma cada mitad con sus
eventos: entrada y volumen del `filled`; salida, resultado, comisión y swap del evento de cierre (`first_target`,
`final_target`, `stop`, `breakeven_missed`, `protection_failed`, `stop_out` sin mitad = todas, o `manual_intervention`
con `action=close`). Si alguna mitad llenada sigue abierta, todavía no hay nada que conciliar. `reconcile_operation`
compara con las transacciones (`core.execution_results.reconcile`): conciliada, crea una sola fila `demo_auto` por
operación (`order_plan_number`) con la tabla de §2.2 y el nivel de ansiedad y la justificación de la confirmación (T36),
y anota `reconciled`; con diferencias, anota `reconcile_mismatch` con el detalle, una sola vez. Los campos de juicio
quedan vacíos (RF-47).
"""
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy.orm import Session

from config.contract_specs import CONTRACT_SPECS
from config.execution import account_key_of
from core.execution_results import RECONCILE_MISMATCH, RECONCILED, HalfResult, Reconciliation, combined_result, reconcile
from core.execution_rules import GUATEMALA
from tools.database import OrderEvent, OrderPlan, TacticalAudit, init_db
from tools.execution_channel import Channel
from tools.execution_store import insert_event, read_accounts

_LINE_KEYS = ("at", "uid", "plan", "half", "kind")


@dataclass
class IngestResult:
    inserted: int = 0
    repeated: int = 0
    pending_lines: int = 0
    problems: List[str] = field(default_factory=list)


def ingest_events(channel: Channel, accounts: Mapping[str, str], *, data_dir: str,
                  sessions: Optional[Dict[str, Session]] = None) -> IngestResult:
    """Lleva los eventos del programa a cada cuenta (clave → archivo de la DB). `sessions`: las que ya estén abiertas
    (la cuenta activa); las demás se abren al primer evento que les toque."""
    read = channel.read_events()
    result = IngestResult(pending_lines=read.pending,
                          problems=[f"{p.source}: {p.reason}: {p.detail}" for p in read.problems])
    rows = read_accounts(accounts, data_dir=data_dir)
    trade_of: Dict[int, str] = {p["plan_number"]: p["trade_id"] for r in rows.values() for p in r.plans}
    sessions = dict(sessions or {})
    for event in read.events:
        if event.plan_number is None:
            result.problems.append(f"{event.uid}: event without plan ({event.kind})")
            continue
        key = account_key_of(event.plan_number)
        trade_id = trade_of.get(event.plan_number)
        if key not in accounts or trade_id is None:
            result.problems.append(f"{event.uid}: plan {event.plan_number} is not in account {key}")
            continue
        if key not in sessions:
            sessions[key] = Session(init_db(f"sqlite:///{os.path.join(data_dir, accounts[key])}"))
        payload = {k: v for k, v in event.fields.items() if k not in _LINE_KEYS}
        if insert_event(sessions[key], event_uid=event.uid, plan_number=event.plan_number, trade_id=trade_id,
                        source="ea", kind=event.kind, at_utc=event.at_utc, half=event.half, payload=payload):
            result.inserted += 1
        else:
            result.repeated += 1
    return result


# --- T49: conciliación y fila demo_auto (RF-44 a RF-46) ---------------------------------------------------------------

ORIGIN_DEMO_AUTO = "demo_auto"
EVENT_RECONCILED = "reconciled"
EVENT_RECONCILE_MISMATCH = "reconcile_mismatch"
_CLOSING = {"first_target", "final_target", "stop", "breakeven_missed", "protection_failed", "stop_out"}
ZERO = Decimal("0")


def _number(payload: Mapping[str, Any], key: str) -> Decimal:
    value = payload.get(key)
    return ZERO if value in (None, "") else Decimal(str(value))


def half_results(events: Sequence[Any]) -> Optional[List[HalfResult]]:
    """Las mitades cerradas de una operación, desde sus eventos; `None` si alguna mitad llenada sigue abierta."""
    fills = {e.half: e for e in events if e.kind == "filled" and e.half in ("A", "B")}
    closes: Dict[str, Any] = {}
    for e in sorted(events, key=lambda e: e.at_utc):
        closing = e.kind in _CLOSING or (e.kind == "manual_intervention" and e.payload.get("action") == "close")
        if not closing:
            continue
        for half in ([e.half] if e.half else sorted(fills)):
            closes.setdefault(half, e)
    if not fills or set(fills) - set(closes):
        return None
    halves = []
    for half, fill in sorted(fills.items()):
        close = closes[half]
        if fill.payload.get("price") in (None, "") or close.payload.get("price") in (None, ""):
            return None
        halves.append(HalfResult(
            half=half, entry=_number(fill.payload, "price"), exit=_number(close.payload, "price"),
            volume=_number(fill.payload, "volume"), profit=_number(close.payload, "profit"),
            commission=_number(fill.payload, "commission") + _number(close.payload, "commission"),
            swap=_number(close.payload, "swap"), closed_at_utc=close.at_utc))
    return halves


def _gt(moment: datetime) -> datetime:
    return moment.astimezone(GUATEMALA).replace(tzinfo=None)


def _plan_value(plan: Any, name: str) -> Any:
    return plan[name] if isinstance(plan, Mapping) else getattr(plan, name)


def demo_auto_row(plan: Any, halves: Sequence[HalfResult], events: Sequence[Any]) -> TacticalAudit:
    """La fila del Tactical Audit de una operación automática (plan §2.2)."""
    side = _plan_value(plan, "direction")
    stop = Decimal(str(_plan_value(plan, "stop")))
    contract = CONTRACT_SPECS.get(_plan_value(plan, "symbol") or "", {}).get("contract_size") or Decimal("1")
    combined = combined_result(halves, side=side, planned_unit=Decimal(str(_plan_value(plan, "unit"))),
                               planned_volume_total=Decimal(str(_plan_value(plan, "volume_total"))),
                               balance_used=Decimal(str(_plan_value(plan, "balance_used"))))
    fills = sorted((e for e in events if e.kind == "filled"), key=lambda e: e.at_utc)
    volume = sum((h.volume for h in halves), ZERO)
    confirmed = next((e.payload for e in events if e.kind == "confirmed"), {})
    return TacticalAudit(
        trade_id=_plan_value(plan, "trade_id"), origin=ORIGIN_DEMO_AUTO,
        order_plan_number=_plan_value(plan, "plan_number"), order_filled=True,
        entry_time=_gt(fills[0].at_utc), entry_price=float(_number(fills[0].payload, "price")), size=float(volume),
        stop_loss=float(stop), take_profit=float(Decimal(str(_plan_value(plan, "tp_b")))),
        exit_time=_gt(max(h.closed_at_utc for h in halves)),
        closing_price=float(sum((h.exit * h.volume for h in halves), ZERO) / volume),
        r_multiple=float(combined.units), pnl_and_cost=float(combined.net_money),
        risk_usd=float(sum((abs(h.entry - stop) * h.volume * contract for h in halves), ZERO)),
        size_source=ORIGIN_DEMO_AUTO, trade_decision="Long" if side == "buy" else "Short",
        anxiety_level=confirmed.get("anxiety_level"), emotional_gate_override_reason=confirmed.get("justification"))


def _record_once(session: Session, plan: Any, kind: str, now_utc: datetime, payload: Mapping[str, Any]) -> None:
    number = _plan_value(plan, "plan_number")
    if session.query(OrderEvent).filter(OrderEvent.plan_number == number, OrderEvent.kind == kind).first() is None:
        insert_event(session, event_uid=f"bm-{uuid.uuid4()}", plan_number=number, trade_id=_plan_value(plan, "trade_id"),
                     source="blast_master", kind=kind, at_utc=now_utc, payload=payload)


def reconcile_operation(session: Session, plan: Any, events: Sequence[Any], deals: Sequence[Any], *,
                        now_utc: datetime, unreconciled_after_h: int) -> Optional[Reconciliation]:
    """Concilia una operación cerrada y, conciliada, crea su fila `demo_auto` (una sola). `None` si sigue abierta."""
    halves = half_results(events)
    if halves is None:
        return None
    number = _plan_value(plan, "plan_number")
    result = reconcile(number, halves, deals, now_utc=now_utc, unreconciled_after_h=unreconciled_after_h)
    if result.status == RECONCILED:
        exists = session.query(TacticalAudit).filter(TacticalAudit.order_plan_number == number,
                                                     TacticalAudit.origin == ORIGIN_DEMO_AUTO).first()
        if exists is None:
            session.add(demo_auto_row(plan, halves, events))
            session.commit()
        _record_once(session, plan, EVENT_RECONCILED, now_utc, {})
    elif result.status == RECONCILE_MISMATCH:
        _record_once(session, plan, EVENT_RECONCILE_MISMATCH, now_utc, {"differences": list(result.differences)})
    return result
