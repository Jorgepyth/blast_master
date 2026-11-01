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

T54: el edge mixto y O2-v1.0 (RF-51, D12, INV-4). O2 es la dirección del P0 sistemático de su registro
(`p0_model_log.jsonl`, línea válida con la huella congelada); el edge mixto es el edge del operador con el P0 de O2 y
el P2 de D600 (`p2_model_log.jsonl`; sin línea de D600 vale 0), con P1, P3 y P4 manuales. Es la receta H3b de la
medición prospectiva (`tools/p0_prospectivo.h3_directions`), que se reusa tal cual, sin copiarla ni tocarla: quedó
fijada antes de tener datos. Se importa dentro de la función porque trae `cli.main` (`determine_market_bias` y los pesos
viven ahí). Solo hay señales para los análisis con una línea válida de O2: los registros solo tienen análisis
posteriores a la fecha de alta de cada modelo. Se guardan en `shadow_signal` (`row_type=signal`), una vez por análisis
y tipo, y nunca se muestran: ningún módulo de `cli/` los lee.

T55: `catch_up(symbol, ...)` corre después de cada export fusionado de `symbol` (`tools/candle_sync.py`, junto al del
P0 y el P2) sobre las cuentas de `REAL_ACCOUNTS`. Por cada análisis con un plan de ese símbolo, desde el guardado y con
las velas del banco (`forward_path`, hasta `horizon_end` del análisis), registra con `row_type=result`:
- `plan_outcome` (RF-52): "siempre a mercado al guardar" con la Regla 2, se haya enviado o no; entrada = la del plan
  (precio de compra o venta al guardar) o, si el plan no la tiene, el cierre del banco al guardar;
- `limit_midpoint_4h` y `limit_midpoint_noexp` (RF-50): la orden límite en paralelo;
- `o2` y `mixed_edge` (RF-51): las señales (T54) y lo que habrían hecho con las mismas reglas, entrando al cierre del
  banco al guardar, con los niveles del análisis orientados a esa dirección (como `sim_lib.normalized`).
Solo registra lo resuelto, o lo que el banco ya cubre hasta el fin del horizonte; lo demás espera otro catch-up. Cada
registro queda una vez por análisis y tipo. Los retroactivos y los planes sin dirección no tienen resultado.
"""
import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple

BUY = "buy"
SELL = "sell"

FILLED = "filled"                    # llenada y resuelta (R)
OPEN = "open"                        # llenada y sin resolver al final del camino
CANCELLED_TARGET = "cancelled_target"
EXPIRED = "expired"
PENDING = "pending"                  # el camino termina antes de llenarse o de vencer
NO_ORDER = "no_order"                # a mercado: al guardar el precio ya había pasado un nivel (sin orden)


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


# --- T54: edge mixto y O2, ocultos (RF-51) ----------------------------------------------------------------------------

KIND_O2 = "o2"
KIND_MIXED_EDGE = "mixed_edge"
ROW_SIGNAL = "signal"


@dataclass(frozen=True)
class Signal:
    kind: str                      # o2 o mixed_edge
    direction: int                 # +1 compra, −1 venta, 0 sin opinión
    detail: Dict[str, Any] = field(default_factory=dict)


def shadow_signals(layers: Mapping[str, Tuple[Optional[str], Optional[str]]], *, p0_line: Optional[Mapping[str, Any]],
                   d600: Optional[float]) -> List[Signal]:
    """Lo que habrían dicho O2-v1.0 y el edge mixto. `layers`: las capas del operador ({"P1": (dirección, fuerza)});
    `p0_line`: la línea válida de O2 del registro, o None (entonces no hay señales)."""
    if p0_line is None:
        return []
    from tools import p0_prospectivo as frozen      # la receta H3b congelada; importa cli.main
    o2_dir, strength = int(p0_line["direction"]), p0_line.get("strength")
    case = SimpleNamespace(layers=dict(layers), o2_dir=o2_dir, o2_strength=strength, d600=d600)
    mixed = frozen.h3_directions(case)["h3b"]
    model = {"model": frozen.MODEL, "model_hash": frozen.MODEL_HASH}
    return [Signal(KIND_O2, o2_dir, dict(model, strength=strength)),
            Signal(KIND_MIXED_EDGE, mixed, dict(model, p2_model=frozen.P2_MODEL, d600=d600))]


def signals_for_analysis(trade_id: str, layers: Mapping[str, Tuple[Optional[str], Optional[str]]],
                         latest_p0: Mapping[Tuple[str, str], Any], latest_p2: Mapping[Tuple[str, str], Any]) -> List[Signal]:
    """Las señales de un análisis con las líneas vigentes de los dos registros (`p2_model_feedback.latest_lines`)."""
    from tools import p0_prospectivo as frozen
    p0_line = frozen.valid_log_line(latest_p0, trade_id, frozen.MODEL, frozen.MODEL_HASH)
    p2_line = frozen.valid_log_line(latest_p2, trade_id, frozen.P2_MODEL)
    d600 = None if p2_line is None or p2_line.get("p2_rescaled") is None else float(p2_line["p2_rescaled"])
    return shadow_signals(layers, p0_line=p0_line, d600=d600)


def record_signals(session: Any, trade_id: str, signals: Sequence[Signal], *, created_at: datetime) -> int:
    """Guarda las señales que todavía no estén (una por análisis y tipo). Devuelve cuántas agregó."""
    from tools.database import ShadowSignal
    present = {row.kind for row in session.query(ShadowSignal).filter(ShadowSignal.trade_id == trade_id,
                                                                     ShadowSignal.row_type == ROW_SIGNAL)}
    added = 0
    for signal in signals:
        if signal.kind in present:
            continue
        session.add(ShadowSignal(trade_id=trade_id, kind=signal.kind, row_type=ROW_SIGNAL, created_at=created_at,
                                 payload=json.dumps(dict(signal.detail, direction=signal.direction), sort_keys=True)))
        added += 1
    session.commit()
    return added


# --- T55: resultado medido y catch-up (RF-50 a RF-52) -----------------------------------------------------------------

KIND_PLAN_OUTCOME = "plan_outcome"
KIND_LIMIT_4H = "limit_midpoint_4h"
KIND_LIMIT_NOEXP = "limit_midpoint_noexp"
ROW_RESULT = "result"
_SIDE = {1: BUY, -1: SELL}


def market_outcome(direction: str, entry: float, stop: float, target: float, path: Sequence[Bar], *,
                   start: datetime) -> ShadowLimitResult:
    """Entrar a mercado en `start` y gestionar con la Regla 2 (el resultado medido, RF-52)."""
    (e, sl, tp), _ = _normalized(direction, (entry, stop, target), [])
    bars = [b for b in path if b.time >= start]
    _, hl = _normalized(direction, (), bars)
    if not sl < e < tp:
        return ShadowLimitResult(NO_ORDER)
    R, k = manage(e, sl, tp, hl)
    if R is None:
        return ShadowLimitResult(OPEN, None, start)
    return ShadowLimitResult(FILLED, R, start, bars[k].time)


def _resolved(result: ShadowLimitResult, covered: bool) -> bool:
    return result.status in (FILLED, CANCELLED_TARGET, EXPIRED, NO_ORDER) or covered


def _payload(result: ShadowLimitResult, **extra: Any) -> Dict[str, Any]:
    out = {"status": result.status, "R": result.R, **extra}
    for name in ("fill_time", "exit_time"):
        value = getattr(result, name)
        out[name] = None if value is None else value.isoformat(timespec="seconds")
    return out


def catch_up(symbol: str, accounts_data_dir: Optional[str] = None, bank_root: Optional[str] = None,
             real_accounts: Optional[Mapping[str, str]] = None, symbol_map: Optional[Mapping[str, str]] = None) -> int:
    """Los registros en paralelo y los resultados medidos de los planes de `symbol`. Devuelve cuántas filas agregó."""
    import os
    import sqlite3
    from sqlalchemy.orm import Session
    import config.auto_resolution as cfg
    from config.execution import CONFIG
    from core.candle_resolution import forward_path, horizon_end, start_price
    from tools import p0_prospectivo as frozen
    from tools import p0_sistematico as ps
    from tools.candle_bank import bank_csv_path
    from tools.database import ShadowSignal, init_db
    from tools.execution_store import read_accounts
    from tools.p2_model_feedback import latest_lines, read_log

    data_dir = cfg.ACCOUNTS_DATA_DIR if accounts_data_dir is None else accounts_data_dir
    bank_root = cfg.CANDLE_BANK_DIR if bank_root is None else bank_root
    real_accounts = cfg.REAL_ACCOUNTS if real_accounts is None else real_accounts
    bank_dir = os.path.join(bank_root, symbol)
    candles = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in ps.ALL_TFS
               if os.path.exists(bank_csv_path(bank_dir, tf))}
    ladder = {tf: candles[tf] for tf in ps.LADDER if candles.get(tf)}
    if not ladder:
        return 0
    latest_p0 = latest_lines(read_log(os.path.join(data_dir, cfg.P0_MODEL_LOG_NAME)))
    latest_p2 = latest_lines(read_log(os.path.join(data_dir, cfg.P2_MODEL_LOG_NAME)))
    added = 0
    for key, rows in read_accounts(real_accounts, data_dir=data_dir).items():
        plans = [p for p in rows.plans if p["symbol"] == symbol and p["reason"] not in ("backdated", "test_session")]
        if not plans:
            continue
        db_path = os.path.join(data_dir, real_accounts[key])
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        levels = {r[0]: (r[1], r[2]) for r in con.execute(
            "SELECT id, edge_validation_price, structural_invalidation FROM unified_department")}
        con.close()
        layers = frozen.read_layers(db_path)
        session = Session(init_db(f"sqlite:///{db_path}"))
        done = {(r.trade_id, r.kind, r.row_type) for r in session.query(ShadowSignal)}
        by_trade: Dict[str, Dict[str, Any]] = {}
        for plan in plans:
            by_trade.setdefault(plan["trade_id"], plan)              # el primer plan: el del guardado
        for trade_id, plan in by_trade.items():
            saved = plan["saved_at"]
            saved = datetime.fromisoformat(saved) if isinstance(saved, str) else saved
            end = horizon_end(saved, candles.get("1H", []), cfg.MAX_HORIZON)
            path = [b for b in forward_path(saved, ladder) if end is None or b.time < end]
            covered = end is not None and bool(path) and path[-1].end >= end
            bank_entry = start_price(saved, ladder)
            new: List[Tuple[str, str, Dict[str, Any]]] = []
            if plan["direction"] and plan["stop"] is not None and plan["tp_b"] is not None:
                stop, target = float(plan["stop"]), float(plan["tp_b"])
                entry = float(plan["entry_ref"]) if plan["entry_ref"] is not None else (
                    bank_entry.price if bank_entry else None)
                if entry is not None:
                    outcome = market_outcome(plan["direction"], entry, stop, target, path, start=saved)
                    if _resolved(outcome, covered):
                        new.append((KIND_PLAN_OUTCOME, ROW_RESULT, _payload(outcome, entry=entry)))
                if plan["shadow_limit_entry"] is not None:
                    for kind, expiry in ((KIND_LIMIT_4H, CONFIG.shadow_limit_expiry_h), (KIND_LIMIT_NOEXP, None)):
                        limit = simulate_limit(plan["direction"], float(plan["shadow_limit_entry"]), stop, target,
                                               path, start=saved, expiry_h=expiry)
                        if _resolved(limit, covered):
                            new.append((kind, ROW_RESULT, _payload(limit, entry=float(plan["shadow_limit_entry"]))))
            signals = signals_for_analysis(trade_id, layers.get(trade_id, {}), latest_p0, latest_p2)
            new += [(sig.kind, ROW_SIGNAL, dict(sig.detail, direction=sig.direction)) for sig in signals]
            evp, si = levels.get(trade_id, (None, None))
            for sig in signals:
                if sig.direction == 0 or evp is None or si is None or bank_entry is None:
                    continue
                upper, lower = max(float(evp), float(si)), min(float(evp), float(si))
                target, stop = (upper, lower) if sig.direction > 0 else (lower, upper)
                outcome = market_outcome(_SIDE[sig.direction], bank_entry.price, stop, target, path, start=saved)
                if _resolved(outcome, covered):
                    new.append((sig.kind, ROW_RESULT, _payload(outcome, entry=bank_entry.price,
                                                               direction=sig.direction)))
            for kind, row_type, payload in new:
                if (trade_id, kind, row_type) in done:
                    continue
                session.add(ShadowSignal(trade_id=trade_id, kind=kind, row_type=row_type, created_at=datetime.now(),
                                         payload=json.dumps(payload, sort_keys=True, default=str)))
                done.add((trade_id, kind, row_type))
                added += 1
        session.commit()
        session.close()
    return added
