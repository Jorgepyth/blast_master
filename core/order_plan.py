"""
core/order_plan.py — cálculo puro del plan de orden (spec 003, RF-4, RF-5, RF-8 a RF-11, RF-13, RF-50; plan.md §3.1).

Dirección, niveles, entrada al precio de compra o venta, unidad de riesgo, objetivos, tamaño y motivos sin orden. Sin
consola, sin disco, sin MetaTrader. Los precios se manejan con `Decimal`; cualquier número que llegue (float de la DB,
texto del canal) se convierte con `Decimal(str(x))` para no arrastrar errores de coma flotante.

T8: la dirección sale del edge manual (RF-4, D12): Bullish es compra, Bearish es venta y Choppy no tiene orden (D13).
Los niveles se juzgan respecto de la entrada (RF-5): en una compra el precio de validación va arriba y el de
invalidación abajo, en una venta al revés, siempre estrictamente; una entrada igual al stop (unidad de riesgo 0)
también es `levels_contradict_direction`. Choppy y "faltan niveles" no necesitan precio, así quedan con su motivo
aunque el precio no esté disponible. El toque de un nivel desde el ancla (RF-6) lo decide `core/execution_rules.py`,
antes que estos chequeos.
"""
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Union

Number = Union[Decimal, float, int, str]

BUY = "buy"
SELL = "sell"

REASON_CHOPPY = "choppy"
REASON_NO_LEVELS = "no_levels"
REASON_LEVELS_CONTRADICT = "levels_contradict_direction"

_DIRECTION_BY_BIAS = {"Bullish": BUY, "Bearish": SELL, "Choppy / Neutral": None}


def to_decimal(value: Number) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def direction_for(market_bias: Optional[str]) -> Optional[str]:
    """`buy`, `sell` o `None` (Choppy). Un valor fuera de los tres de `determine_market_bias` es un error: no se toma
    como Choppy en silencio."""
    if market_bias not in _DIRECTION_BY_BIAS:
        raise ValueError(f"unknown market bias {market_bias!r}; expected one of {tuple(_DIRECTION_BY_BIAS)}")
    return _DIRECTION_BY_BIAS[market_bias]


@dataclass(frozen=True)
class DirectionCheck:
    direction: Optional[str]
    reason: Optional[str]   # None: se puede seguir con el plan


def check_direction_and_levels(market_bias: Optional[str], validation_price: Optional[Number],
                               invalidation_price: Optional[Number],
                               entry_price: Optional[Number]) -> DirectionCheck:
    """Dirección y niveles de un análisis respecto de la entrada (RF-4, RF-5)."""
    direction = direction_for(market_bias)
    if direction is None:
        return DirectionCheck(None, REASON_CHOPPY)
    if validation_price is None or invalidation_price is None:
        return DirectionCheck(direction, REASON_NO_LEVELS)
    if entry_price is None:
        raise ValueError("entry price is required to check the levels")

    target, stop, entry = (to_decimal(validation_price), to_decimal(invalidation_price), to_decimal(entry_price))
    ok = stop < entry < target if direction == BUY else target < entry < stop
    return DirectionCheck(direction, None if ok else REASON_LEVELS_CONTRADICT)
