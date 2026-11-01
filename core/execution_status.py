"""
core/execution_status.py — estado de cada plan derivado de sus eventos (spec 003, RF-40 a RF-42, RF-59, RF-60; plan.md
§3.6).

Máquina de estados, alertas de reglas incumplidas y criterios de las etapas. Se completa en T30 a T32. Sin disco ni
consola: recibe los planes y los eventos ya leídos.

T30: el estado de un análisis (la línea de RF-40) se deriva plegando sus planes y sus eventos en orden. Un análisis
puede tener varios planes (al guardar, al confirmar y en cada reintento, plan §2.1):
- si alguno se envió (`sent`) y es el último, manda la operación de ese plan: `order sent` → `order set` → `order
  filled` → `1R reached ...` → `closed: ...`, con `incomplete`, `missing SL/TP`, `manual intervention`, `stop out` y
  `unreconciled` (cerrada, sin conciliar después de `UNRECONCILED_AFTER_H`). Una orden enviada sin respuesta del programa
  después de `INSTRUCTION_MAX_AGE_S` + `ACCOUNT_STATUS_INTERVAL_S`, sin posición ni transacción, es `not sent:
  instruction_expired` (RF-42); un rechazo del programa (`not_placed`) es `not sent: <su motivo>`; el rechazo del broker
  de las dos mitades, `not sent: broker_rejected`;
- si no, manda el último plan: `not sent: <motivo>`, salvo que el motivo se pueda reintentar (`stale_data`,
  `spread_too_wide`, `broker_rejected`, RF-19, RF-21, RF-33) o no haya motivo y quede ventana (`CONFIRM_WINDOW_MIN`
  desde el guardado): entonces `awaiting confirmation (N min left)` en `confirm`, o `awaiting send (N min left)` en
  `auto` (no está en la tabla de RF-40: es lo mismo para el modo que reintenta solo). Pasada la ventana, sin motivo es
  `not sent: confirmation_expired` (RF-42). Un plan cancelado por el apagado de emergencia (evento `kill_switch`, T39)
  es `not sent: kill_switch`.
Cierres que la tabla no nombra: `closed: manual` (cerrada a mano, con el motivo ya dado) y `closed: protection failed`
(RF-29). Los frenos y `program offline` son líneas aparte, no estados de un plan (`brake_lines`, `program_offline`).

T31: alertas de reglas incumplidas (RF-41, RF-30, RF-31), sobre las posiciones abiertas propias que informa el programa
(`position.<n>.*` del estado) y los datos de cada plan. Cada alerta dice qué hizo o va a hacer el programa; con el
programa caído, que la corrección queda pendiente hasta que MetaTrader vuelva:
- `missing_sl_tp`: una posición sin stop u objetivo (el programa la cierra si no queda protegida, RF-29);
- `b_stop_not_at_entry`: la mitad A ya cerró en su primer objetivo y el stop de la B no está en su precio de entrada
  (el programa lo mueve, o cierra la B a mercado si el precio ya pasó la entrada, RF-30);
- `more_than_one_operation`: posiciones abiertas de más de un plan del mismo análisis (RF-27);
- `risk_above_cap`: el riesgo real de las posiciones de un plan (distancia de la entrada real al stop × volumen ×
  contrato + comisión) pasa `RISK_PCT` del balance usado (se mantiene abierta y se registra, RF-31, D21).

T32: etapas (RF-59, RF-60, D32, D34). Función pura sobre los conteos que recibe (los reales de órdenes conciliadas
llegan con T49): Etapa 0 hasta terminar RF-55 a RF-58; Etapa 1 (`suggest`) hasta 10 planes seguidos revisados contra
un cálculo a mano sin diferencias; Etapa 2 (`confirm`) hasta 30 órdenes conciliadas sin diferencias y las 10 pruebas a
propósito de `STAGE2_TESTS` (los nombres que acepta `orders record-test`, T45); después, Etapa 3 (`auto`). `auto` sin
los criterios de la Etapa 2 trabaja como `confirm`, con aviso (RF-60). Es el único bloqueo de modo que pide la spec.
"""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

from config.execution import ExecutionConfig, decode_magic, is_own_magic

# Eventos (order_event.kind; plan §2.1). Los de blast_master y los del programa automático.
SENT = "sent"
PLACED = "placed"
FILLED = "filled"
REJECTED = "rejected"
NOT_PLACED = "not_placed"
FIRST_TARGET = "first_target"
SL_TO_ENTRY = "sl_to_entry"
BREAKEVEN_MISSED = "breakeven_missed"
PROTECTION_FAILED = "protection_failed"
STOP = "stop"
FINAL_TARGET = "final_target"
STOP_OUT = "stop_out"
MANUAL_INTERVENTION = "manual_intervention"
MANUAL_REASON = "manual_reason"
CONFIRMATION_EXPIRED = "confirmation_expired"
DECLINED = "declined_by_operator"
KILL_SWITCH = "kill_switch"          # cancelado por el apagado de emergencia antes de enviarse (RF-53)
SEND_FAILED = "send_failed"          # la orden no quedó escrita en el canal (revisión M1)

REASON_INSTRUCTION_EXPIRED = "instruction_expired"
REASON_BROKER_REJECTED = "broker_rejected"
RETRYABLE_REASONS = frozenset({"stale_data", "spread_too_wide", REASON_BROKER_REJECTED})

LABEL_AWAITING_CONFIRMATION = "awaiting confirmation ({n} min left)"
LABEL_AWAITING_SEND = "awaiting send ({n} min left)"
LABEL_SENT = "order sent"
LABEL_SET = "order set"
LABEL_FILLED = "order filled"
LABEL_1R_SET = "1R reached & new SL set"
LABEL_1R_NOT_MOVED = "1R reached but SL not moved"
LABEL_BREAKEVEN_MISSED = "breakeven missed: half B closed at market"
LABEL_INCOMPLETE = "incomplete: one half only"
LABEL_MISSING_PROTECTION = "missing SL/TP"
LABEL_CLOSED_TARGET = "closed: target"
LABEL_CLOSED_STOP = "closed: stop"
LABEL_CLOSED_BREAKEVEN = "closed: breakeven"
LABEL_CLOSED_MANUAL = "closed: manual"
LABEL_CLOSED_PROTECTION = "closed: protection failed"
LABEL_NOT_SENT = "not sent: {reason}"
LABEL_MANUAL = "manual intervention: reason needed"
LABEL_STOP_OUT = "stop out"
LABEL_UNRECONCILED = "unreconciled"
LABEL_PROGRAM_OFFLINE = "program offline"
LABEL_KILL_SWITCH = "kill switch on"
LABEL_DAILY_CAP = "daily loss cap reached"
LABEL_WEEKLY_CAP = "weekly loss cap: paused"

HALVES = ("A", "B")
_CLOSING = {FIRST_TARGET, FINAL_TARGET, STOP, BREAKEVEN_MISSED, STOP_OUT, PROTECTION_FAILED}
# Los que solo escribe el programa automático: un plan con alguno es una operación aunque le falte `sent` (revisión M1).
PROGRAM_KINDS = frozenset({PLACED, FILLED, REJECTED, NOT_PLACED, SL_TO_ENTRY, MANUAL_INTERVENTION} | _CLOSING)


@dataclass(frozen=True)
class PlanRecord:
    """Lo que la máquina necesita de una fila de `order_plan`."""
    plan_number: int
    trade_id: str
    mode: str                     # suggest, confirm o auto
    reason: Optional[str]         # el motivo sin orden del cálculo, o None
    saved_utc: datetime           # guardado del análisis


class StatusEvent(Protocol):
    plan_number: Optional[int]
    kind: str
    half: Optional[str]
    at_utc: datetime
    payload: Mapping[str, Any]


@dataclass(frozen=True)
class OperationState:
    trade_id: str
    plan_number: Optional[int]    # el plan que manda la línea
    label: str
    exposed: bool                 # cuenta para la exposición (RF-23)
    closed: bool = False
    needs_reason: bool = False    # intervención manual sin motivo (RF-43)
    closed_at_utc: Optional[datetime] = None


def _minutes_left(deadline: datetime, now_utc: datetime) -> int:
    return max(1, math.ceil((deadline - now_utc).total_seconds() / 60))


def _closes(events: Sequence[StatusEvent], filled: set) -> Dict[str, Tuple[str, datetime]]:
    """Cómo y cuándo cerró cada mitad llenada. Cada cierre nombra su mitad (revisión M4; la ingesta rechaza uno sin)."""
    closes: Dict[str, Tuple[str, datetime]] = {}
    for e in events:
        kind = e.kind
        if kind == MANUAL_INTERVENTION and e.payload.get("action") == "close":
            kind = "manual"
        elif kind not in _CLOSING:
            continue
        if e.half in filled and e.half not in closes:
            closes[e.half] = (kind, e.at_utc)
    return closes


def _closed_label(closes: Mapping[str, Tuple[str, datetime]], sl_moved: bool) -> str:
    kinds = {half: kind for half, (kind, _) in closes.items()}
    values = set(kinds.values())
    if STOP_OUT in values:
        return LABEL_STOP_OUT
    if kinds.get("B") == BREAKEVEN_MISSED:
        return LABEL_BREAKEVEN_MISSED
    if "manual" in values:
        return LABEL_CLOSED_MANUAL
    if PROTECTION_FAILED in values:
        return LABEL_CLOSED_PROTECTION
    if kinds.get("B") == STOP and sl_moved:
        return LABEL_CLOSED_BREAKEVEN
    if STOP in values:
        return LABEL_CLOSED_STOP
    return LABEL_CLOSED_TARGET


def _operation(plan: PlanRecord, events: Sequence[StatusEvent], *, now_utc: datetime, cfg: ExecutionConfig,
               has_position_or_deal: bool, missing_protection: bool, reconciled: Optional[bool]) -> OperationState:
    """El estado de un plan enviado."""
    kinds = {e.kind for e in events}
    filled = {e.half for e in events if e.kind == FILLED and e.half in HALVES}
    closes = _closes(events, filled)
    open_halves = filled - set(closes)
    pending_manual = False
    for e in events:
        if e.kind == MANUAL_INTERVENTION:
            pending_manual = True
        elif e.kind == MANUAL_REASON:
            pending_manual = False

    def state(label: str, exposed: bool, **kw: Any) -> OperationState:
        return OperationState(plan.trade_id, plan.plan_number, label, exposed, **kw)

    if pending_manual:
        return state(LABEL_MANUAL, bool(open_halves), needs_reason=True)
    if not filled:
        if NOT_PLACED in kinds:
            reason = next(e.payload.get("reason") for e in events if e.kind == NOT_PLACED)
            return state(LABEL_NOT_SENT.format(reason=reason), False)
        if {e.half for e in events if e.kind == REJECTED} == set(HALVES):
            return state(LABEL_NOT_SENT.format(reason=REASON_BROKER_REJECTED), False)
        if PLACED in kinds:
            return state(LABEL_SET, True)
        if SEND_FAILED in kinds and not kinds & PROGRAM_KINDS:
            return state(LABEL_NOT_SENT.format(reason=SEND_FAILED), False)
        sent_at = min((e.at_utc for e in events if e.kind == SENT), default=None) or min(e.at_utc for e in events)
        late = timedelta(seconds=cfg.instruction_max_age_s + cfg.account_status_interval_s)
        if now_utc - sent_at > late and not has_position_or_deal:
            return state(LABEL_NOT_SENT.format(reason=REASON_INSTRUCTION_EXPIRED), False)
        return state(LABEL_SENT, True)
    if open_halves:
        if missing_protection:
            return state(LABEL_MISSING_PROTECTION, True)
        if len(filled) == 1:
            return state(LABEL_INCOMPLETE, True)
        if closes.get("A", ("",))[0] == FIRST_TARGET:
            return state(LABEL_1R_SET if SL_TO_ENTRY in kinds else LABEL_1R_NOT_MOVED, True)
        return state(LABEL_FILLED, True)
    closed_at = max(at for _, at in closes.values())
    if reconciled is False and now_utc - closed_at > timedelta(hours=cfg.unreconciled_after_h):
        return state(LABEL_UNRECONCILED, False, closed=True, closed_at_utc=closed_at)
    return state(_closed_label(closes, SL_TO_ENTRY in kinds), False, closed=True, closed_at_utc=closed_at)


def analysis_state(plans: Sequence[PlanRecord], events: Iterable[StatusEvent], *, now_utc: datetime,
                   cfg: ExecutionConfig, has_position_or_deal: bool = False, missing_protection: bool = False,
                   reconciled: Optional[bool] = None) -> OperationState:
    """La línea de RF-40 de un análisis. `plans`: todos sus planes; `events`: los de esos planes, en cualquier orden."""
    if not plans:
        raise ValueError("an analysis state needs at least one plan")
    ordered = sorted(plans, key=lambda p: p.plan_number)
    trade_id = ordered[0].trade_id
    by_plan: Dict[int, List[StatusEvent]] = {p.plan_number: [] for p in ordered}
    for e in sorted(events, key=lambda e: e.at_utc):
        if e.plan_number in by_plan:
            by_plan[e.plan_number].append(e)
    latest = ordered[-1]
    sent = [p for p in ordered if any(e.kind == SENT or e.kind in PROGRAM_KINDS for e in by_plan[p.plan_number])]
    if sent and sent[-1] is latest:
        return _operation(latest, by_plan[latest.plan_number], now_utc=now_utc, cfg=cfg,
                          has_position_or_deal=has_position_or_deal, missing_protection=missing_protection,
                          reconciled=reconciled)
    all_events = [e for p in ordered for e in by_plan[p.plan_number]]
    for e in reversed(all_events):
        if e.kind in (CONFIRMATION_EXPIRED, DECLINED, KILL_SWITCH):
            return OperationState(trade_id, e.plan_number, LABEL_NOT_SENT.format(reason=e.kind), False)
    reason = latest.reason
    if sent:                                     # el último enviado terminó sin orden y hay un plan posterior
        reason = reason or REASON_BROKER_REJECTED
    deadline = ordered[0].saved_utc + timedelta(minutes=cfg.confirm_window_min)
    waiting = latest.mode in ("confirm", "auto") and (reason is None or reason in RETRYABLE_REASONS)
    if waiting and now_utc < deadline:
        template = LABEL_AWAITING_CONFIRMATION if latest.mode == "confirm" else LABEL_AWAITING_SEND
        label = template.format(n=_minutes_left(deadline, now_utc)) + (f": last {reason}" if reason else "")
        return OperationState(trade_id, latest.plan_number, label, False)
    return OperationState(trade_id, latest.plan_number, LABEL_NOT_SENT.format(reason=reason or CONFIRMATION_EXPIRED),
                          False)


def program_offline(written_utc: Optional[datetime], now_utc: datetime, cfg: ExecutionConfig) -> bool:
    """Si el programa automático no informa hace más de `DATA_MAX_AGE_S` (RF-40)."""
    return written_utc is None or (now_utc - written_utc).total_seconds() > cfg.data_max_age_s


def brake_lines(*, kill_switch_on: bool, caps_reason: Optional[str]) -> List[str]:
    """Las líneas de los frenos activos (RF-40)."""
    lines = [LABEL_KILL_SWITCH] if kill_switch_on else []
    if caps_reason == "daily_loss_cap":
        lines.append(LABEL_DAILY_CAP)
    elif caps_reason == "weekly_loss_cap":
        lines.append(LABEL_WEEKLY_CAP)
    return lines


# --- T31: alertas de reglas incumplidas (RF-41) -----------------------------------------------------------------------

ALERT_MISSING_SL_TP = "missing_sl_tp"
ALERT_B_STOP_NOT_AT_ENTRY = "b_stop_not_at_entry"
ALERT_MORE_THAN_ONE_OPERATION = "more_than_one_operation"
ALERT_RISK_ABOVE_CAP = "risk_above_cap"

_ACTIONS = {
    ALERT_MISSING_SL_TP: "the program closes the position if it is not protected within PROTECTION_TIMEOUT_S (RF-29)",
    ALERT_B_STOP_NOT_AT_ENTRY: "the program moves the stop of half B to its entry, or closes half B at market if the "
                               "price already crossed it (RF-30)",
    ALERT_MORE_THAN_ONE_OPERATION: "only one operation per analysis is allowed; review the account (RF-27)",
    ALERT_RISK_ABOVE_CAP: "kept open and recorded (RF-31, D21)",
}
OFFLINE_ACTION = "pending until MetaTrader is back: the program is offline"


class OpenPosition(Protocol):
    ticket: int
    magic: int
    volume: Decimal
    price_open: Decimal
    sl: Optional[Decimal]
    tp: Optional[Decimal]


@dataclass(frozen=True)
class PlanFacts:
    """Lo que las alertas necesitan de un plan enviado."""
    plan_number: int
    trade_id: str
    balance_used: Decimal
    risk_pct: Decimal
    contract_size: Decimal
    commission_per_lot: Decimal
    first_target_hit: bool         # la mitad A cerró en su primer objetivo (evento first_target)


@dataclass(frozen=True)
class Alert:
    kind: str
    plan_number: Optional[int]
    trade_id: Optional[str]
    detail: str
    action: str


def rule_alerts(positions: Sequence[OpenPosition], plans: Mapping[int, PlanFacts], *, offline: bool) -> List[Alert]:
    """Las alertas de RF-41 para las posiciones abiertas propias."""
    alerts: List[Alert] = []
    by_plan: Dict[int, List[Tuple[str, OpenPosition]]] = {}
    for position in positions:
        if not is_own_magic(position.magic):
            continue
        try:
            plan_number, half = decode_magic(position.magic)
        except ValueError:
            continue
        by_plan.setdefault(plan_number, []).append((half, position))

    def add(kind: str, plan: Optional[PlanFacts], plan_number: Optional[int], detail: str) -> None:
        alerts.append(Alert(kind, plan_number, plan.trade_id if plan else None, detail,
                            OFFLINE_ACTION if offline else _ACTIONS[kind]))

    by_trade: Dict[str, List[int]] = {}
    for plan_number, halves in sorted(by_plan.items()):
        plan = plans.get(plan_number)
        for half, position in halves:
            if position.sl is None or position.tp is None:
                missing = " and ".join(name for name, value in (("stop", position.sl), ("target", position.tp))
                                       if value is None)
                add(ALERT_MISSING_SL_TP, plan, plan_number, f"half {half} (ticket {position.ticket}) has no {missing}")
            if half == "B" and plan is not None and plan.first_target_hit and position.sl != position.price_open:
                add(ALERT_B_STOP_NOT_AT_ENTRY, plan, plan_number,
                    f"half B stop {position.sl}, entry {position.price_open}")
        if plan is None:
            continue
        by_trade.setdefault(plan.trade_id, []).append(plan_number)
        risk = sum((abs(p.price_open - p.sl) * p.volume * plan.contract_size + plan.commission_per_lot * p.volume
                    for _, p in halves if p.sl is not None), Decimal("0"))
        cap = plan.balance_used * plan.risk_pct / 100
        if risk > cap:
            add(ALERT_RISK_ABOVE_CAP, plan, plan_number, f"risk {risk} above {cap}")
    for trade_id, plan_numbers in sorted(by_trade.items()):
        if len(plan_numbers) > 1:
            plan = plans[plan_numbers[0]]
            add(ALERT_MORE_THAN_ONE_OPERATION, plan, None,
                f"analysis {trade_id[:8]} has open positions of plans {', '.join(map(str, plan_numbers))}")
    return alerts


# --- T32: etapas y bloqueo del modo auto (RF-59, RF-60) ---------------------------------------------------------------

STAGE1_REVIEWED_PLANS = 10
STAGE2_RECONCILED_ORDERS = 30
STAGE2_TESTS = (
    "kill_switch",                      # apagado de emergencia
    "mt5_restart_with_open_trade",      # reinicio de MetaTrader con una operación abierta
    "duplicate_order",                  # orden duplicada
    "broker_rejection",                 # rechazo del broker
    "single_half",                      # mitad sola
    "breakeven_missed",
    "foreign_position",                 # posición ajena en la cuenta
    "account_change",                   # cambio de cuenta en MetaTrader
    "second_program_copy",              # una segunda copia del programa
    "manual_intervention",              # intervención manual sobre una posición del programa
)


@dataclass(frozen=True)
class Criterion:
    name: str
    done: bool
    detail: str


@dataclass(frozen=True)
class StageStatus:
    stage: int                          # la etapa en curso, 0 a 3
    criteria: Tuple[Criterion, ...]     # los de la etapa en curso (vacío en la 3)
    auto_allowed: bool


def stage_status(*, stage0_done: bool, reviewed_plans_in_a_row: int, reconciled_orders_without_diff: int,
                 tests_done: Iterable[str], stage0_detail: Optional[str] = None) -> StageStatus:
    done_tests = set(tests_done)
    stage0 = (Criterion("stage 0 prerequisites (RF-55 to RF-58)", stage0_done,
                        stage0_detail or ("done" if stage0_done else "pending")),)
    stage1 = (Criterion("plans reviewed in a row without differences", reviewed_plans_in_a_row >= STAGE1_REVIEWED_PLANS,
                        f"{reviewed_plans_in_a_row}/{STAGE1_REVIEWED_PLANS}"),)
    stage2 = (Criterion("orders reconciled without differences",
                        reconciled_orders_without_diff >= STAGE2_RECONCILED_ORDERS,
                        f"{reconciled_orders_without_diff}/{STAGE2_RECONCILED_ORDERS}"),) + tuple(
        Criterion(f"test: {name}", name in done_tests, "done" if name in done_tests else "pending")
        for name in STAGE2_TESTS)
    for stage, criteria in ((0, stage0), (1, stage1), (2, stage2)):
        if not all(c.done for c in criteria):
            return StageStatus(stage, criteria, auto_allowed=False)
    return StageStatus(3, (), auto_allowed=True)


def effective_mode(configured_mode: str, stage: StageStatus) -> Tuple[str, Optional[str]]:
    """El modo con el que se trabaja y el aviso, si cambió (RF-60)."""
    if configured_mode == "auto" and not stage.auto_allowed:
        return "confirm", (f"EXECUTION_MODE=auto but stage 2 criteria are not met (stage {stage.stage}): working as "
                           f"confirm")
    return configured_mode, None
