"""
core/execution_results.py — resultado combinado y conciliación (spec 003, RF-44, RF-45, RF-52; plan.md §3.8).

Resultado de una operación en unidades de riesgo y en % del balance, y comparación con las transacciones de la cuenta.
Se completa en T33. Sin disco ni consola.

T33:
- Resultado en unidades = Σ por mitad de (salida − entrada) × signo × volumen, sobre (unidad planeada × volumen total
  planeado). Con los precios reales de cada mitad: el deslizamiento entra solo. Una mitad sola que cierra en su primer
  objetivo da +0.5.
- Resultado en % del balance = (Σ resultado + comisión + swap) / balance usado × 100.
- Conciliación (RF-44): por cada mitad, sus transacciones en el historial de la cuenta con su número mágico; la de
  entrada (`in`) da el precio y el volumen, las de salida (`out`) el precio (promedio por volumen si cerró en partes),
  el resultado y el swap, y la comisión es la suma de todas. Se comparan contra lo que dicen los eventos: cualquier
  diferencia es `reconcile_mismatch`, con su detalle. Sin transacciones de cierre, `pending` hasta `UNRECONCILED_AFTER_H`
  después del cierre y `unreconciled` desde ahí.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Protocol, Sequence, Tuple

from config.execution import magic_for

SIDE_SIGN = {"buy": 1, "sell": -1}
RECONCILED = "reconciled"
RECONCILE_MISMATCH = "reconcile_mismatch"
UNRECONCILED = "unreconciled"
PENDING = "pending"
ZERO = Decimal("0")


@dataclass(frozen=True)
class HalfResult:
    """Una mitad cerrada según los eventos del programa."""
    half: str
    entry: Decimal
    exit: Decimal
    volume: Decimal
    profit: Decimal
    commission: Decimal
    swap: Decimal
    closed_at_utc: datetime


@dataclass(frozen=True)
class CombinedResult:
    units: Decimal               # en unidades de riesgo
    pct_balance: Decimal         # en % del balance usado
    net_money: Decimal           # resultado + comisión + swap


def combined_result(halves: Sequence[HalfResult], *, side: str, planned_unit: Decimal, planned_volume_total: Decimal,
                    balance_used: Decimal) -> CombinedResult:
    """El resultado de la operación (RF-45, plan §3.8)."""
    if side not in SIDE_SIGN:
        raise ValueError(f"side {side!r} must be buy or sell")
    if planned_unit <= 0 or planned_volume_total <= 0 or balance_used <= 0:
        raise ValueError("planned unit, planned volume and balance must be greater than 0")
    sign = SIDE_SIGN[side]
    moved = sum(((h.exit - h.entry) * sign * h.volume for h in halves), ZERO)
    net = sum((h.profit + h.commission + h.swap for h in halves), ZERO)
    return CombinedResult(units=moved / (planned_unit * planned_volume_total), pct_balance=net / balance_used * 100,
                          net_money=net)


class AccountDeal(Protocol):
    ticket: int
    entry: Optional[str]        # in, out, inout, out_by
    magic: Optional[int]
    volume: Optional[Decimal]
    price: Optional[Decimal]
    profit: Optional[Decimal]
    commission: Optional[Decimal]
    swap: Optional[Decimal]
    position_id: Optional[int]  # 2026-12-04: un cierre hecho a mano en la terminal deja magic=0 en su transacción de
                                # salida (mismo hallazgo que BmReportCloses en Trade.mqh, T76, 2026-11-30); la salida
                                # se reconoce por compartir la posición con la entrada, no por su propio magic.


@dataclass(frozen=True)
class Reconciliation:
    status: str                              # reconciled, reconcile_mismatch, pending o unreconciled
    differences: Tuple[str, ...] = ()


def _sum(values: Iterable[Optional[Decimal]]) -> Decimal:
    return sum((v for v in values if v is not None), ZERO)


def _from_deals(deals: Sequence[AccountDeal]) -> Optional[Dict[str, Decimal]]:
    """Entrada, salida, volumen, resultado, comisión y swap de una mitad, desde sus transacciones."""
    ins = [d for d in deals if d.entry == "in"]
    outs = [d for d in deals if d.entry in ("out", "out_by")]
    if not ins or not outs:
        return None
    out_volume = _sum(d.volume for d in outs)
    exit_price = _sum(d.price * d.volume for d in outs if d.price is not None and d.volume is not None) / out_volume
    in_volume = _sum(d.volume for d in ins)
    entry_price = _sum(d.price * d.volume for d in ins if d.price is not None and d.volume is not None) / in_volume
    return {"entry": entry_price, "exit": exit_price, "volume": in_volume, "profit": _sum(d.profit for d in outs),
            "commission": _sum(d.commission for d in deals), "swap": _sum(d.swap for d in deals)}


def reconcile(plan_number: int, halves: Sequence[HalfResult], deals: Sequence[AccountDeal], *, now_utc: datetime,
              unreconciled_after_h: int) -> Reconciliation:
    """La operación contra el historial de la cuenta (RF-44)."""
    differences: List[str] = []
    missing = False
    for half in halves:
        magic = magic_for(plan_number, half.half)
        # Las transacciones propias de esta mitad: por su número mágico, más las que comparten la posición de una
        # transacción de entrada con ese mágico aunque su propio magic sea otro (0 en un cierre hecho a mano en la
        # terminal — 2026-12-04, visto en una operación real de BTCUSD sin reconciliar).
        own_positions = {d.position_id for d in deals
                        if d.magic == magic and d.entry == "in" and d.position_id is not None}
        matched = [d for d in deals if d.magic == magic or
                  (d.position_id is not None and d.position_id in own_positions)]
        found = _from_deals(matched)
        if found is None:
            missing = True
            continue
        for name in ("entry", "exit", "volume", "profit", "commission", "swap"):
            expected = getattr(half, name)
            if found[name] != expected:
                differences.append(f"half {half.half} {name}: events {expected}, account {found[name]}")
    if differences:
        return Reconciliation(RECONCILE_MISMATCH, tuple(differences))
    if missing or not halves:
        closed_at = max((h.closed_at_utc for h in halves), default=now_utc)
        late = now_utc - closed_at > timedelta(hours=unreconciled_after_h)
        return Reconciliation(UNRECONCILED if late else PENDING)
    return Reconciliation(RECONCILED)
