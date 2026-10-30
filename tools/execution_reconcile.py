"""
tools/execution_reconcile.py — eventos del programa automático, conciliación y Tactical Audit (spec 003, RF-37,
RF-43 a RF-46; plan.md §1, §3.8).

T40: `ingest_events` lleva los eventos completos del programa (`Channel.read_events`, T16) a `order_event` de la cuenta
del diario que corresponde: la cuenta sale del número de plan (`config.execution.account_key_of`) y el análisis, del
plan guardado en esa cuenta. El resto de las claves de la línea queda en el `payload`. Un `event_uid` ya ingerido no se
repite (la tabla lo tiene único). Un evento sin plan, o de un plan que no está en su cuenta, no se descarta en silencio:
va a `problems`, junto con las líneas ilegibles que informa el canal. Se completa en T49 (conciliación y fila
`demo_auto`).
"""
import os
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional

from sqlalchemy.orm import Session

from config.execution import account_key_of
from tools.database import init_db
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
