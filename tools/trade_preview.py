"""
tools/trade_preview.py — El trade hipotético de un análisis, para la vista P2 (Ctrl+J). Funciones puras, sin leer nada.

Simula, con velas, las dos formas de entrar de la spec 003 (`docs/prompts/2026-10-22-spec-003-ordenes-mt5.md` §4):
- **Reglas 1+2** (`MODE_RULES_12`): entrada `(S + E) / 2` con `E = (EVP + RR·SI) / (1 + RR)`. Si el precio de salida `S` está
  del lado mejor que la entrada, la orden es límite en la entrada; si `S <= E`, entra a mercado en `S`. La orden límite se
  cancela si el precio toca la EVP antes de llenarse y vence a las 4 h (D8).
- **Mercado + Regla 2** (`MODE_MARKET`): entra a mercado en `S`, con la misma gestión.
- **Regla 2 (gestión):** stop en la invalidación; la mitad A cierra en `entrada ± 1R` y, desde la vela siguiente, el stop de
  la mitad B pasa a la entrada; la mitad B va a la EVP. Si `entrada ± 1R` queda más allá de la EVP, las dos mitades van a la EVP.

Es la misma lógica de la simulación de referencia de la spec 003 (`specs/003-ordenes-mt5/simulacion/`), con tres diferencias:
devuelve también las horas de cada hito (para dibujarlos), aplica el vencimiento de 4 h, y no descuenta costos.
**No es la calculadora de órdenes de la spec 003**: no calcula lotes ni riesgo, y nada la importa fuera de la vista.

Convención de las velas: cada vela trae `time` (apertura), `high` y `low`. Dentro de una misma vela no se sabe el orden de
los toques, así que se usa el supuesto conservador de la referencia: si una vela toca el stop y el objetivo, gana el stop.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

RR = 2.2                        # `STRUCTURAL_TARGET_RR` de la spec 003
EXPIRY_HOURS = 4.0              # D8: la orden límite vence 4 h después de colocarse
MODE_RULES_12 = "rules_1_2"
MODE_MARKET = "market"

STATUS_CLOSED = "closed"                  # llenó y cerró las dos mitades
STATUS_OPEN = "open"                      # llenó y todavía no cierra (el banco no llega)
STATUS_PENDING = "pending"                # límite sin llenar todavía (el banco no llega a las 4 h)
STATUS_CANCELLED = "cancelled"            # tocó la EVP antes de llenarse
STATUS_EXPIRED = "expired"                # pasaron 4 h sin llenarse
STATUS_NOT_SENT = "not_sent"              # al enviar, el precio ya había tocado un nivel
STATUS_NO_DATA = "no_data"                # sin precio o sin velas en el instante de colocar

EXIT_STOP = "stop"
EXIT_TARGET = "target"                    # las dos mitades en la EVP
EXIT_TP1_TARGET = "tp1_target"            # mitad A en +1R, mitad B en la EVP
EXIT_TP1_BREAKEVEN = "tp1_breakeven"      # mitad A en +1R, mitad B de vuelta a la entrada

STATUS_TEXT = {
    STATUS_CLOSED: "Cerrado",
    STATUS_OPEN: "Abierto",
    STATUS_PENDING: "Orden pendiente",
    STATUS_CANCELLED: "Cancelada: el precio tocó la validación antes de llenarse",
    STATUS_EXPIRED: "Vencida: pasaron 4 h sin llenarse",
    STATUS_NOT_SENT: "No se envía: el precio ya había tocado un nivel",
    STATUS_NO_DATA: "Sin datos de velas para simularlo",
}


@dataclass(frozen=True)
class Bar:
    time: datetime      # apertura
    high: float
    low: float


def _first(flags: Sequence[bool], start: int = 0) -> Optional[int]:
    for i in range(start, len(flags)):
        if flags[i]:
            return i
    return None


def structural_entry(evp: float, si: float, rr: float = RR) -> float:
    """`E = (EVP + RR·SI) / (1 + RR)`, la misma fórmula de `core/math_engine.calculate_structural_entry`."""
    return (evp + rr * si) / (1 + rr)


def simulate(direction: int, start_price: float, target: float, stop: float, bars: Sequence[Bar], placed_at: datetime,
             mode: str, expiry_hours: Optional[float] = EXPIRY_HOURS) -> dict:
    """
    El trade hipotético de un análisis. `direction` +1 (long) o −1 (short); `start_price` el cierre de la última vela
    cerrada al colocar la orden; `target` el nivel al que apunta (la validación) y `stop` el de la invalidación;
    `bars` las velas desde ahí (en orden), de la escalera de temporalidades del banco.

    Devuelve un dict en precios reales (no normalizados) con `status`, `order_type`, los precios del plan (`entry`,
    `stop`, `tp1`, `tp2`), las horas de los hitos (`fill_time`, `tp1_time`, `exit_time`), `exit_kind` y `r` (en R, sin
    costos; `None` si el trade no se llenó o sigue abierto sin hito).
    """
    out: dict = {"mode": mode, "direction": direction, "placed_at": placed_at, "start_price": start_price,
                 "target": target, "stop": stop, "status": STATUS_NO_DATA, "order_type": None, "entry": None, "tp1": None,
                 "tp2": target, "risk": None, "fill_time": None, "tp1_time": None, "exit_time": None,
                 "exit_kind": None, "r": None, "r_realized": None, "split": True}
    if direction not in (1, -1) or start_price is None or target is None or stop is None:
        return out
    s, tp, sl = direction * start_price, direction * target, direction * stop
    if tp <= sl:
        out["status"] = STATUS_NO_DATA
        out["note"] = "la validación no está del lado de la orden"
        return out
    if s >= tp or s <= sl:
        out["status"] = STATUS_NOT_SENT
        return out
    highs = [direction * b.high if direction > 0 else -b.low for b in bars]
    lows = [direction * b.low if direction > 0 else -b.high for b in bars]
    times = [b.time for b in bars]
    if not bars:
        return out
    if mode == MODE_RULES_12:
        e = min(s - 0.5 * (s - structural_entry(tp, sl)), s)
    else:
        e = s
    market = e >= s
    out["order_type"] = "market" if market else "limit"
    out["entry"] = direction * e
    risk = e - sl
    out["risk"] = risk
    trigger = e + risk
    out["split"] = trigger < tp
    out["tp1"] = direction * trigger if out["split"] else None

    i0 = 0
    if market:
        out["fill_time"] = placed_at
    else:
        window = len(bars)
        if expiry_hours is not None:
            limit_time = placed_at + timedelta(hours=expiry_hours)
            window = next((k for k, t in enumerate(times) if t >= limit_time), len(bars))
        fill = _first([lows[k] <= e or highs[k] >= tp for k in range(window)])
        if fill is None:
            covers_expiry = expiry_hours is not None and window < len(bars)
            out["status"] = STATUS_EXPIRED if covers_expiry else STATUS_PENDING
            return out
        if highs[fill] >= tp:
            out["status"] = STATUS_CANCELLED
            out["exit_time"] = times[fill]
            return out
        out["fill_time"] = times[fill]
        if lows[fill] <= sl:
            out.update(status=STATUS_CLOSED, exit_time=times[fill], exit_kind=EXIT_STOP, r=-1.0, r_realized=-1.0)
            return out
        i0 = fill + 1
    h, lo, t = highs[i0:], lows[i0:], times[i0:]
    a, b, k = _first([v <= sl for v in lo]), _first([v >= tp for v in h]), _first([v >= trigger for v in h])
    big = len(bars) + 1
    a_, b_, k_ = (big if v is None else v for v in (a, b, k))
    out["status"] = STATUS_OPEN
    if min(a_, b_, k_) == big:
        return out
    if a_ <= k_ and a_ <= b_:
        out.update(status=STATUS_CLOSED, exit_time=t[a_], exit_kind=EXIT_STOP, r=-1.0, r_realized=-1.0)
        return out
    if b_ <= k_:
        r = (tp - e) / risk
        out.update(status=STATUS_CLOSED, exit_time=t[b_], exit_kind=EXIT_TARGET, r=r, r_realized=r)
        return out
    out["tp1_time"] = t[k_]
    out["r_realized"] = 0.5
    h2, l2, t2 = h[k_ + 1:], lo[k_ + 1:], t[k_ + 1:]
    a2, b2 = _first([v <= e for v in l2]), _first([v >= tp for v in h2])
    if a2 is None and b2 is None:
        return out
    a2_, b2_ = (big if v is None else v for v in (a2, b2))
    if b2_ < a2_:
        r = 0.5 + 0.5 * (tp - e) / risk
        out.update(status=STATUS_CLOSED, exit_time=t2[b2_], exit_kind=EXIT_TP1_TARGET, r=r, r_realized=r)
    else:
        out.update(status=STATUS_CLOSED, exit_time=t2[a2_], exit_kind=EXIT_TP1_BREAKEVEN, r=0.5, r_realized=0.5)
    return out


def describe(trade: dict) -> str:
    """Una frase con lo que pasó, para la vista."""
    status = trade["status"]
    if status != STATUS_CLOSED and status != STATUS_OPEN:
        return STATUS_TEXT.get(status, status)
    kind = trade.get("exit_kind")
    if status == STATUS_OPEN:
        return "Abierto, con la mitad A cerrada en +1R y la B en breakeven" if trade.get("tp1_time") else "Abierto, sin cerrar"
    return {
        EXIT_STOP: "Cerró en el stop: −1R",
        EXIT_TARGET: "Las dos mitades cerraron en la validación",
        EXIT_TP1_TARGET: "Mitad A en +1R y mitad B en la validación",
        EXIT_TP1_BREAKEVEN: "Mitad A en +1R y mitad B de vuelta a la entrada",
    }.get(kind, "Cerrado")


def serialize(trade: dict, to_ms) -> dict:
    """El trade como JSON para la vista: las horas pasan a milisegundos con `to_ms`."""
    out: Dict[str, object] = {}
    for key, value in trade.items():
        out[key] = to_ms(value) if isinstance(value, datetime) else value
    out["text"] = describe(trade)
    return out
