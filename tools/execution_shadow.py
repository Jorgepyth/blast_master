"""
tools/execution_shadow.py — registros en paralelo y resultado medido de cada plan (spec 003, RF-50 a RF-52; plan.md
§3.9).

Nada de esto se opera ni se muestra en el wizard: se calcula con las velas del banco cuando el banco cubre el horizonte
del análisis, en el catch-up después de cada export (T55).

T53: la orden límite en paralelo (RF-50, D8). Entrada a mitad de camino (T11); se llena si el precio llega a esa
entrada; se cancela si antes toca el precio de validación (si las dos cosas pasan en la misma vela cuenta como
cancelada, como en la referencia); con vencimiento de `SHADOW_LIMIT_EXPIRY_H` horas o sin vencimiento. Llenada, la
gestión es la Regla 2 de la simulación de referencia (`specs/003-ordenes-mt5/simulacion/v2_2026-10-16/sim_lib.py:31-59`
y `exploracion/opcion_b.py:manage`): la mitad A sale a +1 unidad y la B va al precio de validación o vuelve a la
entrada; si el objetivo llega antes que la unidad, sale todo ahí. Una venta se calcula espejando precios y velas, como
`sim_lib.normalized`. El camino es una secuencia de velas con `time`, `high` y `low` (el `forward_path` del banco),
desde el momento del guardado.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional, Protocol, Sequence, Tuple

BUY = "buy"
SELL = "sell"

FILLED = "filled"                    # llenada y resuelta (R)
OPEN = "open"                        # llenada y sin resolver al final del camino
CANCELLED_TARGET = "cancelled_target"
EXPIRED = "expired"
PENDING = "pending"                  # el camino termina antes de llenarse o de vencer


class Bar(Protocol):
    time: datetime
    high: float
    low: float


def _normalized(direction: str, prices: Sequence[float], bars: Sequence[Bar]) -> Tuple[List[float], List[Tuple[float, float]]]:
    """Precios y velas (máximo, mínimo) como si fuera una compra."""
    if direction == BUY:
        return list(prices), [(b.high, b.low) for b in bars]
    if direction == SELL:
        return [-p for p in prices], [(-b.low, -b.high) for b in bars]
    raise ValueError(f"direction {direction!r} must be buy or sell")


def _first(flags) -> Optional[int]:
    return next((i for i, flag in enumerate(flags) if flag), None)


def manage(entry: float, stop: float, target: float, bars: Sequence[Tuple[float, float]]) -> Tuple[Optional[float], Optional[int]]:
    """La Regla 2 desde el llenado, en precios normalizados: (R o None si sigue abierta, índice de la vela de salida)."""
    risk = entry - stop
    first_target = entry + risk
    a = _first(l <= stop for h, l in bars)
    b = _first(h >= target for h, l in bars)
    t = _first(h >= first_target for h, l in bars)
    found = [x for x in (a, b, t) if x is not None]
    if not found:
        return None, None
    big = len(bars) + 1
    a, b, t = (big if x is None else x for x in (a, b, t))
    if a <= t and a <= b:
        return -1.0, a
    if b <= t:
        return (target - entry) / risk, b
    rest = bars[t + 1:]
    a2 = _first(l <= entry for h, l in rest)
    b2 = _first(h >= target for h, l in rest)
    if a2 is None and b2 is None:
        return None, None
    a2, b2 = (big if x is None else x for x in (a2, b2))
    return 0.5 + (0.5 * (target - entry) / risk if b2 < a2 else 0.0), t + 1 + min(a2, b2)


@dataclass(frozen=True)
class ShadowLimitResult:
    status: str
    R: Optional[float] = None
    fill_time: Optional[datetime] = None
    exit_time: Optional[datetime] = None


def simulate_limit(direction: str, limit_entry: float, stop: float, target: float, path: Sequence[Bar], *,
                   start: datetime, expiry_h: Optional[float]) -> ShadowLimitResult:
    """La orden límite en paralelo desde `start` (el guardado), con o sin vencimiento (RF-50)."""
    (entry, sl, tp), _ = _normalized(direction, (limit_entry, stop, target), [])
    bars = [b for b in path if b.time >= start]
    _, hl = _normalized(direction, (), bars)
    end = None if expiry_h is None else start + timedelta(hours=expiry_h)
    window = [i for i, b in enumerate(bars) if end is None or b.time < end]
    for i in window:
        h, l = hl[i]
        if h >= tp:
            return ShadowLimitResult(CANCELLED_TARGET)
        if l <= entry:
            if l <= sl:
                return ShadowLimitResult(FILLED, -1.0, bars[i].time, bars[i].time)
            R, k = manage(entry, sl, tp, hl[i + 1:])
            if R is None:
                return ShadowLimitResult(OPEN, None, bars[i].time)
            return ShadowLimitResult(FILLED, R, bars[i].time, bars[i + 1 + k].time)
    last_close = getattr(bars[-1], "end", bars[-1].time) if bars else None   # la referencia mira el cierre (Tend)
    covered = end is not None and last_close is not None and last_close >= end
    return ShadowLimitResult(EXPIRED if covered else PENDING)
