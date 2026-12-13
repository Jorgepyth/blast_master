"""
tools/p2_vista.py — La vista P2 de un análisis: un HTML que se abre con Ctrl+J desde el detalle del análisis.

Muestra el P2 del operador (la capa cargada), el P2 sistemático de cada modelo de `P2_LOG_MODELS` (D y D600) con su
cuenta por temporalidad, las velas de esas temporalidades con sus EMA 20, 100 y 200, y el resultado del análisis.
- **Siempre muestra el P2 sistemático,** aunque el análisis siga abierto (decisión del operador, 2026-10-11).
- **El P0 sistemático (O2-v1.0) aparece solo con el análisis resuelto:** tocó un nivel o pasaron 48 h (opción A del
  operador, 2026-10-15; `docs/p0-reglas-opcion2.md`). Antes no entra ni al HTML, para no influir en las lecturas que
  miden H1, H2 y H3.
- **Solo lee** las DBs (`mode=ro`), el banco y el registro del P2. Escribe un solo archivo, el HTML, en
  `${ACCOUNTS_DATA_DIR}/reports/`: tiene datos del journal y queda fuera de git.
- **El P2 de cada modelo sale del registro.** Si no hay línea vigente (un análisis anterior al alta del modelo, o una que
  se reintenta), se calcula al abrir con la misma función que el registro (`model_p2`) y solo velas cerradas en el ancla.

Uso: Ctrl+J en el detalle del análisis, o `python tools/p2_vista.py --trade-id <id> [--account <clave>]`.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import traceback
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import pandas as pd

import config.auto_resolution as cfg
from core.candle_resolution import (OUTCOME_CONFIRMED, OUTCOME_INVALIDATED, OUTCOME_OPEN, anchor_missing_reason,
                                    bank_coverage, forward_path, horizon_end, start_price)
from core.outcome_metrics import analysis_anchor
from core.p0_fib import P0_LEVELS
from tools import p0_model_feedback as p0log
from tools import p0_opcion2 as o2
from tools import p0_sistematico as ps
from tools import p2_backtest
from tools import trade_preview as tpv
from tools.auto_resolution import bank_clock_reason, load_bank_candles, propose_for_trade, read_analysis_rows
from tools.candle_bank import bank_csv_path, read_candle_csv
from tools.p2_model_feedback import RETRY_STATUSES, STATUS_OK, latest_lines, model_p2, read_log

BARS_BEFORE = 90      # velas cerradas en el ancla que se dibujan por temporalidad
BARS_AFTER = 24       # velas posteriores, para "Mostrar lo que pasó después"
FIB_BARS_MIN, FIB_BARS_MAX = 60, 400   # velas antes del ancla en los gráficos del P0: las que haga falta para ver el punto A
ORDER_DELAY_MIN = 5                    # el trade hipotético se coloca 5 min después de guardar el mark price
TRADE_BARS_BEFORE = 24                 # velas de 15M antes de colocar la orden (6 h)
TRADE_BARS_MAX = 480                   # tope de velas de 15M del gráfico (5 días)
TRADE_TF = "15M"
P1_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
P1_IMAGE_MAX_BYTES = 8 * 1024 * 1024   # una imagen más grande no se incrusta (la página tiene que seguir abriendo rápido)
P1_IMAGE_KEYS = (("normal_fractal", "Fractal normal"), ("inverted_fractal", "Fractal invertido"))
GT_OFFSET = timedelta(hours=6)   # las horas del banco y de la DB son de Guatemala (UTC−6, sin horario de verano)
SCALE_WORDS = {-2: "bajista fuerte", -1: "bajista media", 0: "neutral o débil", 1: "alcista media", 2: "alcista fuerte"}
P0_MODEL, P0_MODEL_HASH = "O2-v1.0", "0265dd400d07"
STATE_WORDS = {"bullish": "Alcista", "bearish": "Bajista", "range": "Rango", "insufficient_history": "Sin historia"}
SITUATION_WORDS = {
    "insufficient_history": "sin historia suficiente",
    "range": "rango: sin tendencia",
    "trend_no_event": "tendencia, sin evento en un nivel",
    "trend_retracement_or_1_rejection": "rechazo en un nivel de retroceso",
    "trend_retracement_or_1_rupture": "ruptura de un nivel de retroceso",
    "trend_0_rejection": "rechazo en el nivel 0",
    "trend_0_rupture": "ruptura del nivel 0",
}


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------

def _epoch_ms(naive_gt: datetime) -> int:
    """Una hora de Guatemala sin zona, en milisegundos desde 1970 (UTC), para que el navegador la muestre bien."""
    return int((pd.Timestamp(naive_gt) + GT_OFFSET).value // 1_000_000)


def find_analysis(db_path: str, trade_id: str):
    """La fila del análisis, por id completo o por un prefijo único."""
    rows = read_analysis_rows(db_path)
    exact = [r for r in rows if r.trade_id == trade_id]
    matches = exact or [r for r in rows if r.trade_id.startswith(trade_id)]
    if len(matches) != 1:
        raise LookupError(f"{len(matches)} análisis coinciden con {trade_id!r} en {os.path.basename(db_path)}")
    return matches[0]


def operator_layer(db_path: str, trade_id: str, layer: str = "P2") -> Dict[str, Optional[str]]:
    conn = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT direction, strength, thesis FROM analysis_layer WHERE trade_id = ? AND layer_name = ?",
                           (trade_id, layer)).fetchone()
    finally:
        conn.close()
    direction, strength, thesis = row if row else (None, None, None)
    sign = 1 if direction == "Long" else -1 if direction == "Short" else 0
    weight = 2 if strength == "Strong" else 1 if strength == "Mid" else 0
    return {"direction": direction, "strength": strength, "thesis": thesis or "", "value": sign * weight}


def status_text(status: str, spec=None, weekly_bars: Optional[int] = None, symbol: Optional[str] = None) -> str:
    """El motivo por el que un modelo no da valor, en palabras."""
    if status.startswith("insufficient_history:"):
        tf = status.split(":", 1)[1]
        need = spec.min_bars_for(tf) if spec is not None else None
        have = f"; hay {weekly_bars}" if tf == "1W" and weekly_bars is not None else ""
        unit = "velas semanales" if tf == "1W" else f"velas de {tf}"
        return f"pide {need} {unit}{have}" if need else f"le falta historia en {tf}"
    if status.startswith("timeframe_not_in_bank:"):
        return f"falta la temporalidad {status.split(':', 1)[1]} en el banco"
    return {
        cfg.REASON_NO_MT5_SYMBOL: "el activo no tiene símbolo en MT5",
        cfg.REASON_CLOCK_UNVERIFIED: f"el reloj de las velas de {symbol} todavía no está verificado",
        cfg.REASON_CLOCK_MISALIGNED: f"el reloj de las velas de {symbol} no calza",
        cfg.REASON_PENDING_CANDLES: "las velas todavía no llegan a la hora del análisis",
    }.get(status, status)


def model_rows(by_tf: Dict[str, dict], spec) -> List[dict]:
    """La cuenta por temporalidad, con la misma regla que `compute_score_p2_sistematico`."""
    rows = []
    for tf in spec.timeframes:
        d = by_tf.get(tf) or {}
        chain = [d.get("price"), d.get("ema20"), d.get("ema100"), d.get("ema200")]
        if any(v is None for v in chain):
            ema_bias = None
        elif all(chain[i] > chain[i + 1] for i in range(3)):
            ema_bias = 1
        elif all(chain[i] < chain[i + 1] for i in range(3)):
            ema_bias = -1
        else:
            ema_bias = 0
        adx = d.get("adx")
        force = None if adx is None else p2_backtest.strength_from_adx(adx)
        bias = d.get("bias")
        contribution = None if bias is None or force is None else spec.weights[tf] * bias * force
        rows.append({"tf": tf, "weight": spec.weights[tf], "price": d.get("price"), "ema20": d.get("ema20"),
                     "ema100": d.get("ema100"), "ema200": d.get("ema200"), "plus_di": d.get("plus_di"),
                     "minus_di": d.get("minus_di"), "adx": adx, "ema_bias": ema_bias, "bias": bias, "force": force,
                     "contribution": contribution, "bars": d.get("bars")})
    return rows


def systematic_p2(trade_id: str, symbol: Optional[str], anchor: datetime, bank_root: str, log_path: str,
                  models: Sequence[str], weekly_bars: Optional[int]) -> List[dict]:
    """El P2 de cada modelo: la línea vigente del registro o, si no hay una definitiva, calculado ahora."""
    latest = latest_lines(read_log(log_path))
    out = []
    for name in models:
        spec = p2_backtest.MODELS_BY_NAME.get(name)
        if spec is None:
            out.append({"name": name, "status": "unknown_model", "text": "modelo desconocido"})
            continue
        line = latest.get((trade_id, name))
        if line is not None and line.data.get("status") not in RETRY_STATUSES:
            data, source = line.data, "registro"
            status, raw, rescaled, by_tf = data.get("status"), data.get("p2_raw"), data.get("p2_rescaled"), \
                data.get("by_tf") or {}
        else:
            status, raw, rescaled, by_tf = model_p2(spec, symbol, anchor, bank_root)
            source = "calculado al abrir"
        entry = {"name": name, "status": status, "source": source}
        if status == STATUS_OK:
            entry.update({"raw": raw, "rescaled": rescaled, "rows": model_rows(by_tf, spec)})
        else:
            entry["text"] = status_text(status, spec, weekly_bars, symbol)
        out.append(entry)
    return out


def chart_series(bank_dir: str, timeframes: Sequence[str], anchor: datetime, before: int = BARS_BEFORE,
                 after: int = BARS_AFTER, with_ema: bool = True) -> Dict[str, dict]:
    """Por temporalidad: las últimas velas cerradas en el ancla y las siguientes, con sus EMA (calculadas sobre toda la
    historia del banco, así que en el ancla valen lo mismo que en el modelo). Sin `with_ema` solo trae las velas."""
    charts = {}
    for tf in timeframes:
        df = read_candle_csv(bank_csv_path(bank_dir, tf))
        if df.empty:
            continue
        df = df.sort_values("time").reset_index(drop=True)
        times = pd.to_datetime(df["time"])
        closed = times + pd.Timedelta(minutes=p2_backtest.TIMEFRAME_MINUTES[tf]) <= pd.Timestamp(anchor)
        n_closed = int(closed.sum())
        if n_closed == 0:
            continue
        lo, hi = max(0, n_closed - before), min(len(df), n_closed + after)
        part = df.iloc[lo:hi]
        charts[tf] = {
            "minutes": p2_backtest.TIMEFRAME_MINUTES[tf],
            "n_before": n_closed - lo,
            "closed_total": n_closed,
            "bars": [[_epoch_ms(t), round(float(o), 5), round(float(h), 5), round(float(l), 5), round(float(c), 5)]
                     for t, o, h, l, c in zip(pd.to_datetime(part["time"]), part["open"], part["high"], part["low"],
                                              part["close"])],
        }
        if with_ema:
            emas = {n: p2_backtest._ema(df["close"].astype(float), n) for n in (20, 100, 200)}
            charts[tf].update({f"ema{n}": [round(float(v), 5) for v in emas[n].iloc[lo:hi]] for n in (20, 100, 200)})
    return charts


def resolution_summary(db_path: str, trade_id: str, bank_root: str, anchor: datetime,
                       now: Optional[datetime] = None) -> dict:
    """El resultado del análisis según las velas (el mismo resolvedor de los audits), en dos líneas, y si ya se resolvió:
    tocó un nivel, o pasaron las 48 h de S4 estricto. `hours_left` dice cuánto falta cuando todavía no."""
    now = now or p0log._now_gt()
    window = timedelta(hours=cfg.S4_WINDOW_H)
    left = max(0.0, (window - (now - anchor)).total_seconds() / 3600)
    by_time = {"resolved": left == 0, "hours_left": None if left == 0 else left}
    try:
        proposal = propose_for_trade(db_path, trade_id, bank_root)
    except Exception as exc:  # la vista no se cae por el resultado: lo dice
        return {"title": "Sin resultado", "note": f"no se pudo calcular ({type(exc).__name__})", **by_time}
    res = proposal.resolution
    if res is not None and res.outcome in (OUTCOME_CONFIRMED, OUTCOME_INVALIDATED) and res.first_touch is not None:
        hours = (res.first_touch.touch_time - anchor).total_seconds() / 3600
        hit = res.outcome == OUTCOME_CONFIRMED
        title = "Tocó el objetivo" if hit else "Tocó la invalidación"
        s4 = "en S4 estricto, acierto" if hit and hours <= cfg.S4_WINDOW_H else "en S4 estricto, falla"
        return {"title": title, "note": f"a las {hours:.0f} h · {s4}", "resolved": True, "hours_left": None,
                "winner": "target" if hit else "invalidation"}
    if res is not None and res.outcome == OUTCOME_OPEN:
        return {"title": "Sin toque", "note": "no tocó ningún nivel en todo el horizonte · en S4 estricto, falla",
                "resolved": True, "hours_left": None, "winner": "none"}
    if not by_time["resolved"]:
        return {"title": "Abierto", "note": f"faltan {left:.0f} h para las 48 h", **by_time}
    reason = proposal.reason or (res.outcome if res else "")
    if reason == cfg.REASON_PENDING_CANDLES:
        return {"title": "Sin toque todavía", "note": "las velas todavía no cubren todo el camino", **by_time}
    return {"title": "Sin resultado", "note": status_text(reason, symbol=proposal.symbol) if reason else "",
            **by_time}


def systematic_p0(trade_id: str, symbol: Optional[str], anchor: datetime, bank_root: str, log_path: str) -> dict:
    """El P0 sistemático (O2-v1.0) del análisis: la línea vigente del registro, con la huella congelada, o calculado
    ahora con la misma función que el registro (velas cerradas en el ancla)."""
    line = latest_lines(read_log(log_path)).get((trade_id, P0_MODEL))
    if line is not None and line.data.get("status") == STATUS_OK and line.data.get("model_hash") == P0_MODEL_HASH:
        status, direction, strength, by_tf = STATUS_OK, line.data.get("direction"), line.data.get("strength"), \
            line.data.get("by_tf") or {}
        source = "registro"
    else:
        status, direction, strength, by_tf = p0log.model_p0(o2.MODELS_BY_NAME[P0_MODEL], symbol, anchor, bank_root)
        source = "calculado al abrir"
    if status != STATUS_OK:
        return {"model": P0_MODEL, "status": status, "source": source, "text": status_text(status, symbol=symbol)}
    rows = []
    for tf in o2.ORDER:
        d = by_tf.get(tf)
        if not d:
            continue
        leg = d.get("leg") or None
        rows.append({"tf": tf, "state": STATE_WORDS.get(d.get("state"), d.get("state") or "—"),
                     "situation": SITUATION_WORDS.get(d.get("situation"), d.get("situation") or "—"),
                     "score": d.get("score"), "leg": None if leg is None else [leg.get("a"), leg.get("b")],
                     "leg_detail": leg, "last_event": d.get("last_event")})
    return {"model": P0_MODEL, "status": STATUS_OK, "source": source, "direction": direction, "strength": strength,
            "rows": rows}


def fib_levels(a: float, b: float) -> List[dict]:
    """Los niveles de Fibonacci del P0 sobre el tramo A → B: `L_r = B − r·(B − A)`, con r = 0 (B, el final del impulso) y
    r = 1 (A, su inicio). Son los mismos `P0_LEVELS` de `core/p0_fib.py` que usa el modelo."""
    return [{"r": r, "price": round(b - r * (b - a), 5)} for r in P0_LEVELS]


def fib_charts(p0: dict, bank_dir: Optional[str], anchor: datetime) -> Dict[str, dict]:
    """Por temporalidad del P0 sistemático: el tramo A → B que leyó el modelo, sus niveles de Fibonacci y las velas de esa
    temporalidad (desde antes del punto A hasta unas pocas después del ancla). Solo hay datos con el P0 a la vista."""
    out: Dict[str, dict] = {}
    if not bank_dir or p0.get("status") != STATUS_OK:
        return out
    for row in p0.get("rows", []):
        leg = row.get("leg_detail")
        tf = row["tf"]
        if not leg or leg.get("a_time") is None or leg.get("b_time") is None:
            continue
        minutes = p2_backtest.TIMEFRAME_MINUTES[tf]
        a_time, b_time = datetime.fromisoformat(leg["a_time"]), datetime.fromisoformat(leg["b_time"])
        span = int((anchor - min(a_time, b_time)).total_seconds() // 60 // minutes) + 12
        before = max(FIB_BARS_MIN, min(FIB_BARS_MAX, span))
        series = chart_series(bank_dir, [tf], anchor, before=before, with_ema=False).get(tf)
        if series is None:
            continue
        out[tf] = {**series, "a": {"price": leg["a"], "ms": _epoch_ms(a_time)},
                   "b": {"price": leg["b"], "ms": _epoch_ms(b_time)}, "up": leg["b"] > leg["a"],
                   "levels": fib_levels(leg["a"], leg["b"]), "state": row["state"], "situation": row["situation"],
                   "score": row["score"], "last_event": row.get("last_event"),
                   "starts_before_chart": _epoch_ms(a_time) < series["bars"][0][0]}
    return out


def operator_p0_labels(thesis: str) -> dict:
    """Lo que escribió el operador por temporalidad en la tesis del P0: `1DT-BL` = tramo alcista, `4HT-BR` = tramo bajista,
    y `12HT-BR == 1DT` = el tramo de 12H es el mismo de 1D (`parse_thesis_labels`, D20 del pre-registro del P0)."""
    labels, refs = ps.parse_thesis_labels(thesis or "")
    return {"labels": labels, "refs": refs}


def edge_comparison(db_path: str, trade_id: str, thesis_dir: int, models: List[dict], p0: dict, result: dict) -> dict:
    """El bias final del edge, con los cinco P manuales y con el P0 y el P2 sistemáticos (P1, P3 y P4 manuales), y qué
    habría pasado con cada uno. El lado sistemático exige el P0, así que solo existe con el análisis resuelto."""
    from cli.main import determine_market_bias, get_dir_val, get_str_val
    from core.math_engine import calculate_edge_score
    layers = [operator_layer(db_path, trade_id, f"P{k}") for k in range(5)]
    xs = [float(L["value"]) for L in layers]
    words = {"Bullish": "Alcista", "Bearish": "Bajista"}

    def outcome(bias: str) -> dict:
        d = 1 if bias == "Bullish" else -1 if bias == "Bearish" else 0
        winner = result.get("winner")
        if not result.get("resolved") or winner is None:
            return {"verdict": "pendiente", "text": "el análisis sigue abierto"}
        if d == 0:
            return {"verdict": "none", "text": "no opina"}
        if thesis_dir == 0:
            return {"verdict": "none", "text": "sin niveles para medirlo"}
        if winner == "none":
            return {"verdict": "miss", "text": "falla: no tocó ningún nivel"}
        right = thesis_dir if winner == "target" else -thesis_dir
        return {"verdict": "hit" if d == right else "miss",
                "text": "acierta" if d == right else "falla"}

    def side(label: str, values: List[float], note: str) -> dict:
        score = calculate_edge_score(*values)
        bias = determine_market_bias(score)
        return {"label": label, "score": round(score, 3), "bias": words.get(bias, "Choppy"), "note": note,
                "direction": 1 if bias == "Bullish" else -1 if bias == "Bearish" else 0, **outcome(bias)}

    manual = side("Análisis manual", xs, "P0 a P4 como los cargaste")
    ok_p2 = [m for m in models if m.get("status") == STATUS_OK]
    ok_p2 = sorted(ok_p2, key=lambda m: m["name"] != "D600")
    if p0.get("hidden"):
        return {"manual": manual, "systematic": None, "reason": "El P0 sistemático se ve con el análisis resuelto."}
    if p0.get("status") != STATUS_OK or not ok_p2:
        return {"manual": manual, "systematic": None,
                "reason": "El sistema no da P0 o P2 para este análisis, así que no hay bias sistemático."}
    x0 = get_dir_val(p0.get("direction")) * get_str_val(p0.get("strength"))
    p2m = ok_p2[0]
    sysv = list(xs)
    sysv[0], sysv[2] = float(x0), float(p2m["rescaled"])
    systematic = side("Bias sistemático", sysv, f"P0 {p0['model']} y P2 {p2m['name']}; P1, P3 y P4 manuales")
    return {"manual": manual, "systematic": systematic, "reason": None,
            "layers": [{"name": f"P{k}", "manual": xs[k],
                        "systematic": sysv[k], "is_sys": k in (0, 2)} for k in range(5)]}


def p1_images(db_path: str, trade_id: str) -> List[dict]:
    """Las imágenes del P1 que abre Ctrl+F en el detalle del análisis: el fractal normal y el invertido, cuyas rutas
    guarda la tesis del P1 como JSON (`normal_fractal`, `inverted_fractal`). Van incrustadas en la página, así que el HTML
    sigue completo al imprimirlo o guardarlo como PDF. Una ruta vacía, una imagen que ya no está o una que pesa más de
    `P1_IMAGE_MAX_BYTES` no entra: sin imágenes, la lista queda vacía y la vista no arma la sección."""
    try:
        data = json.loads(operator_layer(db_path, trade_id, "P1")["thesis"] or "{}")
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []
    out = []
    for key, label in P1_IMAGE_KEYS:
        raw = data.get(key)
        if not raw or str(raw) in ("nan", "None"):
            continue
        path = str(raw)
        candidates = [path] if os.path.isabs(path) else [os.path.join(ROOT_DIR, path), os.path.abspath(path)]
        found = next((p for p in candidates if os.path.isfile(p)), None)
        mime = P1_IMAGE_TYPES.get(os.path.splitext(path)[1].lower())
        if found is None or mime is None or os.path.getsize(found) > P1_IMAGE_MAX_BYTES:
            continue
        with open(found, "rb") as handle:
            out.append({"kind": key, "label": label, "name": os.path.basename(found), "bytes": os.path.getsize(found),
                        "src": f"data:{mime};base64,{base64.b64encode(handle.read()).decode('ascii')}"})
    return out


DIRECTION_WORDS = {1: "Long", -1: "Short", 0: "Neutral"}


def _cell_from_value(value) -> Optional[dict]:
    """Dirección y fuerza de un valor de capa en la escala del edge: ±2 fuerte, ±1 media, 0 neutral."""
    if value is None:
        return None
    v = int(round(value))
    return {"direction": DIRECTION_WORDS[(v > 0) - (v < 0)], "strength": "Strong" if abs(v) >= 2 else "Mid" if abs(v) == 1 else None}


def layer_rows(db_path: str, trade_id: str, p0: dict, models: List[dict]) -> List[dict]:
    """Dirección y fuerza de cada capa, manual y sistemática, para la tabla del bias final. P1, P3 y P4 son una sola fila:
    el bias sistemático las toma tal como las cargó el operador. El P2 sistemático siempre se ve; el P0, solo con el
    análisis resuelto."""
    manual = [operator_layer(db_path, trade_id, f"P{k}") for k in range(5)]

    def mcell(k: int) -> dict:
        L = manual[k]
        return {"direction": L["direction"], "strength": L["strength"], "loaded": L["direction"] is not None}

    ok_p2 = sorted((m for m in models if m.get("status") == STATUS_OK), key=lambda m: m["name"] != "D600")
    if p0.get("hidden"):
        sys_p0, p0_note = None, "se ve con el análisis resuelto"
    elif p0.get("status") != STATUS_OK:
        sys_p0, p0_note = None, p0.get("text") or "no disponible"
    else:
        direction = int(p0.get("direction") or 0)
        sys_p0 = {"direction": DIRECTION_WORDS[direction], "strength": p0.get("strength") if direction else None}
        p0_note = None
    sys_p2 = _cell_from_value(ok_p2[0]["rescaled"]) if ok_p2 else None
    return [
        {"name": "P0", "manual": mcell(0), "systematic": sys_p0, "sys_label": p0.get("model", P0_MODEL), "sys_note": p0_note},
        {"name": "P2", "manual": mcell(2), "systematic": sys_p2, "sys_label": ok_p2[0]["name"] if ok_p2 else "D600",
         "sys_note": None if ok_p2 else "ningún modelo da valor"},
        {"name": "P1 · P3 · P4", "shared": True, "items": [{"layer": f"P{k}", "cell": mcell(k)} for k in (1, 3, 4)]},
    ]


def trade_previews(row, bank_dir: Optional[str], comparison: dict, thesis_dir: int, symbol: Optional[str]) -> dict:
    """Los dos trades hipotéticos del análisis, colocados 5 min después de guardar el mark price: Reglas 1+2 y mercado +
    Regla 2 (spec 003 §4), con la dirección del bias manual y, si ya se ve, la del sistemático. Las velas para dibujarlos
    son de 15M. La simulación usa la escalera completa del banco (1M a 1H), así que el toque es el de las velas finas."""
    if not bank_dir or not os.path.isdir(bank_dir):
        return {"status": "no_data", "text": f"No hay velas de {symbol or 'este activo'} en el banco."}
    reason = bank_clock_reason(bank_dir)
    if reason:
        return {"status": "no_data", "text": "No se puede simular: " + status_text(reason, symbol=symbol) + "."}
    source = "mark_price_time" if row.mark_price_time else "created_at"
    placed_at = (row.mark_price_time or row.created_at) + timedelta(minutes=ORDER_DELAY_MIN)
    evp, si = row.edge_validation_price, row.structural_invalidation
    if evp is None or si is None:
        return {"status": "no_data", "text": "El análisis no tiene precio de validación o de invalidación."}
    upper, lower = max(evp, si), min(evp, si)
    ladder = load_bank_candles(bank_dir)
    missing = anchor_missing_reason(placed_at, bank_coverage(ladder))
    sp = None if missing else start_price(placed_at, ladder)
    if sp is None:
        return {"status": "no_data", "text": "Las velas todavía no llegan a la hora de colocar la orden."
                if missing != cfg.REASON_NO_HISTORY else "El banco no tiene velas de esa fecha."}
    end = horizon_end(placed_at, ladder.get("1H") or (), cfg.MAX_HORIZON)
    bars: List[tpv.Bar] = []
    for bar in forward_path(placed_at, ladder):
        if end is not None and bar.time >= end:
            break
        bars.append(tpv.Bar(bar.time, bar.high, bar.low))
        if bar.high >= upper or bar.low <= lower:
            break
    variants, last_event = [], placed_at
    sides = [("manual", "Bias manual", comparison["manual"])]
    if comparison.get("systematic"):
        sides.append(("systematic", "Bias sistemático", comparison["systematic"]))
    for key, label, side in sides:
        d = side["direction"]
        entry = {"key": key, "label": label, "bias": side["bias"], "direction": d, "trades": None,
                 "against_thesis": bool(d and thesis_dir and d != thesis_dir)}
        if d:
            target, stop = (upper, lower) if d > 0 else (lower, upper)
            trades = [tpv.simulate(d, sp.price, target, stop, bars, placed_at, mode)
                      for mode in (tpv.MODE_RULES_12, tpv.MODE_MARKET)]
            for t in trades:
                last_event = max(last_event, t["exit_time"] or t["fill_time"] or placed_at)
                if t["status"] == tpv.STATUS_EXPIRED:
                    last_event = max(last_event, placed_at + timedelta(hours=tpv.EXPIRY_HOURS))
            entry["trades"] = [dict(tpv.serialize(t, _epoch_ms), label=name)
                               for t, name in zip(trades, ("Reglas 1+2", "Mercado + Regla 2"))]
        variants.append(entry)
    if any(t is not None and t["status"] in (tpv.STATUS_OPEN, tpv.STATUS_PENDING)
           for v in variants for t in (v["trades"] or [])) and bars:
        last_event = max(last_event, bars[-1].time)
    chart = None
    df = read_candle_csv(bank_csv_path(bank_dir, TRADE_TF))
    if not df.empty and any(v["trades"] for v in variants):
        df = df.sort_values("time").reset_index(drop=True)
        times = pd.to_datetime(df["time"])
        step = pd.Timedelta(minutes=p2_backtest.TIMEFRAME_MINUTES[TRADE_TF])
        n_before_placed = int((times + step <= pd.Timestamp(placed_at)).sum())
        lo = max(0, n_before_placed - TRADE_BARS_BEFORE)
        hi = int((times <= pd.Timestamp(last_event) + 8 * step).sum())
        hi = max(hi, min(len(df), n_before_placed + 8))
        truncated = hi - lo > TRADE_BARS_MAX
        hi = min(hi, lo + TRADE_BARS_MAX)
        part = df.iloc[lo:hi]
        chart = {"minutes": p2_backtest.TIMEFRAME_MINUTES[TRADE_TF], "n_before": n_before_placed - lo, "truncated": truncated,
                 "bars": [[_epoch_ms(t), round(float(o), 5), round(float(h), 5), round(float(l), 5), round(float(c), 5)]
                          for t, o, h, l, c in zip(pd.to_datetime(part["time"]), part["open"], part["high"], part["low"],
                                                   part["close"])]}
    return {"status": "ok", "placed_ms": _epoch_ms(placed_at), "placed_source": source, "delay_min": ORDER_DELAY_MIN,
            "start_price": sp.price, "start_tf": sp.timeframe, "evp": evp, "si": si, "expiry_h": tpv.EXPIRY_HOURS,
            "chart": chart, "variants": variants}


def build_view(db_path: str, trade_id: str, data_dir: Optional[str] = None, bank_root: Optional[str] = None,
               log_path: Optional[str] = None, models: Optional[Sequence[str]] = None,
               now: Optional[datetime] = None, p0_log_path: Optional[str] = None) -> dict:
    """Todo lo que la vista necesita de un análisis, sin escribir nada. El P0 sistemático solo entra si el análisis ya
    se resolvió; si no, la vista dice cuánto falta y el dato no está en ningún lado del HTML."""
    data_dir = cfg.ACCOUNTS_DATA_DIR if data_dir is None else data_dir
    bank_root = os.path.join(data_dir, "candle_bank") if bank_root is None else bank_root
    log_path = os.path.join(data_dir, cfg.P2_MODEL_LOG_NAME) if log_path is None else log_path
    p0_log_path = os.path.join(data_dir, cfg.P0_MODEL_LOG_NAME) if p0_log_path is None else p0_log_path
    models = list(cfg.P2_LOG_MODELS) if models is None else list(models)
    row = find_analysis(db_path, trade_id)
    anchor = analysis_anchor(row.analysis_start_time, row.created_at, row.is_backdated)
    symbol = cfg.MT5_SYMBOL_MAP.get(row.asset)
    bank_dir = os.path.join(bank_root, symbol) if symbol else None
    timeframes: List[str] = []
    for name in models:
        spec = p2_backtest.MODELS_BY_NAME.get(name)
        for tf in (spec.timeframes if spec else ()):
            if tf not in timeframes:
                timeframes.append(tf)
    charts = chart_series(bank_dir, timeframes, anchor) if bank_dir and os.path.isdir(bank_dir) else {}
    weekly = charts.get("1W", {}).get("closed_total")
    thesis_dir = 0
    if row.edge_validation_price is not None and row.structural_invalidation is not None:
        thesis_dir = 1 if row.edge_validation_price > row.structural_invalidation else -1
    result = resolution_summary(db_path, row.trade_id, bank_root, anchor, now)
    p2_models = systematic_p2(row.trade_id, symbol, anchor, bank_root, log_path, models, weekly)
    p0_view = systematic_p0(row.trade_id, symbol, anchor, bank_root, p0_log_path) if result["resolved"] \
        else {"hidden": True, "hours_left": result["hours_left"]}
    if not p0_view.get("hidden"):
        p0_view["fib"] = fib_charts(p0_view, bank_dir, anchor)      # solo con el P0 a la vista: lleva los tramos del modelo
    operator_p0 = operator_layer(db_path, row.trade_id, "P0")
    operator_p0.update(operator_p0_labels(operator_p0["thesis"]))
    comparison = edge_comparison(db_path, row.trade_id, thesis_dir, p2_models, p0_view, result)
    comparison["layer_rows"] = layer_rows(db_path, row.trade_id, p0_view, p2_models)
    try:
        trades = trade_previews(row, bank_dir, comparison, thesis_dir, symbol)
    except Exception as exc:  # la vista no se cae por el trade hipotético: lo dice
        trades = {"status": "no_data", "text": f"No se pudo simular el trade ({type(exc).__name__})."}
    return {
        "generated_at": (now or datetime.now()).strftime("%Y-%m-%d %H:%M"),
        "analysis": {"id": row.trade_id, "id8": row.trade_id[:8], "asset": row.asset, "symbol": symbol,
                     "anchor_ms": _epoch_ms(anchor), "thesis_dir": thesis_dir, "is_backdated": bool(row.is_backdated),
                     "evp": row.edge_validation_price, "si": row.structural_invalidation},
        "operator": operator_layer(db_path, row.trade_id),
        "models": p2_models,
        "charts": charts,
        "result": result,
        "operator_p0": operator_p0,
        "p0": p0_view,
        "comparison": comparison,
        "trades": trades,
        "p1_images": p1_images(db_path, row.trade_id),
        "scale_words": {str(k): v for k, v in SCALE_WORDS.items()},
    }


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------

def render_html(view: dict) -> str:
    payload = json.dumps(view, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
    title = f"Vista P2 · {view['analysis'].get('asset') or ''} · {view['analysis']['id8']}"
    return TEMPLATE.replace("__TITLE__", html.escape(title)).replace("__DATA__", payload)


def write_view(view: dict, out_dir: Optional[str] = None) -> str:
    out_dir = os.path.join(cfg.ACCOUNTS_DATA_DIR, "reports") if out_dir is None else out_dir
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"p2_{view['analysis']['id8']}.html")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_html(view))
    return path


def error_page(trade_id: str, exc: BaseException) -> str:
    detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
    return ("<!doctype html><html lang=\"es\"><head><meta charset=\"utf-8\"><title>Vista P2</title>"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"></head>"
            "<body style=\"font:15px/1.5 system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px\">"
            f"<h1 style=\"font-size:1.3rem\">No se pudo armar la vista P2 de {html.escape(trade_id[:8])}</h1>"
            f"<pre style=\"white-space:pre-wrap\">{html.escape(detail)}</pre></body></html>")


def open_file(path: str) -> bool:
    """Abre el archivo con el navegador del sistema: en WSL con `wslview`, si no con `xdg-open` o `gio`."""
    abs_path = os.path.abspath(path)
    try:
        if platform.system() == "Windows":
            os.startfile(abs_path)  # type: ignore[attr-defined]
            return True
        if platform.system() == "Darwin":
            subprocess.Popen(["open", abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        for cmd in (["wslview"], ["xdg-open"], ["gio", "open"]):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd + [abs_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
    except Exception:
        return False
    return False


def open_p2_view(db_path: str, trade_id: str, out_dir: Optional[str] = None, open_it: bool = True, **kwargs) -> str:
    """Arma, guarda y abre la vista. Si algo falla, guarda y abre una página con el error: Ctrl+J nunca queda mudo."""
    out_dir = os.path.join(cfg.ACCOUNTS_DATA_DIR, "reports") if out_dir is None else out_dir
    try:
        path = write_view(build_view(db_path, trade_id, **kwargs), out_dir)
    except Exception as exc:
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, f"p2_{trade_id[:8]}.html")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(error_page(trade_id, exc))
    if open_it:
        open_file(path)
    return path


def db_path_of(raw_conn) -> Optional[str]:
    """La ruta del archivo de una conexión sqlite3 abierta (la del detalle del análisis)."""
    try:
        for _, name, file in raw_conn.execute("PRAGMA database_list").fetchall():
            if name == "main" and file:
                return file
    except Exception:
        return None
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Arma y abre la vista P2 de un análisis.")
    parser.add_argument("--trade-id", required=True, help="id del análisis, completo o un prefijo único")
    parser.add_argument("--account", help="clave de cuenta (000, 001, 002, 003); sin ella se busca en todas")
    parser.add_argument("--no-open", action="store_true", help="solo guardar el HTML")
    args = parser.parse_args(argv)
    accounts = {args.account: cfg.REAL_ACCOUNTS[args.account]} if args.account else cfg.REAL_ACCOUNTS
    for db_name in accounts.values():
        db_path = os.path.join(cfg.ACCOUNTS_DATA_DIR, db_name)
        if not os.path.exists(db_path):
            continue
        try:
            find_analysis(db_path, args.trade_id)
        except LookupError:
            continue
        print(open_p2_view(db_path, args.trade_id, open_it=not args.no_open))
        return 0
    print(f"No se encontró un único análisis {args.trade_id!r}.", file=sys.stderr)
    return 1


TEMPLATE = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
/* Paleta "golden hour": crema de amanecer, ámbar, naranja quemado y malva de horizonte. En oscuro, "crepúsculo". */
:root {
  color-scheme: light;
  --page: #fbf1df; --surface: #fff9ee; --ink: #3a2616; --ink-2: #6a4e36; --muted: #8f7152; --grid: #f0dfc2;
  --axis: #d6bc93; --border: rgba(122, 72, 16, 0.16); --chip: #f8e6c4; --shadow: rgba(122, 72, 16, 0.10);
  --sun: #e39a0b; --sun-deep: #d9822b; --ember: #c4501b; --dusk: #8e4b6b; --rose: #e58f76; --honey: #fbd98b;
  --olive: #66761f; --crimson: #b3331f; --focus: #c4501b;
  --candle-up: #ffffff; --candle-up-edge: #6f6e69; --candle-down: #8f8e88; --wick: #8f8e88;
  --ema20: #d98c0a; --ema100: #c4501b; --ema200: #8e4b6b; --bar: #d9822b;
  --future: rgba(217, 130, 43, 0.08); --band: rgba(251, 217, 139, 0.42);
  --risk: rgba(179, 51, 31, 0.10); --reward: rgba(102, 118, 31, 0.12);
  --hero-from: #ffe3a1; --hero-mid: #fdc46b; --hero-to: #f2a077; --hero-ink: #3a2616;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --page: #1b1210; --surface: #271a15; --ink: #fbebd2; --ink-2: #d8be9e; --muted: #a38a70; --grid: #3a2a21;
    --axis: #5b4535; --border: rgba(255, 214, 150, 0.14); --chip: #3a2a21; --shadow: rgba(0, 0, 0, 0.35);
    --sun: #f5b544; --sun-deep: #f08e3c; --ember: #e8683a; --dusk: #d58bb5; --rose: #f0a58e; --honey: #6b4b1e;
    --olive: #a9bd5a; --crimson: #f26b5b; --focus: #f5b544;
    --candle-up: #f4f3ef; --candle-up-edge: #f4f3ef; --candle-down: #6e6d68; --wick: #8a8984;
    --ema20: #f5b544; --ema100: #f0753a; --ema200: #d58bb5; --bar: #f08e3c;
    --future: rgba(245, 181, 68, 0.07); --band: rgba(245, 181, 68, 0.16);
    --risk: rgba(242, 107, 91, 0.14); --reward: rgba(169, 189, 90, 0.14);
    --hero-from: #4a2a1a; --hero-mid: #7a3e1e; --hero-to: #b0572a; --hero-ink: #fff1d6;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #1b1210; --surface: #271a15; --ink: #fbebd2; --ink-2: #d8be9e; --muted: #a38a70; --grid: #3a2a21;
  --axis: #5b4535; --border: rgba(255, 214, 150, 0.14); --chip: #3a2a21; --shadow: rgba(0, 0, 0, 0.35);
  --sun: #f5b544; --sun-deep: #f08e3c; --ember: #e8683a; --dusk: #d58bb5; --rose: #f0a58e; --honey: #6b4b1e;
  --olive: #a9bd5a; --crimson: #f26b5b; --focus: #f5b544;
  --candle-up: #f4f3ef; --candle-up-edge: #f4f3ef; --candle-down: #6e6d68; --wick: #8a8984;
  --ema20: #f5b544; --ema100: #f0753a; --ema200: #d58bb5; --bar: #f08e3c;
  --future: rgba(245, 181, 68, 0.07); --band: rgba(245, 181, 68, 0.16);
  --risk: rgba(242, 107, 91, 0.14); --reward: rgba(169, 189, 90, 0.14);
  --hero-from: #4a2a1a; --hero-mid: #7a3e1e; --hero-to: #b0572a; --hero-ink: #fff1d6;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--page); color: var(--ink); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
.wrap { max-width: 1040px; margin: 0 auto; padding: 20px 16px 48px; }
.hero { position: relative; overflow: hidden; margin-bottom: 22px; padding: 22px 24px 20px; border-radius: 16px; color: var(--hero-ink);
  background: radial-gradient(circle at 92% 118%, rgba(255, 244, 214, 0.55) 0, rgba(255, 244, 214, 0) 46%),
    linear-gradient(118deg, var(--hero-from) 0%, var(--hero-mid) 48%, var(--hero-to) 100%);
  box-shadow: 0 6px 22px var(--shadow); }
.hero .eyebrow { margin: 0 0 4px; font-size: 0.78rem; letter-spacing: 0.06em; text-transform: uppercase; color: inherit; opacity: 0.8; }
.hero h1 { margin: 0; font-size: 1.6rem; font-weight: 650; line-height: 1.25; }
.hero .meta { margin: 8px 0 0; font-size: 0.9rem; opacity: 0.88; }
h2 { margin: 0 0 4px; font-size: 1.15rem; font-weight: 650; color: var(--ink); display: flex; align-items: center; gap: 8px; }
h2::before { content: ""; width: 10px; height: 10px; border-radius: 50%; flex: none; background: radial-gradient(circle at 35% 35%, var(--honey), var(--sun-deep)); }
h3 { margin: 18px 0 6px; font-size: 0.95rem; font-weight: 650; color: var(--ink-2); }
.sub { margin: 0; color: var(--ink-2); }
.small { font-size: 0.85rem; color: var(--ink-2); }
section { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 20px; margin-bottom: 20px;
  box-shadow: 0 1px 0 var(--border), 0 8px 20px -14px var(--shadow); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin: 16px 0 20px; }
.tile { border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: linear-gradient(160deg, var(--surface), var(--chip)); }
.tile .label { display: block; font-size: 0.8rem; color: var(--ink-2); }
.tile .value { display: block; margin-top: 2px; font-size: 1.35rem; font-weight: 650; }
.tile .note { display: block; margin-top: 2px; font-size: 0.82rem; color: var(--ink-2); }
.callout { border-left: 3px solid var(--sun-deep); padding: 8px 12px; margin-top: 16px; color: var(--ink-2); font-size: 0.9rem; background: var(--chip); border-radius: 0 8px 8px 0; }
.scale { display: grid; grid-template-columns: 80px minmax(0, 1fr); row-gap: 6px; align-items: center; }
.scale .name { font-size: 0.85rem; color: var(--ink-2); }
.track { position: relative; height: 26px; }
.track .line { position: absolute; left: 0; right: 0; top: 50%; height: 2px; border-radius: 1px; background: linear-gradient(90deg, var(--ember), var(--sun), var(--olive)); opacity: 0.55; }
.track .tick { position: absolute; top: 50%; width: 1px; height: 9px; margin-top: -4px; background: var(--axis); }
.track .dot { position: absolute; top: 50%; width: 14px; height: 14px; margin: -7px 0 0 -7px; border-radius: 50%; box-shadow: 0 0 0 2px var(--surface); }
.scale-labels { position: relative; height: 18px; font-size: 0.75rem; color: var(--muted); }
.scale-labels span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.scale-labels span:first-child { transform: none; }
.scale-labels span:last-child { transform: translateX(-100%); }
.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin: 14px 0 10px; }
.tabs { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.tabs button { font: inherit; font-size: 0.85rem; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--border); background: transparent; color: var(--ink-2); cursor: pointer; }
.tabs button:hover { background: var(--chip); }
.tabs button[aria-pressed="true"] { background: linear-gradient(120deg, var(--honey), var(--sun)); border-color: transparent; color: #3a2616; font-weight: 650; }
:root[data-theme="dark"] .tabs button[aria-pressed="true"] { color: #1b1210; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) .tabs button[aria-pressed="true"] { color: #1b1210; } }
.tabs button:focus-visible, .chart:focus-visible, summary:focus-visible, label:focus-within { outline: 2px solid var(--focus); outline-offset: 2px; }
.toggle { font-size: 0.85rem; color: var(--ink-2); display: inline-flex; align-items: center; gap: 6px; cursor: pointer; accent-color: var(--sun-deep); }
.legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 0.8rem; color: var(--ink-2); margin-bottom: 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.key-up { width: 9px; height: 14px; background: var(--candle-up); border: 1px solid var(--candle-up-edge); border-radius: 1px; }
.key-down { width: 9px; height: 14px; background: var(--candle-down); border-radius: 1px; }
.key-line { width: 16px; height: 2px; border-radius: 1px; }
.key-band { width: 16px; height: 10px; border-radius: 2px; background: var(--band); border: 1px solid var(--sun-deep); }
.chart-box { position: relative; }
.chart { display: block; width: 100%; height: 360px; touch-action: pan-y; }
.chart text { font: 11px system-ui, -apple-system, "Segoe UI", sans-serif; fill: var(--muted); font-variant-numeric: tabular-nums; }
.chart .elabel { fill: var(--ink-2); }
.chart .elabel.strong { fill: var(--ink); font-weight: 650; }
.chart .mk { fill: #fff; font-weight: 700; font-size: 10px; text-anchor: middle; }
.tip { position: absolute; pointer-events: none; min-width: 150px; padding: 8px 10px; border-radius: 10px; background: var(--surface); border: 1px solid var(--border); box-shadow: 0 6px 18px var(--shadow); font-size: 0.8rem; color: var(--ink-2); font-variant-numeric: tabular-nums; z-index: 2; }
.tip .when { color: var(--muted); margin-bottom: 4px; }
.tip .big { color: var(--ink); font-weight: 650; font-size: 0.95rem; }
.tip .row { display: flex; align-items: center; gap: 6px; justify-content: space-between; }
.tip .row b { color: var(--ink); font-weight: 650; }
.tip .row i { display: inline-block; width: 12px; height: 2px; border-radius: 1px; margin-right: 4px; vertical-align: middle; }
.tbl { overflow-x: auto; margin-top: 12px; }
table { border-collapse: collapse; width: 100%; min-width: 560px; font-size: 0.88rem; }
th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { font-weight: 550; color: var(--ink-2); font-size: 0.8rem; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
td .s { display: block; color: var(--muted); font-size: 0.78rem; font-variant-numeric: tabular-nums; }
tfoot td { border-bottom: 0; font-weight: 650; }
.contrib { display: flex; align-items: center; gap: 8px; justify-content: flex-end; }
.cbar { position: relative; width: 90px; height: 10px; }
.cbar .zero { position: absolute; left: 50%; top: -2px; bottom: -2px; width: 1px; background: var(--axis); }
.cbar .fill { position: absolute; top: 0; height: 10px; background: var(--bar); }
.cbar .fill.pos { left: 50%; border-radius: 0 4px 4px 0; }
.cbar .fill.neg { right: 50%; border-radius: 4px 0 0 4px; background: var(--ember); }
details { margin-top: 14px; }
summary { cursor: pointer; color: var(--ink-2); font-size: 0.88rem; }
.thesis { margin: 10px 0 0; padding: 12px 14px; border-radius: 10px; background: var(--chip); color: var(--ink); white-space: pre-wrap; }
.empty { color: var(--ink-2); font-size: 0.9rem; margin: 12px 0 0; }
footer { font-size: 0.8rem; color: var(--muted); }
footer p { margin: 4px 0; }

/* Direcciones y fuerza: siempre con texto y flecha, el color solo refuerza */
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 0.84rem; font-weight: 600; white-space: nowrap; border: 1px solid transparent; }
.chip.long { background: rgba(102, 118, 31, 0.15); color: var(--olive); border-color: rgba(102, 118, 31, 0.35); }
.chip.short { background: rgba(179, 51, 31, 0.12); color: var(--crimson); border-color: rgba(179, 51, 31, 0.35); }
.chip.neutral { background: var(--chip); color: var(--ink-2); border-color: var(--border); }
.chip.none { background: transparent; color: var(--muted); border-color: var(--border); border-style: dashed; font-weight: 500; }
.chip small { font-weight: 500; opacity: 0.85; font-size: 0.78rem; }
.pips { display: inline-flex; gap: 2px; margin-left: 2px; }
.pips i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; opacity: 0.25; }
.pips i.on { opacity: 1; }
.chips { display: flex; flex-wrap: wrap; gap: 6px 8px; }
.layer-name { font-weight: 650; }
.layer-name small { display: block; font-weight: 400; color: var(--muted); font-size: 0.76rem; }
.same-note { color: var(--ink-2); font-size: 0.84rem; margin-top: 6px; }

/* P0: lo que leyó el sistema contra lo que escribiste */
.reads { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin: 12px 0 10px; }
.read { border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: var(--surface); }
.read h4 { margin: 0 0 6px; font-size: 0.78rem; letter-spacing: 0.05em; text-transform: uppercase; color: var(--muted); font-weight: 650; }
.read .big { font-size: 1.05rem; font-weight: 650; }
.read .line { font-size: 0.86rem; color: var(--ink-2); margin-top: 3px; font-variant-numeric: tabular-nums; }
.agree { display: inline-block; margin-top: 6px; padding: 2px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600; }
.agree.yes { background: rgba(102, 118, 31, 0.15); color: var(--olive); }
.agree.no { background: rgba(179, 51, 31, 0.12); color: var(--crimson); }
.agree.na { background: var(--chip); color: var(--ink-2); }

/* Trades hipotéticos */
.trade { border: 1px solid var(--border); border-radius: 14px; padding: 16px; margin-top: 16px; background: linear-gradient(180deg, var(--surface), var(--page)); }
.trade-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 6px 16px; }
.trade-head h3 { margin: 0; font-size: 1.05rem; color: var(--ink); }
.badge { display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 650; background: var(--chip); color: var(--ink-2); }
.badge.win { background: rgba(102, 118, 31, 0.16); color: var(--olive); }
.badge.loss { background: rgba(179, 51, 31, 0.13); color: var(--crimson); }
.badge.flat { background: rgba(227, 154, 11, 0.18); color: var(--ember); }
.rbig { font-size: 1.5rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.kv { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px 14px; margin: 12px 0; }
.kv div span { display: block; font-size: 0.76rem; color: var(--muted); }
.kv div b { font-weight: 650; font-variant-numeric: tabular-nums; }
.kv div b.sw { padding-left: 8px; border-left: 3px solid var(--axis); }
.figs { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; margin-top: 14px; }
.fig { margin: 0; border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: var(--chip); }
.fig img { display: block; width: 100%; height: auto; }
.fig figcaption { padding: 8px 12px; font-size: 0.8rem; color: var(--ink-2); }
@media print {
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  .wrap { max-width: none; padding: 0; }
  section, .trade, .read, .fig { break-inside: avoid; }
  .tip { display: none; }
}
@media (max-width: 560px) { .hero h1 { font-size: 1.3rem; } section { padding: 16px; } .chart { height: 300px; } .hero { padding: 18px 16px; } }
</style>
</head>
<body>
<div class="wrap">
  <header class="hero">
    <p class="eyebrow">Vista P2 y P0 · Ctrl+J desde el detalle del análisis</p>
    <h1 id="title"></h1>
    <p class="meta" id="meta"></p>
  </header>
  <section aria-labelledby="t-resumen">
    <h2 id="t-resumen">P2: la tendencia de fondo</h2>
    <p class="sub" id="resumen-frase"></p>
    <div class="tiles" id="tiles"></div>
    <div class="scale" id="scale" aria-label="Tu P2 y el P2 sistemático en la escala de −2 a +2"></div>
  </section>
  <section aria-labelledby="t-p0">
    <h2 id="t-p0">P0: el próximo movimiento</h2>
    <p class="sub" id="p0-frase"></p>
    <div class="tiles" id="p0-tiles"></div>
    <div class="tbl" id="p0-tbl-wrap"><table id="tbl-p0"></table></div>
    <div id="p0-fib" hidden>
      <h3>Los rangos de Fibonacci por temporalidad</h3>
      <p class="sub small">El tramo A → B que leyó el sistema en cada temporalidad, con los niveles 0, 0.382, 0.5, 0.618 y 1 (0 es B, el final del impulso; 1 es A, su inicio), junto a lo que escribiste en la tesis del P0.</p>
      <div class="controls">
        <div class="tabs" id="p0-fib-tabs" role="group" aria-label="Temporalidad del P0"></div>
        <label class="toggle" id="p0-after-label"><input type="checkbox" id="p0-after"> Mostrar lo que pasó después</label>
      </div>
      <div class="reads" id="p0-reads"></div>
      <div class="legend" id="p0-fib-legend"></div>
      <div class="chart-box" id="p0-fib-box"></div>
      <details>
        <summary>Tu tesis del P0</summary>
        <p class="thesis" id="p0-thesis"></p>
      </details>
    </div>
    <p class="callout" id="p0-note"></p>
  </section>
  <section aria-labelledby="t-p1" id="sec-p1" hidden>
    <h2 id="t-p1">P1: las imágenes del análisis</h2>
    <p class="sub small">Las mismas imágenes que se abren con Ctrl+F en el detalle: el fractal normal y el invertido que cargaste en el P1.</p>
    <div class="figs" id="p1-figs"></div>
  </section>
  <section aria-labelledby="t-velas">
    <h2 id="t-velas">Las velas que vio el modelo</h2>
    <p class="sub small" id="velas-sub"></p>
    <div id="chart-area">
      <div class="controls">
        <div class="tabs" id="tabs" role="group" aria-label="Temporalidad"></div>
        <label class="toggle" id="after-label"><input type="checkbox" id="after"> Mostrar lo que pasó después</label>
      </div>
      <div class="legend">
        <span><i class="key-up"></i>Vela alcista</span>
        <span><i class="key-down"></i>Vela bajista</span>
        <span><i class="key-line" style="background: var(--ema20)"></i>EMA 20</span>
        <span><i class="key-line" style="background: var(--ema100)"></i>EMA 100</span>
        <span><i class="key-line" style="background: var(--ema200)"></i>EMA 200</span>
        <span><i class="key-line" style="background: var(--ema200); height: 0; border-top: 2px dashed var(--ema200)"></i>Precio de validación</span>
        <span><i class="key-line" style="background: var(--ema100); height: 0; border-top: 2px dashed var(--ema100)"></i>Precio de invalidación</span>
      </div>
      <div class="chart-box" id="chart-box">
        <svg class="chart" id="chart" tabindex="0" role="img"></svg>
        <div class="tip" id="tip" hidden></div>
      </div>
      <details>
        <summary>Ver las últimas velas en tabla</summary>
        <div class="tbl"><table id="tbl-velas"></table></div>
      </details>
    </div>
  </section>
  <div id="model-sections"></div>
  <section aria-labelledby="t-lectura">
    <h2 id="t-lectura">Bias final: manual contra sistemático</h2>
    <p class="sub small">La dirección y la fuerza de cada capa, cargada por ti o calculada por el sistema. El bias sistemático usa el P0 y el P2 del sistema; P1, P3 y P4 quedan como los cargaste.</p>
    <div class="tbl"><table id="tbl-layers"></table></div>
    <h3>Con esas capas, el edge</h3>
    <p class="sub small">El edge con tus cinco capas contra el edge con el P0 y el P2 sistemáticos, y qué habría pasado con cada uno.</p>
    <div class="tbl"><table id="tbl-cmp"></table></div>
    <p class="callout" id="cmp-note"></p>
    <details>
      <summary>Lo que escribiste en el P2</summary>
      <p class="thesis" id="thesis"></p>
    </details>
  </section>
  <section aria-labelledby="t-trades" id="sec-trades">
    <h2 id="t-trades">Trade hipotético en velas de 15M</h2>
    <p class="sub" id="trades-sub"></p>
    <div class="controls" id="trades-controls"><div class="tabs" id="trades-tabs" role="group" aria-label="Dirección de la orden"></div></div>
    <div id="trades-body"></div>
  </section>
  <footer>
    <p id="generated"></p>
    <p>El P0 sistemático aparece solo con el análisis resuelto, para no influir en lo que miden H1, H2 y H3.</p>
    <p>Los trades hipotéticos no son órdenes: se simulan con las velas del banco, sin costos ni deslizamiento, con las reglas de la spec 003.</p>
  </footer>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  "use strict";
  const D = JSON.parse(document.getElementById("data").textContent);
  const A = D.analysis, OP = D.operator, WORDS = D.scale_words;
  const fmt1 = new Intl.NumberFormat("es-GT", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const fmt0 = new Intl.NumberFormat("es-GT", { maximumFractionDigits: 0 });
  const fmt2s = x => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(2);
  const signed = v => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v);
  const TZ = "America/Guatemala";
  const fmtDate = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, day: "numeric", month: "short", hour: "2-digit",
    minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const fmtDay = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, day: "numeric", month: "short", year: "2-digit" }).format(new Date(t));
  const fmtLong = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, weekday: "long", day: "numeric", month: "long",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const fmtTime = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const word = v => WORDS[String(v)];
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function svg(tag, attrs) { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; }

  /* Encabezado */
  document.getElementById("title").textContent = (A.asset || "") + " · " + fmtLong(A.anchor_ms);
  const thesisTxt = A.thesis_dir > 0 ? "tesis Long" : A.thesis_dir < 0 ? "tesis Short" : "sin niveles";
  document.getElementById("meta").textContent = "Análisis " + A.id8 + " · " + thesisTxt + (A.is_backdated ? " · retroactivo" : "") +
    " · " + D.result.title.toLowerCase() + (D.result.note ? " (" + D.result.note + ")" : "");
  document.getElementById("generated").textContent = "Generado por blast_master el " + D.generated_at + ". Tiene datos de tu journal: no se comparte ni se sube a git.";

  /* Resumen */
  const ok = D.models.filter(m => m.status === "ok");
  const opTxt = OP.direction ? (OP.direction === "Long" ? "Alcista" : OP.direction === "Short" ? "Bajista" : "Neutral") +
    (OP.strength ? " · " + ({ Strong: "fuerte", Mid: "media", Weak: "débil" }[OP.strength] || OP.strength) : "") : "Sin cargar";
  const frase = document.getElementById("resumen-frase");
  if (!ok.length) frase.textContent = "Ningún modelo sistemático da valor para este análisis.";
  else {
    const m = ok[0];
    frase.textContent = Math.sign(m.rescaled) === Math.sign(OP.value) && OP.direction
      ? "Tu P2 y el P2 sistemático (" + m.name + ") coinciden en la dirección: " + word(m.rescaled) + "."
      : "Tu P2 dice " + word(OP.value) + " y el P2 sistemático (" + m.name + ") dice " + word(m.rescaled) + ".";
  }
  const tiles = [["Tu P2", opTxt, OP.direction ? signed(OP.value) + " en la escala del edge" : "la capa P2 no está cargada"]];
  for (const m of D.models) {
    if (m.status === "ok") tiles.push(["P2 sistemático (" + m.name + ")", signed(m.rescaled) + " · " + word(m.rescaled),
      "suma de las temporalidades: " + fmt2s(m.raw) + " · " + m.source]);
    else tiles.push(["P2 sistemático (" + m.name + ")", "No opina", m.text]);
  }
  tiles.push(["Resultado del análisis", D.result.title, D.result.note]);
  const tileHost = document.getElementById("tiles");
  for (const t of tiles) { const d = el("div", "tile"); d.appendChild(el("span", "label", t[0])); d.appendChild(el("span", "value", t[1])); d.appendChild(el("span", "note", t[2])); tileHost.appendChild(d); }
  const pos = v => ((v + 2) / 4) * 100;
  const scale = document.getElementById("scale");
  function track(name, value, color) {
    scale.appendChild(el("span", "name", name));
    const host = el("div", "track"); host.appendChild(el("i", "line"));
    for (let v = -2; v <= 2; v++) { const k = el("i", "tick"); k.style.left = pos(v) + "%"; host.appendChild(k); }
    const dot = el("i", "dot"); dot.style.left = pos(value) + "%"; dot.style.background = color; dot.title = signed(value) + " · " + word(value);
    host.appendChild(dot); scale.appendChild(host);
  }
  if (OP.direction) track("Tu P2", OP.value, "var(--ink-2)");
  ok.forEach(m => track(m.name, m.rescaled, "var(--bar)"));
  scale.appendChild(el("span"));
  const sl = el("div", "scale-labels");
  [-2, -1, 0, 1, 2].forEach(v => { const s = el("span", null, signed(v)); s.style.left = pos(v) + "%"; sl.appendChild(s); });
  scale.appendChild(sl);

  /* Tablas de cada modelo (si dos dan lo mismo, una sola) */
  const hostModels = document.getElementById("model-sections");
  const groups = [];
  for (const m of ok) {
    const key = JSON.stringify([m.rescaled, m.rows]);
    const g = groups.find(x => x.key === key);
    if (g) g.names.push(m.name); else groups.push({ key: key, names: [m.name], m: m });
  }
  const biasWord = b => (b > 0 ? "Alcista" : b < 0 ? "Bajista" : "Sin sesgo");
  for (const g of groups) {
    const m = g.m, sec = el("section");
    sec.appendChild(el("h2", null, g.names.length > 1 ? "Cómo llegan " + g.names.join(" y ") + " a su valor (dan lo mismo)" : "Cómo llega " + m.name + " a su valor"));
    sec.appendChild(el("p", "sub small", "En cada temporalidad: las medias tienen que estar en orden (precio, EMA 20, EMA 100, EMA 200), los DI tienen que confirmar la dirección, y el ADX dice cuánta fuerza tiene. El aporte es peso × sesgo × fuerza."));
    const wrap = el("div", "tbl"), t = el("table"), head = el("thead"), hr = el("tr");
    [["Temporalidad"], ["Peso", 1], ["Medias"], ["DI"], ["ADX → fuerza", 1], ["Sesgo"], ["Aporte", 1]].forEach(h => hr.appendChild(el("th", h[1] ? "n" : null, h[0])));
    head.appendChild(hr);
    const body = el("tbody"), maxW = Math.max.apply(null, m.rows.map(r => r.weight));
    for (const r of m.rows) {
      const tr = el("tr");
      tr.appendChild(el("td", null, r.tf));
      tr.appendChild(el("td", "n", fmt0.format(r.weight * 100) + "%"));
      const med = el("td", null, r.ema_bias > 0 ? "En orden alcista" : r.ema_bias < 0 ? "En orden bajista" : r.ema_bias === 0 ? "Mezcladas" : "—");
      if (r.price != null) med.appendChild(el("span", "s", [r.price, r.ema20, r.ema100, r.ema200].map(v => fmt0.format(v)).join(" · ")));
      tr.appendChild(med);
      const diTxt = r.ema_bias === 0 ? "No se mira" : r.bias === 0 ? "No confirma" : "Confirma";
      const di = el("td", null, diTxt);
      if (r.plus_di != null) di.appendChild(el("span", "s", "+DI " + fmt1.format(r.plus_di) + " · −DI " + fmt1.format(r.minus_di)));
      tr.appendChild(di);
      tr.appendChild(el("td", "n", r.adx == null ? "—" : fmt1.format(r.adx) + " → ×" + r.force));
      tr.appendChild(el("td", null, biasWord(r.bias)));
      const c = el("td", "n"), cw = el("div", "contrib"), bar = el("div", "cbar");
      bar.appendChild(el("i", "zero"));
      if (r.contribution) { const f = el("i", "fill " + (r.contribution > 0 ? "pos" : "neg")); f.style.width = (Math.abs(r.contribution) / maxW) * 50 + "%"; bar.appendChild(f); }
      cw.appendChild(bar); cw.appendChild(el("span", null, r.contribution ? fmt2s(r.contribution) : "0")); c.appendChild(cw); tr.appendChild(c);
      body.appendChild(tr);
    }
    const foot = el("tfoot"), fr = el("tr");
    const ftd = el("td", null, "Suma " + fmt2s(m.raw) + " → × 2 = " + fmt2s(m.raw * 2) + " → se redondea a " + signed(m.rescaled) + " (" + word(m.rescaled) + ")");
    ftd.colSpan = 7; ftd.style.textAlign = "right"; fr.appendChild(ftd); foot.appendChild(fr);
    t.append(head, body, foot); wrap.appendChild(t); sec.appendChild(wrap);
    hostModels.appendChild(sec);
  }
  document.getElementById("thesis").textContent = OP.thesis || "Sin texto.";

  /* Bias final: manual contra sistemático */
  (function () {
    const C = D.comparison, t = document.getElementById("tbl-cmp"), note = document.getElementById("cmp-note");
    const cols = [C.manual].concat(C.systematic ? [C.systematic] : []);
    const hd = el("thead"), h = el("tr");
    h.appendChild(el("th", null, ""));
    cols.forEach(c => h.appendChild(el("th", null, c.label)));
    hd.appendChild(h);
    const bd = el("tbody");
    const row = (name, f) => { const tr = el("tr"); tr.appendChild(el("td", null, name)); cols.forEach(c => tr.appendChild(f(c))); bd.appendChild(tr); };
    row("Capas", c => el("td", null, c.note));
    row("Índice del edge", c => el("td", null, fmt2s(c.score)));
    row("Bias final", c => { const td = el("td"); td.appendChild(el("b", null, c.bias)); return td; });
    row("Resultado", c => { const td = el("td", null, c.verdict === "hit" ? "✓ " + c.text : c.verdict === "miss" ? "✗ " + c.text : c.text); return td; });
    t.replaceChildren(hd, bd);
    note.textContent = C.reason || "Acierta si el bias apunta al lado que tocó primero (objetivo o invalidación); Choppy no opina; si no tocó nada en 48 h, un bias direccional falla.";
  })();

  /* P0: el del operador siempre; el sistemático solo con el análisis resuelto */
  const P0 = D.p0, OP0 = D.operator_p0;
  const STR = { Strong: "fuerte", Mid: "media", Weak: "débil" };
  const dirTxt = (d, s) => d > 0 ? "Long" + (s ? " · " + (STR[s] || s) : "") : d < 0 ? "Short" + (s ? " · " + (STR[s] || s) : "") : "No opina";
  const op0Dir = OP0.direction === "Long" ? 1 : OP0.direction === "Short" ? -1 : 0;
  const p0Tiles = [["Tu P0", OP0.direction ? (op0Dir ? dirTxt(op0Dir, OP0.strength) : "Neutral") : "Sin cargar", OP0.direction ? "lo que cargaste" : "la capa P0 no está cargada"]];
  const p0Frase = document.getElementById("p0-frase"), p0Note = document.getElementById("p0-note");
  if (P0.hidden) {
    p0Frase.textContent = "El P0 sistemático se muestra cuando el análisis se resuelva: cuando toque un nivel o pasen 48 horas" +
      (P0.hours_left != null ? " (faltan " + Math.ceil(P0.hours_left) + " h)." : ".");
    p0Tiles.push(["P0 sistemático (O2-v1.0)", "Oculto por ahora", "se ve con el análisis resuelto"]);
    document.getElementById("p0-tbl-wrap").hidden = true;
    p0Note.textContent = "Así no influye en tus próximas lecturas mientras se miden H1, H2 y H3.";
  } else if (P0.status !== "ok") {
    p0Frase.textContent = "El P0 sistemático no se pudo calcular para este análisis.";
    p0Tiles.push(["P0 sistemático (" + P0.model + ")", "No disponible", P0.text]);
    document.getElementById("p0-tbl-wrap").hidden = true;
    p0Note.hidden = true;
  } else {
    p0Frase.textContent = P0.direction === 0 ? "El P0 sistemático no opina en este análisis."
      : op0Dir === P0.direction ? "Tu P0 y el P0 sistemático coinciden en la dirección: " + dirTxt(P0.direction) + "."
      : "Tu P0 y el P0 sistemático leen distinto.";
    p0Tiles.push(["P0 sistemático (" + P0.model + ")", dirTxt(P0.direction, P0.strength), P0.source]);
    const t = document.getElementById("tbl-p0"), hd = el("thead"), h = el("tr");
    [["Temporalidad"], ["Estructura"], ["Lo que pasó en el tramo"], ["Tramo A → B", 1], ["Puntaje", 1]].forEach(x => h.appendChild(el("th", x[1] ? "n" : null, x[0])));
    hd.appendChild(h);
    const bd = el("tbody");
    for (const r of P0.rows) {
      const tr = el("tr");
      tr.appendChild(el("td", null, r.tf));
      tr.appendChild(el("td", null, r.state));
      tr.appendChild(el("td", null, r.situation));
      tr.appendChild(el("td", "n", r.leg ? fmt1.format(r.leg[0]) + " → " + fmt1.format(r.leg[1]) : "—"));
      tr.appendChild(el("td", "n", r.score == null ? "—" : signed(r.score)));
      bd.appendChild(tr);
    }
    t.replaceChildren(hd, bd);
    p0Note.textContent = "Se combina de la temporalidad más chica a la más grande: manda la primera con dirección; si las mayores la contradicen más de lo que la apoyan, no opina. Fuerza: fuerte si todas las mayores coinciden, media si algunas, débil si ninguna.";
  }
  const p0Host = document.getElementById("p0-tiles");
  for (const t of p0Tiles) { const d = el("div", "tile"); d.appendChild(el("span", "label", t[0])); d.appendChild(el("span", "value", t[1])); d.appendChild(el("span", "note", t[2])); p0Host.appendChild(d); }

  /* ---------- Gráficos de velas con capas: el P0 con Fibonacci y los trades hipotéticos en 15M ---------- */
  const fmtP = new Intl.NumberFormat("es-GT", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const fmtR = v => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(2) + " R";
  const STRW = { Strong: "fuerte", Mid: "media", Weak: "débil" };
  const PIPS = { Strong: 3, Mid: 2, Weak: 1 };

  /* Velas con capas. `cfg.build(ctx)` devuelve lo que se dibuja encima: bands, hlines, vlines, segments, markers. */
  function candleChart(box, cfg0) {
    let cfg = cfg0, view = null, hover = null, cross = null;
    const s = svg("svg", { class: "chart", tabindex: "0", role: "img" });
    const tipEl = el("div", "tip"); tipEl.hidden = true;
    box.replaceChildren(s, tipEl);
    const idxOf = (bars, ms, last) => {
      let lo = 0, hi = last, ans = -1;
      while (lo <= hi) { const mid = (lo + hi) >> 1; if (bars[mid][0] <= ms) { ans = mid; lo = mid + 1; } else hi = mid - 1; }
      return ans;
    };
    function draw() {
      const bars = cfg.bars, last = cfg.last(), H = cfg.height || 360;
      s.style.height = H + "px";
      const W = Math.max(300, box.clientWidth);
      const m = { l: 62, r: Math.min(cfg.right || 150, Math.max(104, W * 0.3)), t: 18, b: 28 }, pw = W - m.l - m.r, ph = H - m.t - m.b;
      const n = last + 1, step = pw / n;
      let lo = Infinity, hi = -Infinity;
      for (let i = 0; i <= last; i++) { lo = Math.min(lo, bars[i][3]); hi = Math.max(hi, bars[i][2]); }
      (cfg.fit || []).forEach(v => { lo = Math.min(lo, v); hi = Math.max(hi, v); });
      const pad = (hi - lo) * 0.07 || 1; lo -= pad; hi += pad;
      const X = k => m.l + step * (k + 0.5), Y = v => m.t + (hi - v) / (hi - lo) * ph;
      const kOf = ms => idxOf(bars, ms, last);
      const xOf = ms => { const k = kOf(ms); return k < 0 ? m.l : X(k); };
      const L = cfg.build({ lo: lo, hi: hi, last: last, kOf: kOf }) || {};
      view = { X: X, step: step, last: last, W: W, m: m };
      s.setAttribute("viewBox", "0 0 " + W + " " + H);
      s.setAttribute("aria-label", cfg.aria || "Velas");
      const g = [], labels = [];
      for (const v of niceTicks(lo, hi, 5)) {
        g.push(svg("line", { x1: m.l, x2: m.l + pw, y1: Y(v), y2: Y(v), stroke: "var(--grid)", "stroke-width": 1 }));
        const t = svg("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = fmtP.format(v); g.push(t);
      }
      g.push(svg("line", { x1: m.l, x2: m.l + pw, y1: m.t + ph, y2: m.t + ph, stroke: "var(--axis)", "stroke-width": 1 }));
      if (L.shadeFrom != null) {
        const k = kOf(L.shadeFrom);
        if (k >= 0 && k <= last) {
          const x0 = X(k) - step / 2;
          g.push(svg("rect", { x: x0, y: m.t, width: m.l + pw - x0, height: ph, fill: "var(--future)" }));
          const t = svg("text", { x: x0 + 6, y: m.t + 12 }); t.textContent = "Después"; g.push(t);
        }
      }
      for (const b of L.bands || []) {
        const x1 = b.from != null ? xOf(b.from) : m.l, x2 = b.to != null ? Math.min(m.l + pw, xOf(b.to) + step / 2) : m.l + pw;
        const y1 = Y(Math.max(b.v1, b.v2)), y2 = Y(Math.min(b.v1, b.v2));
        if (x2 > x1) g.push(svg("rect", { x: x1, y: y1, width: x2 - x1, height: Math.max(1, y2 - y1), fill: b.fill }));
      }
      const every = Math.ceil(n / Math.max(1, Math.min(5, Math.floor(pw / 130))));
      for (let k = 0; k < n; k += every) {
        const t = svg("text", { x: k === 0 ? m.l : X(k), y: H - 8, "text-anchor": k === 0 ? "start" : "middle" });
        t.textContent = cfg.minutes >= 1440 ? fmtDay(bars[k][0]) : fmtDate(bars[k][0]); g.push(t);
      }
      const bw = Math.max(1, Math.min(10, step * 0.62));
      for (let k = 0; k < n; k++) {
        const b = bars[k], x = X(k), upBar = b[4] >= b[1];
        const grp = svg("g", cfg.dimFrom != null && b[0] >= cfg.dimFrom ? { opacity: 0.5 } : {});
        grp.appendChild(svg("line", { x1: x, x2: x, y1: Y(b[2]), y2: Y(b[3]), stroke: "var(--wick)", "stroke-width": 1 }));
        grp.appendChild(svg("rect", { x: x - bw / 2, y: Y(Math.max(b[1], b[4])), width: bw, height: Math.max(1, Math.abs(Y(b[1]) - Y(b[4]))),
          rx: Math.min(1.5, bw / 4), fill: upBar ? "var(--candle-up)" : "var(--candle-down)", stroke: upBar ? "var(--candle-up-edge)" : "none", "stroke-width": upBar ? 1 : 0 }));
        g.push(grp);
      }
      for (const sg of L.segments || []) {
        g.push(svg("line", { x1: xOf(sg.ms1), y1: Y(sg.v1), x2: xOf(sg.ms2), y2: Y(sg.v2), stroke: sg.color, "stroke-width": sg.width || 2,
          "stroke-linecap": "round", "stroke-dasharray": sg.dash || "none" }));
      }
      const notes = [];
      for (const h of L.hlines || []) {
        if (h.v < lo || h.v > hi) { if (h.optional) notes.push(h); continue; }
        const x1 = h.from != null ? xOf(h.from) : m.l;
        g.push(svg("line", { x1: x1, x2: m.l + pw, y1: Y(h.v), y2: Y(h.v), stroke: h.color, "stroke-width": h.width || 1.5, "stroke-dasharray": h.dash || "none" }));
        if (h.label) labels.push({ y: Y(h.v), text: h.label, strong: !!h.strong, color: h.color });
      }
      notes.forEach((h, i) => {
        const up = h.v > hi, t = svg("text", { x: m.l + pw + 8, y: up ? m.t + 10 + i * 13 : m.t + ph - 4 - i * 13, class: "elabel" });
        t.textContent = (up ? "▲ " : "▼ ") + h.label; g.push(t);
      });
      for (const v of L.vlines || []) {
        let x;
        if (v.atRight) x = X(last) + step / 2;
        else { const k = kOf(v.ms); if (k < 0 || k > last) continue; x = v.edge ? X(k) - step / 2 : X(k); }
        g.push(svg("line", { x1: x, x2: x, y1: m.t, y2: m.t + ph, stroke: v.color || "var(--axis)", "stroke-width": 1.2, "stroke-dasharray": v.dash || "none" }));
        if (v.label) {
          const t = v.bottom ? svg("text", { x: x + 6, y: m.t + ph - 6 }) : svg("text", { x: x - 6, y: m.t + 12 + (v.row || 0) * 13, "text-anchor": "end" });
          t.textContent = v.label; g.push(t);
        }
      }
      for (const mk of L.markers || []) {
        const k = kOf(mk.ms); if (k < 0 || k > last) continue;
        const x = X(k), y = Y(mk.v), c = mk.color || "var(--ink)";
        if (mk.shape === "tri-up" || mk.shape === "tri-down") {
          const d = mk.shape === "tri-up" ? -1 : 1;
          g.push(svg("polygon", { points: [x, y + d * 7, x - 6, y - d * 5, x + 6, y - d * 5].join(","), fill: c, stroke: "var(--surface)", "stroke-width": 1.2 }));
        } else if (mk.shape === "diamond") {
          g.push(svg("polygon", { points: [x, y - 7, x + 7, y, x, y + 7, x - 7, y].join(","), fill: "var(--surface)", stroke: c, "stroke-width": 2 }));
        } else {
          g.push(svg("circle", { cx: x, cy: y, r: mk.glyph ? 8 : 5, fill: c, stroke: "var(--surface)", "stroke-width": 1.5 }));
          if (mk.glyph) { const t = svg("text", { x: x, y: y + 3.5, class: "mk" }); t.textContent = mk.glyph; g.push(t); }
        }
        if (mk.note) {
          const t = svg("text", { x: x + 11, y: y + (mk.below ? 16 : -9), class: "elabel strong", "text-anchor": x > m.l + pw - 90 ? "end" : "start" });
          if (x > m.l + pw - 90) t.setAttribute("x", x - 11);
          t.textContent = mk.note; g.push(t);
        }
      }
      labels.sort((a, b) => a.y - b.y);
      labels.forEach((l, i) => { if (i && l.y - labels[i - 1].y < 13) l.y = labels[i - 1].y + 13; });
      const over = labels.length ? labels[labels.length - 1].y - (m.t + ph + 6) : 0;
      if (over > 0) labels.forEach(l => { l.y -= over; });
      for (const l of labels) {
        const t = svg("text", { x: m.l + pw + 8, y: l.y + 4, class: "elabel" + (l.strong ? " strong" : "") }); t.textContent = l.text; g.push(t);
      }
      cross = svg("line", { x1: 0, x2: 0, y1: m.t, y2: m.t + ph, stroke: "var(--muted)", "stroke-width": 1, visibility: "hidden" });
      g.push(cross);
      s.replaceChildren.apply(s, g);
      if (hover !== null) showHover(hover);
    }
    function showHover(k) {
      if (!view) return;
      k = Math.max(0, Math.min(view.last, k)); hover = k;
      const b = cfg.bars[k], x = view.X(k);
      cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
      tipEl.replaceChildren();
      tipEl.appendChild(el("div", "when", fmtDate(b[0])));
      tipEl.appendChild(el("div", "big", fmtP.format(b[4]) + " cierre"));
      tipEl.appendChild(el("div", null, "Ap. " + fmtP.format(b[1]) + " · Máx. " + fmtP.format(b[2]) + " · Mín. " + fmtP.format(b[3])));
      tipEl.hidden = false;
      const left = x * (box.clientWidth / view.W), tw = tipEl.offsetWidth;
      tipEl.style.left = (left + 14 + tw > box.clientWidth ? left - tw - 14 : left + 14) + "px"; tipEl.style.top = "12px";
    }
    function hide() { hover = null; tipEl.hidden = true; if (cross) cross.setAttribute("visibility", "hidden"); }
    s.addEventListener("pointermove", e => { if (!view) return; const r = s.getBoundingClientRect(); showHover(Math.floor(((e.clientX - r.left) * (view.W / r.width) - view.m.l) / view.step)); });
    s.addEventListener("pointerleave", hide);
    s.addEventListener("blur", hide);
    s.addEventListener("keydown", e => {
      const start = hover === null ? (view ? view.last : 0) : hover;
      if (e.key === "ArrowLeft") { showHover(start - 1); e.preventDefault(); }
      if (e.key === "ArrowRight") { showHover(start + 1); e.preventDefault(); }
    });
    const ro = window.ResizeObserver ? new ResizeObserver(() => draw()) : null;
    if (ro) ro.observe(box); else window.addEventListener("resize", draw);
    draw();
    return { set: next => { cfg = next; hover = null; hide(); draw(); }, redraw: draw, dispose: () => { if (ro) ro.disconnect(); else window.removeEventListener("resize", draw); } };
  }

  /* Direcciones y fuerza como chips: texto y flecha, el color solo refuerza */
  function dirChip(cell, prefix) {
    const none = !cell || !cell.direction;
    const cls = none ? "none" : cell.direction === "Long" ? "long" : cell.direction === "Short" ? "short" : "neutral";
    const c = el("span", "chip " + cls);
    if (prefix) c.appendChild(el("small", null, prefix));
    c.appendChild(document.createTextNode(none ? "Sin cargar" : (cls === "long" ? "▲ Long" : cls === "short" ? "▼ Short" : "● Neutral")));
    if (!none && cell.strength) {
      c.appendChild(el("small", null, STRW[cell.strength] || cell.strength));
      const pips = el("span", "pips"); pips.setAttribute("aria-hidden", "true");
      for (let i = 0; i < 3; i++) pips.appendChild(el("i", i < (PIPS[cell.strength] || 0) ? "on" : ""));
      c.appendChild(pips);
    }
    return c;
  }

  /* Bias final: la dirección y la fuerza de cada capa */
  (function () {
    const t = document.getElementById("tbl-layers"), hd = el("thead"), h = el("tr");
    ["Capa", "Tu lectura (manual)", "Sistemático"].forEach(x => h.appendChild(el("th", null, x)));
    hd.appendChild(h);
    const bd = el("tbody"), SUBS = { P0: "el próximo movimiento", P2: "la tendencia de fondo" };
    for (const r of D.comparison.layer_rows) {
      const tr = el("tr"), name = el("td", "layer-name", r.name);
      if (SUBS[r.name]) name.appendChild(el("small", null, SUBS[r.name]));
      tr.appendChild(name);
      if (r.shared) {
        name.appendChild(el("small", null, "iguales en ambos"));
        const td = el("td"), row = el("div", "chips"); td.colSpan = 2;
        r.items.forEach(it => row.appendChild(dirChip(it.cell, it.layer)));
        td.appendChild(row);
        td.appendChild(el("div", "same-note", "El bias sistemático las toma tal como las cargaste."));
        tr.appendChild(td);
      } else {
        const man = el("td"); man.appendChild(dirChip(r.manual)); tr.appendChild(man);
        const sy = el("td");
        if (r.systematic) { const row = el("div", "chips"); row.appendChild(dirChip(r.systematic, r.sys_label)); sy.appendChild(row); }
        else sy.appendChild(el("span", "small", (r.sys_label || "") + ": " + (r.sys_note || "no disponible")));
        tr.appendChild(sy);
      }
      bd.appendChild(tr);
    }
    t.replaceChildren(hd, bd);
  })();

  /* P0: los rangos de Fibonacci por temporalidad */
  const LEVEL_NAME = r => r === 0 ? "0 (B)" : r === 1 ? "1 (A)" : String(r);
  const FIB_COLOR = r => r === 0 ? "var(--ember)" : r === 1 ? "var(--dusk)" : r === 0.5 ? "var(--sun)" : "var(--sun-deep)";
  const OUTCOME_W = { rejection: "rechazo", rupture: "ruptura", pending: "sin resultado todavía" };
  function renderFib() {
    const tfs = P0.rows.map(r => r.tf).filter(tf => P0.fib && P0.fib[tf]);
    const host = document.getElementById("p0-fib");
    if (!tfs.length) return;
    host.hidden = false;
    document.getElementById("p0-thesis").textContent = OP0.thesis || "Sin texto.";
    const tabs = document.getElementById("p0-fib-tabs"), after = document.getElementById("p0-after"), box = document.getElementById("p0-fib-box");
    let cur = tfs[0], chart = null;
    function cfgFor(tf) {
      const f = P0.fib[tf], nb = f.n_before, ev = f.last_event;
      const lv = {}; f.levels.forEach(l => { lv[l.r] = l.price; });
      return {
        bars: f.bars, minutes: f.minutes, height: 380, right: 190, aria: "Velas de " + tf + " con el tramo A a B y sus niveles de Fibonacci.",
        last: () => (after.checked && f.bars.length > nb) ? f.bars.length - 1 : nb - 1,
        dimFrom: f.bars[nb] ? f.bars[nb][0] : null,
        fit: f.levels.map(l => l.price).concat([f.a.price, f.b.price]),
        build: ctx => ({
          shadeFrom: after.checked && f.bars[nb] ? f.bars[nb][0] : null,
          bands: [{ v1: lv[0.382], v2: lv[0.618], from: f.a.ms, fill: "var(--band)" }],
          segments: [{ ms1: f.a.ms, v1: f.a.price, ms2: f.b.ms, v2: f.b.price, color: "var(--ink)", width: 2.2 }],
          hlines: f.levels.map(l => {
            const hit = ev && ev.r === l.r;
            return { v: l.price, from: f.a.ms, color: FIB_COLOR(l.r), width: (l.r === 0 || l.r === 1) ? 1.8 : 1.4, dash: (l.r === 0 || l.r === 1) ? null : "5 4",
              label: LEVEL_NAME(l.r) + " · " + fmtP.format(l.price) + (hit ? " ◀ " + (OUTCOME_W[ev.outcome] || ev.outcome) : ""), strong: !!hit };
          }).concat([
            { v: A.evp, color: "var(--olive)", dash: "6 4", width: 1.4, label: "Validación " + (A.evp == null ? "" : fmtP.format(A.evp)), optional: true },
            { v: A.si, color: "var(--crimson)", dash: "6 4", width: 1.4, label: "Invalidación " + (A.si == null ? "" : fmtP.format(A.si)), optional: true }
          ].filter(h => h.v != null)),
          vlines: ctx.last >= nb && f.bars[nb] ? [{ ms: f.bars[nb][0], edge: true, label: "Análisis · " + fmtTime(A.anchor_ms) }]
            : [{ atRight: true, label: "Análisis · " + fmtTime(A.anchor_ms) }],
          markers: [{ ms: f.a.ms, v: f.a.price, glyph: "A", color: "var(--dusk)" }, { ms: f.b.ms, v: f.b.price, glyph: "B", color: "var(--ember)" }]
        })
      };
    }
    function reads(tf) {
      const f = P0.fib[tf], rd = document.getElementById("p0-reads"), ev = f.last_event;
      const sys = el("div", "read");
      sys.appendChild(el("h4", null, "Lo que leyó el sistema"));
      sys.appendChild(el("div", "big", (f.up ? "Tramo alcista" : "Tramo bajista") + " · A → B"));
      sys.appendChild(el("div", "line", "A " + fmtP.format(f.a.price) + " (" + fmtDate(f.a.ms) + ") → B " + fmtP.format(f.b.price) + " (" + fmtDate(f.b.ms) + ")"));
      sys.appendChild(el("div", "line", "Estructura: " + f.state + " · " + f.situation));
      sys.appendChild(el("div", "line", "Puntaje de la temporalidad: " + (f.score == null ? "—" : signed(f.score)) +
        (ev ? " · último evento: " + (OUTCOME_W[ev.outcome] || ev.outcome) + " en " + LEVEL_NAME(ev.r) : "")));
      if (f.starts_before_chart) sys.appendChild(el("div", "line", "El punto A es anterior a las velas dibujadas."));
      const mine = el("div", "read"), label = (OP0.labels || {})[tf], ref = (OP0.refs || {})[tf];
      mine.appendChild(el("h4", null, "Lo que escribiste"));
      mine.appendChild(el("div", "big", label ? (label === "BL" ? "Tramo alcista (BL)" : "Tramo bajista (BR)") : "Sin etiqueta en esta temporalidad"));
      mine.appendChild(el("div", "line", label ? "Marcaste " + tf + "T-" + label + " en la tesis del P0" + (ref ? ", y dijiste que es el mismo tramo de " + ref : "") : "No escribiste " + tf + "T-BL ni " + tf + "T-BR."));
      const ag = el("span", "agree " + (label ? ((label === "BL") === f.up ? "yes" : "no") : "na"),
        label ? ((label === "BL") === f.up ? "✓ Coincide con el sistema" : "≠ Distinto del sistema") : "Nada que comparar");
      mine.appendChild(ag);
      rd.replaceChildren(sys, mine);
    }
    function legend() {
      const lg = document.getElementById("p0-fib-legend"); lg.replaceChildren();
      const add = (node, text) => { const sp = el("span"); sp.appendChild(node); sp.appendChild(document.createTextNode(text)); lg.appendChild(sp); };
      const line = (color, dash) => { const i = el("i", "key-line"); i.style.background = dash ? "none" : color; if (dash) i.style.borderTop = "2px dashed " + color; i.style.height = dash ? "0" : "2px"; return i; };
      add(line("var(--ink)"), "Tramo A → B");
      add(line("var(--ember)"), "Nivel 0 (B)");
      add(line("var(--sun-deep)", true), "0.382 y 0.618");
      add(line("var(--sun)", true), "0.5");
      add(line("var(--dusk)"), "Nivel 1 (A)");
      add(el("i", "key-band"), "Zona 0.382 a 0.618");
      add(line("var(--olive)", true), "Validación");
      add(line("var(--crimson)", true), "Invalidación");
    }
    tfs.forEach(tf => {
      const b = el("button", null, tf); b.type = "button"; b.setAttribute("aria-pressed", String(tf === cur));
      b.addEventListener("click", () => { cur = tf; [...tabs.children].forEach(x => x.setAttribute("aria-pressed", String(x.textContent === cur))); reads(cur); chart.set(cfgFor(cur)); });
      tabs.appendChild(b);
    });
    after.addEventListener("change", () => chart.set(cfgFor(cur)));
    legend(); reads(cur);
    chart = candleChart(box, cfgFor(cur));
  }
  if (!P0.hidden && P0.status === "ok" && P0.fib) renderFib();

  /* Trades hipotéticos en 15M */
  (function () {
    const T = D.trades, sub = document.getElementById("trades-sub"), tabsEl = document.getElementById("trades-tabs"), body = document.getElementById("trades-body");
    const controls = document.getElementById("trades-controls");
    if (T.status !== "ok") { sub.textContent = T.text; controls.hidden = true; return; }
    const SRC = T.placed_source === "mark_price_time" ? "la hora del mark price" : "la hora de guardado";
    sub.textContent = "Si la orden se hubiera colocado " + T.delay_min + " min después de " + SRC + " (a las " + fmtTime(T.placed_ms) + ", con el cierre de " +
      fmtP.format(T.start_price) + " en " + T.start_tf + "), con las dos formas de entrar de la spec 003. La simulación usa las velas más finas del banco; el gráfico es de 15M.";
    let curV = 0, charts = [];
    const dur = (a, b) => { const mins = Math.max(0, Math.round((b - a) / 60000)); return mins >= 120 ? Math.floor(mins / 60) + " h " + (mins % 60) + " min" : mins + " min"; };
    const when = ms => fmtDate(ms);
    function tradeCard(t, v) {
      const card = el("div", "trade"), head = el("div", "trade-head"), ttl = el("div");
      ttl.appendChild(el("h3", null, t.label)); head.appendChild(ttl);
      const right = el("div"), cls = t.r != null ? (t.r > 0 ? "win" : t.r < 0 ? "loss" : "flat") : (t.status === "open" ? "flat" : "");
      if (t.r != null || t.r_realized != null) {
        right.appendChild(el("span", "rbig", t.r != null ? fmtR(t.r) : fmtR(t.r_realized) + " realizado"));
        right.appendChild(document.createTextNode(" "));
      }
      right.appendChild(el("span", "badge " + cls, { closed: "Cerrado", open: "Abierto", pending: "Pendiente", cancelled: "Cancelada", expired: "Vencida", not_sent: "No se envía", no_data: "Sin datos" }[t.status] || t.status));
      head.appendChild(right); card.appendChild(head);
      card.appendChild(el("p", "small", t.text + (t.note ? " (" + t.note + ")" : "")));
      if (t.entry != null) {
        const kv = el("div", "kv");
        const item = (k, val, color) => { const d = el("div"), b = el("b", color ? "sw" : null, val); if (color) b.style.borderLeftColor = color; d.appendChild(el("span", null, k)); d.appendChild(b); kv.appendChild(d); };
        item("Tipo de orden", t.order_type === "limit" ? "Límite" : "A mercado");
        item(t.order_type === "limit" ? "Entrada (límite)" : "Entrada (mercado)", fmtP.format(t.entry), "var(--sun-deep)");
        item("Stop · 1R", fmtP.format(t.stop) + " · " + fmtP.format(t.risk), "var(--crimson)");
        item("TP1 (mitad A)", t.tp1 != null ? fmtP.format(t.tp1) + " · +1R" : "sin parcial: +1R pasa del objetivo", "var(--olive)");
        item(v.against_thesis ? "Objetivo (nivel opuesto a la tesis)" : "Objetivo · validación", fmtP.format(t.tp2), "var(--olive)");
        if (t.fill_time) item("Llenó", when(t.fill_time));
        if (t.tp1_time) item("TP1", when(t.tp1_time));
        if (t.exit_time && t.status === "closed") item("Cerró", when(t.exit_time) + (t.fill_time ? " · " + dur(t.fill_time, t.exit_time) : ""));
        card.appendChild(kv);
      }
      return card;
    }
    function chartFor(box, t, v) {
      const bars = T.chart.bars, nb = T.chart.n_before;
      const endMs = t.exit_time || bars[bars.length - 1][0];
      const filled = t.fill_time != null, startMs = t.fill_time || T.placed_ms;
      const exitPrice = t.exit_kind === "stop" ? t.stop : t.exit_kind === "tp1_breakeven" ? t.entry : t.tp2;
      const fit = [t.stop, t.tp2].concat(t.entry != null ? [t.entry] : []);
      return candleChart(box, {
        bars: bars, minutes: T.chart.minutes, height: 340, right: 200, aria: "Velas de 15M con el trade hipotético " + t.label + ".",
        last: () => bars.length - 1, fit: fit,
        build: ctx => {
          const hl = [], bands = [], mk = [], vl = [{ ms: T.placed_ms, label: "Orden · " + fmtTime(T.placed_ms), color: "var(--sun-deep)" }];
          if (t.entry != null) {
            hl.push({ v: t.entry, from: T.placed_ms, color: "var(--sun-deep)", width: 1.8, dash: (t.order_type === "limit" && !filled) ? "5 4" : null,
              label: (t.order_type === "limit" ? "Límite " : "Entrada ") + fmtP.format(t.entry), strong: true });
            hl.push({ v: t.stop, from: T.placed_ms, color: "var(--crimson)", width: 1.5, dash: "6 4", label: "Stop " + fmtP.format(t.stop) });
            if (t.tp1 != null) hl.push({ v: t.tp1, from: T.placed_ms, color: "var(--olive)", width: 1.3, dash: "3 4", label: "TP1 +1R " + fmtP.format(t.tp1) });
            hl.push({ v: t.tp2, from: T.placed_ms, color: "var(--olive)", width: 1.5, dash: "6 4", label: (v.against_thesis ? "Objetivo " : "Validación ") + fmtP.format(t.tp2) });
            if (filled) {
              bands.push({ v1: t.entry, v2: t.stop, from: startMs, to: endMs, fill: "var(--risk)" });
              bands.push({ v1: t.entry, v2: t.tp2, from: startMs, to: endMs, fill: "var(--reward)" });
              mk.push({ ms: t.fill_time, v: t.entry, shape: t.direction > 0 ? "tri-up" : "tri-down", color: "var(--sun-deep)", note: "Llena", below: t.direction > 0 });
            } else {
              mk.push({ ms: T.placed_ms, v: t.entry, shape: "diamond", color: "var(--sun-deep)", note: "Orden" });
            }
            if (t.tp1_time) mk.push({ ms: t.tp1_time, v: t.tp1, glyph: "½", color: "var(--olive)", note: "TP1" });
          } else {
            hl.push({ v: t.stop, from: T.placed_ms, color: "var(--crimson)", width: 1.5, dash: "6 4", label: "Stop " + fmtP.format(t.stop) });
            hl.push({ v: t.tp2, from: T.placed_ms, color: "var(--olive)", width: 1.5, dash: "6 4", label: "Validación " + fmtP.format(t.tp2) });
          }
          if (t.exit_time && t.status === "closed") {
            const ok = t.r > 0;
            mk.push({ ms: t.exit_time, v: exitPrice, glyph: ok ? "✓" : "✕", color: ok ? "var(--olive)" : "var(--crimson)", note: fmtR(t.r), below: !ok });
          } else if (t.status === "cancelled" && t.exit_time) {
            mk.push({ ms: t.exit_time, v: t.tp2, glyph: "✕", color: "var(--muted)", note: "Cancelada" });
          } else if (t.status === "expired") {
            vl.push({ ms: T.placed_ms + T.expiry_h * 3600000, label: "Vence (" + T.expiry_h + " h)", color: "var(--muted)", dash: "4 4", bottom: true });
          }
          return { hlines: hl, bands: bands, markers: mk, vlines: vl, shadeFrom: null };
        }
      });
    }
    function show() {
      charts.forEach(c => c.dispose()); charts = [];
      const v = T.variants[curV], nodes = [];
      if (!v.trades) {
        nodes.push(el("p", "callout", "El " + v.label.toLowerCase() + " es " + v.bias + ": la spec 003 no coloca órdenes en análisis Choppy (D13), así que no hay trade que simular."));
      } else {
        if (v.against_thesis) nodes.push(el("p", "callout", "El bias va contra la tesis: el objetivo del trade es el nivel opuesto al lado de la validación, como en la simulación de referencia."));
        if (T.chart && T.chart.truncated) nodes.push(el("p", "small", "El gráfico muestra las primeras " + T.chart.bars.length + " velas de 15M; el trade sigue después."));
        for (const t of v.trades) {
          const card = tradeCard(t, v), box = el("div", "chart-box");
          card.appendChild(box); nodes.push(card);
          if (T.chart) { requestAnimationFrame(() => charts.push(chartFor(box, t, v))); }
          else card.appendChild(el("p", "small", "No hay velas de 15M en el banco para dibujarlo."));
        }
        const lg = el("div", "legend");
        const add = (node, text) => { const sp = el("span"); sp.appendChild(node); sp.appendChild(document.createTextNode(text)); lg.appendChild(sp); };
        const line = (color, dash) => { const i = el("i", "key-line"); i.style.background = dash ? "none" : color; i.style.height = dash ? "0" : "2px"; if (dash) i.style.borderTop = "2px dashed " + color; return i; };
        const zone = (bg, edge) => { const i = el("i", "key-band"); i.style.background = bg; i.style.borderColor = edge; return i; };
        add(el("i", "key-up"), "Vela alcista"); add(el("i", "key-down"), "Vela bajista");
        add(line("var(--sun-deep)"), "Entrada"); add(line("var(--crimson)", true), "Stop"); add(line("var(--olive)", true), "TP1 y objetivo");
        add(zone("var(--risk)", "var(--crimson)"), "Zona de riesgo"); add(zone("var(--reward)", "var(--olive)"), "Zona de ganancia");
        nodes.unshift(lg);
      }
      body.replaceChildren.apply(body, nodes);
    }
    if (T.variants.length < 2) tabsEl.hidden = true;
    T.variants.forEach((v, i) => {
      const b = el("button", null, v.label); b.type = "button"; b.setAttribute("aria-pressed", String(i === curV));
      b.addEventListener("click", () => { curV = i; [...tabsEl.children].forEach((x, j) => x.setAttribute("aria-pressed", String(j === curV))); show(); });
      tabsEl.appendChild(b);
    });
    show();
  })();

  /* P1: las imágenes que abre Ctrl+F (solo si hay) */
  (function () {
    const imgs = D.p1_images || [], sec = document.getElementById("sec-p1"), host = document.getElementById("p1-figs");
    if (!imgs.length) return;
    imgs.forEach(im => {
      const fig = el("figure", "fig"), img = el("img");
      img.src = im.src; img.alt = im.label + " del P1 (" + im.name + ")";
      fig.appendChild(img);
      fig.appendChild(el("figcaption", null, im.label + " · " + im.name));
      host.appendChild(fig);
    });
    sec.hidden = false;
  })();

  /* Velas */
  const TF_ORDER = Object.keys(D.charts);
  const chartArea = document.getElementById("chart-area");
  document.getElementById("velas-sub").textContent = TF_ORDER.length
    ? "Solo velas cerradas a las " + fmtTime(A.anchor_ms) + ", con las tres medias que lee el modelo."
    : "No hay velas de " + (A.symbol || A.asset || "este activo") + " en el banco para la hora del análisis.";
  if (!TF_ORDER.length) { chartArea.hidden = true; return; }
  const chart = document.getElementById("chart"), tip = document.getElementById("tip"), box = document.getElementById("chart-box");
  const after = document.getElementById("after");
  let current = TF_ORDER.indexOf("1H") >= 0 ? TF_ORDER.indexOf("1H") : 0, view = null, hover = null;
  const tabs = document.getElementById("tabs");
  TF_ORDER.forEach((tf, i) => {
    const b = el("button", null, tf); b.type = "button"; b.setAttribute("aria-pressed", String(i === current));
    b.addEventListener("click", () => { current = i; hover = null; [...tabs.children].forEach((x, j) => x.setAttribute("aria-pressed", String(j === current))); draw(); });
    tabs.appendChild(b);
  });
  after.addEventListener("change", () => { hover = null; draw(); });
  function niceTicks(lo, hi, count) {
    const span = hi - lo, step0 = span / count, mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0);
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v); return out;
  }
  function draw() {
    const c = D.charts[TF_ORDER[current]], nb = c.n_before, hasAfter = c.bars.length > nb;
    document.getElementById("after-label").hidden = !hasAfter;
    const showAfter = hasAfter && after.checked;
    const last = showAfter ? c.bars.length - 1 : nb - 1;
    const idx = []; for (let i = 0; i <= last; i++) idx.push(i);
    const W = Math.max(300, box.clientWidth), H = chart.clientHeight || 360;
    const m = { l: 52, r: 120, t: 16, b: 26 }, pw = W - m.l - m.r, ph = H - m.t - m.b;
    let lo = Infinity, hi = -Infinity;
    for (const i of idx) { const b = c.bars[i]; lo = Math.min(lo, b[3], c.ema20[i], c.ema100[i], c.ema200[i]); hi = Math.max(hi, b[2], c.ema20[i], c.ema100[i], c.ema200[i]); }
    const levels = [["Validación", A.evp, "var(--ema200)"], ["Invalidación", A.si, "var(--ema100)"]].filter(l => l[1] != null);
    for (const l of levels) { lo = Math.min(lo, l[1]); hi = Math.max(hi, l[1]); }
    const pad = (hi - lo) * 0.05 || 1; lo -= pad; hi += pad;
    const step = pw / idx.length, X = k => m.l + step * (k + 0.5), Y = v => m.t + (hi - v) / (hi - lo) * ph;
    view = { c: c, idx: idx, X: X, step: step, m: m, W: W };
    chart.setAttribute("viewBox", "0 0 " + W + " " + H);
    chart.setAttribute("aria-label", "Velas de " + TF_ORDER[current] + " hasta la hora del análisis, con EMA 20, 100 y 200.");
    const g = [];
    for (const v of niceTicks(lo, hi, 5)) {
      g.push(svg("line", { x1: m.l, x2: m.l + pw, y1: Y(v), y2: Y(v), stroke: "var(--grid)", "stroke-width": 1 }));
      const t = svg("text", { x: m.l - 8, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = fmt0.format(v); g.push(t);
    }
    g.push(svg("line", { x1: m.l, x2: m.l + pw, y1: m.t + ph, y2: m.t + ph, stroke: "var(--axis)", "stroke-width": 1 }));
    const anchorX = m.l + step * nb;
    if (showAfter) {
      g.push(svg("rect", { x: anchorX, y: m.t, width: m.l + pw - anchorX, height: ph, fill: "var(--future)" }));
      const t = svg("text", { x: anchorX + 6, y: m.t + 12 }); t.textContent = "Después del análisis"; g.push(t);
    }
    g.push(svg("line", { x1: anchorX, x2: anchorX, y1: m.t, y2: m.t + ph, stroke: "var(--axis)", "stroke-width": 1 }));
    const at = svg("text", { x: anchorX - 6, y: m.t + 12, "text-anchor": "end" }); at.textContent = fmtTime(A.anchor_ms); g.push(at);
    const every = Math.ceil(idx.length / Math.max(2, Math.min(5, Math.floor(pw / 120))));
    idx.forEach((i, k) => {
      if (k % every !== 0) return;
      const t = svg("text", { x: k === 0 ? m.l : X(k), y: H - 8, "text-anchor": k === 0 ? "start" : "middle" });
      t.textContent = c.minutes >= 1440 ? fmtDay(c.bars[i][0]) : fmtDate(c.bars[i][0]); g.push(t);
    });
    const bw = Math.max(1, Math.min(10, step * 0.62));
    idx.forEach((i, k) => {
      const b = c.bars[i], x = X(k), upBar = b[4] >= b[1];
      const grp = svg("g", i >= nb ? { opacity: 0.45 } : {});
      grp.appendChild(svg("line", { x1: x, x2: x, y1: Y(b[2]), y2: Y(b[3]), stroke: "var(--wick)", "stroke-width": 1 }));
      const top = Y(Math.max(b[1], b[4])), h = Math.max(1, Math.abs(Y(b[1]) - Y(b[4])));
      grp.appendChild(svg("rect", { x: x - bw / 2, y: top, width: bw, height: h, rx: Math.min(1.5, bw / 4),
        fill: upBar ? "var(--candle-up)" : "var(--candle-down)", stroke: upBar ? "var(--candle-up-edge)" : "none", "stroke-width": upBar ? 1 : 0 }));
      g.push(grp);
    });
    const lines = [["ema20", "var(--ema20)", "EMA 20"], ["ema100", "var(--ema100)", "EMA 100"], ["ema200", "var(--ema200)", "EMA 200"]];
    const ends = [];
    for (const [key, color, label] of lines) {
      const d = idx.map((i, k) => (k ? "L" : "M") + X(k).toFixed(1) + " " + Y(c[key][i]).toFixed(1)).join(" ");
      g.push(svg("path", { d: d, fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
      ends.push({ y: Y(c[key][idx[idx.length - 1]]), label: label });
    }
    ends.sort((a, b) => a.y - b.y);
    ends.forEach((e, k) => {
      const prev = ends[k - 1], next = ends[k + 1];
      if ((prev && e.y - prev.y < 13) || (next && next.y - e.y < 13)) return;
      const t = svg("text", { x: m.l + pw + 6, y: e.y + 4, class: "elabel" }); t.textContent = e.label; g.push(t);
    });
    for (const l of levels) {
      g.push(svg("line", { x1: m.l, x2: m.l + pw, y1: Y(l[1]), y2: Y(l[1]), stroke: l[2], "stroke-width": 1.5, "stroke-dasharray": "6 4" }));
      const t = svg("text", { x: m.l + pw + 6, y: Y(l[1]) + 4, class: "elabel" }); t.textContent = l[0] + " " + fmt0.format(l[1]); g.push(t);
    }
    g.push(svg("line", { id: "cross", x1: 0, x2: 0, y1: m.t, y2: m.t + ph, stroke: "var(--muted)", "stroke-width": 1, visibility: "hidden" }));
    chart.replaceChildren.apply(chart, g);
    renderTable(c);
    if (hover !== null) showHover(hover);
  }
  function showHover(k) {
    if (!view) return;
    k = Math.max(0, Math.min(view.idx.length - 1, k)); hover = k;
    const c = view.c, i = view.idx[k], b = c.bars[i], x = view.X(k);
    const cross = document.getElementById("cross");
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
    tip.replaceChildren();
    tip.appendChild(el("div", "when", fmtDate(b[0]) + (i >= c.n_before ? " · después del análisis" : "")));
    tip.appendChild(el("div", "big", fmt1.format(b[4]) + " cierre"));
    tip.appendChild(el("div", null, "Ap. " + fmt1.format(b[1]) + " · Máx. " + fmt1.format(b[2]) + " · Mín. " + fmt1.format(b[3])));
    [["ema20", "var(--ema20)", "EMA 20"], ["ema100", "var(--ema100)", "EMA 100"], ["ema200", "var(--ema200)", "EMA 200"]].forEach(l => {
      const row = el("div", "row"), name = el("span"), key = el("i");
      key.style.background = l[1]; name.appendChild(key); name.appendChild(document.createTextNode(l[2]));
      row.appendChild(name); row.appendChild(el("b", null, fmt1.format(c[l[0]][i]))); tip.appendChild(row);
    });
    tip.hidden = false;
    const left = x * (box.clientWidth / view.W), tw = tip.offsetWidth;
    tip.style.left = (left + 14 + tw > box.clientWidth ? left - tw - 14 : left + 14) + "px";
    tip.style.top = "12px";
  }
  function hideHover() { hover = null; tip.hidden = true; const cross = document.getElementById("cross"); if (cross) cross.setAttribute("visibility", "hidden"); }
  chart.addEventListener("pointermove", e => { if (!view) return; const r = chart.getBoundingClientRect(); showHover(Math.floor(((e.clientX - r.left) * (view.W / r.width) - view.m.l) / view.step)); });
  chart.addEventListener("pointerleave", hideHover);
  chart.addEventListener("focus", () => showHover(D.charts[TF_ORDER[current]].n_before - 1));
  chart.addEventListener("blur", hideHover);
  chart.addEventListener("keydown", e => {
    const start = hover === null ? D.charts[TF_ORDER[current]].n_before - 1 : hover;
    if (e.key === "ArrowLeft") { showHover(start - 1); e.preventDefault(); }
    if (e.key === "ArrowRight") { showHover(start + 1); e.preventDefault(); }
  });
  function renderTable(c) {
    const t = document.getElementById("tbl-velas"), hd = el("thead"), h = el("tr");
    [["Vela"], ["Apertura", 1], ["Máximo", 1], ["Mínimo", 1], ["Cierre", 1], ["EMA 20", 1], ["EMA 100", 1], ["EMA 200", 1]].forEach(x => h.appendChild(el("th", x[1] ? "n" : null, x[0])));
    hd.appendChild(h);
    const bd = el("tbody");
    for (let i = Math.max(0, c.n_before - 12); i < c.n_before; i++) {
      const b = c.bars[i], tr = el("tr");
      tr.appendChild(el("td", null, fmtDate(b[0])));
      [b[1], b[2], b[3], b[4], c.ema20[i], c.ema100[i], c.ema200[i]].forEach(v => tr.appendChild(el("td", "n", fmt1.format(v))));
      bd.appendChild(tr);
    }
    t.replaceChildren(hd, bd);
  }
  draw();
  if (window.ResizeObserver) new ResizeObserver(() => draw()).observe(box); else window.addEventListener("resize", draw);
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
