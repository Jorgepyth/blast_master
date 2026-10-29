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

T9: la entrada es el precio de compra en una compra y el de venta en una venta (RF-8). La unidad de riesgo es la
distancia entre la entrada y el stop; la mitad A va a una unidad de ganancia y la B al precio de validación. Si el
primer objetivo llega o pasa el precio de validación, las dos mitades van al precio de validación (RF-9).

T10: el tamaño arriesga `RISK_PCT` del balance contando la comisión de ida y vuelta (RF-10). El riesgo en dólares por
lote sale de `tools.pnl_calculator.leg_usd`, la única copia de esa fórmula en el repo (un módulo sin consola, disco ni
red). El tamaño se redondea **hacia abajo** a un múltiplo de 2 × el paso del broker, para que las dos mitades sean
iguales y válidas, y nunca se sube: si no llega a 2 × el mínimo, el motivo es `lot_below_minimum` (RF-11, D6).

T11: la orden límite en paralelo (RF-50) entra a mitad de camino entre el precio al guardar y la entrada estructural de
`core.math_engine.calculate_structural_entry` (`STRUCTURAL_TARGET_RR`, 2.2), la única copia de esa fórmula. Nunca se
envía: solo se registra en `order_plan.shadow_limit_entry`, redondeada al tick más cercano del activo para que sea un
precio que el broker aceptaría.
"""
from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Optional, Union

from core.math_engine import calculate_structural_entry
from tools.pnl_calculator import leg_usd

Number = Union[Decimal, float, int, str]

BUY = "buy"
SELL = "sell"

REASON_CHOPPY = "choppy"
REASON_NO_LEVELS = "no_levels"
REASON_LEVELS_CONTRADICT = "levels_contradict_direction"
REASON_LOT_BELOW_MINIMUM = "lot_below_minimum"

RISK_PCT_MAX = Decimal("1.0")   # D4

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
    return DirectionCheck(direction, None if _levels_ok(direction, entry, target, stop) else REASON_LEVELS_CONTRADICT)


def _levels_ok(direction: str, entry: Decimal, target: Decimal, stop: Decimal) -> bool:
    return stop < entry < target if direction == BUY else target < entry < stop


# --- T9: entrada, unidad de riesgo y objetivos (RF-8, RF-9) --------------------------------------------------------

def entry_price_for(direction: Optional[str], bid: Number, ask: Number) -> Decimal:
    """La entrada a mercado: el precio de compra (ask) en una compra y el de venta (bid) en una venta (RF-8). Así el
    spread ya queda dentro de la distancia al stop, que en una compra se dispara con el bid."""
    if direction == BUY:
        return to_decimal(ask)
    if direction == SELL:
        return to_decimal(bid)
    raise ValueError(f"direction {direction!r} must be buy or sell")


@dataclass(frozen=True)
class Targets:
    entry: Decimal
    stop: Decimal
    unit: Decimal       # unidad de riesgo: distancia entre la entrada y el stop
    tp_a: Decimal       # objetivo de la mitad A: el primer objetivo, o el precio de validación si no hay parcial
    tp_b: Decimal       # objetivo de la mitad B: siempre el precio de validación
    partial: bool       # False: las dos mitades van al precio de validación (RF-9)


def compute_targets(direction: str, entry: Number, validation_price: Number, invalidation_price: Number) -> Targets:
    """Unidad de riesgo y objetivos de las dos mitades (RF-8, RF-9). Los niveles tienen que haber pasado
    `check_direction_and_levels`; si no, es un error."""
    entry, target, stop = to_decimal(entry), to_decimal(validation_price), to_decimal(invalidation_price)
    if direction not in (BUY, SELL) or not _levels_ok(direction, entry, target, stop):
        raise ValueError(f"levels contradict the direction {direction!r}: check_direction_and_levels first")
    unit = abs(entry - stop)
    first_target = entry + unit if direction == BUY else entry - unit
    partial = first_target < target if direction == BUY else first_target > target
    return Targets(entry=entry, stop=stop, unit=unit, tp_a=first_target if partial else target, tp_b=target,
                   partial=partial)


# --- T10: tamaño (RF-10, RF-11) -----------------------------------------------------------------------------------

def round_down_to_multiple(value: Number, step: Number) -> Decimal:
    """El mayor múltiplo de `step` que no supera `value`, en `Decimal` (0.06 con paso 0.02 queda en 0.06)."""
    value, step = to_decimal(value), to_decimal(step)
    return (value / step).to_integral_value(rounding=ROUND_FLOOR) * step


@dataclass(frozen=True)
class Sizing:
    volume_total: Decimal
    volume_half: Decimal
    risk_per_lot: Decimal     # dólares que pierde un lote en el stop, comisión incluida
    risk_money: Decimal       # RISK_PCT × balance
    reason: Optional[str]     # None, o lot_below_minimum


def compute_size(entry: Number, stop: Number, *, balance: Number, risk_pct: Number, contract_size: Number,
                 commission_per_lot: Optional[Number], min_volume: Number, volume_step: Number) -> Sizing:
    """Lotes para arriesgar `risk_pct` % del balance (RF-10). `commission_per_lot` es la de ida y vuelta, en USD."""
    balance, risk_pct = to_decimal(balance), to_decimal(risk_pct)
    if not 0 < risk_pct <= RISK_PCT_MAX:
        raise ValueError(f"risk {risk_pct}% must be above 0 and at most 1% (D4)")
    if balance <= 0:
        raise ValueError(f"balance {balance} must be greater than 0")
    if commission_per_lot is None or to_decimal(commission_per_lot) < 0:
        raise ValueError("commission per lot must be configured and not negative (COMMISSION_PER_LOT)")

    risk_money = balance * risk_pct / 100
    risk_per_lot = leg_usd(entry, stop, 1, contract_size) + to_decimal(commission_per_lot)
    pair_step = 2 * to_decimal(volume_step)
    volume_total = round_down_to_multiple(risk_money / risk_per_lot, pair_step)
    reason = REASON_LOT_BELOW_MINIMUM if volume_total < 2 * to_decimal(min_volume) else None
    return Sizing(volume_total=volume_total, volume_half=volume_total / 2, risk_per_lot=risk_per_lot,
                  risk_money=risk_money, reason=reason)


# --- T11: orden límite en paralelo (RF-50) ----------------------------------------------------------------------

def round_to_tick(price: Number, tick_size: Number) -> Decimal:
    """El múltiplo de `tick_size` más cercano a `price` (la mitad exacta sube)."""
    price, tick_size = to_decimal(price), to_decimal(tick_size)
    if tick_size <= 0:
        raise ValueError(f"tick size {tick_size} must be greater than 0")
    return (price / tick_size).to_integral_value(rounding=ROUND_HALF_UP) * tick_size


def shadow_limit_entry(price_at_save: Number, validation_price: Number, invalidation_price: Number, *,
                       tick_size: Number) -> Decimal:
    """Entrada de la orden límite que solo se registra: mitad de camino entre el precio al guardar y la entrada
    estructural. La fórmula es simétrica, sirve igual para compra y venta."""
    structural = calculate_structural_entry(to_decimal(validation_price), to_decimal(invalidation_price))
    return round_to_tick((to_decimal(price_at_save) + structural) / 2, tick_size)
