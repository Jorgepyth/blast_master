"""
tools/backtest_vista.py — Un HTML con todos los análisis sintéticos de `tools/backtest_dias_sin_analisis.py`, al estilo
de la vista P2 (Ctrl+J, `tools/p2_vista.py`).

Una lista con filtros (símbolo, días con o sin análisis del operador, modelo, resultado) y, para el análisis elegido:
- el P0 sistemático (O2-v1.0) y el P2 sistemático (D600), y si acertaron la dirección en S4 estricto;
- las velas de 1H y 4H alrededor del ancla, con EMA 20, 100 y 200, lo que pasó después, los niveles sintéticos
  (S ± 1 ATR14 de 4H) y la vela del primer toque;
- el trade de las Reglas 1+2 con la dirección del modelo elegido, en las dos geometrías de `tools/backtest_reglas_1_2.py`,
  con su entrada, stop, TP1 y TP2 dibujados.

Solo lee: los CSV de `.data/reports/` y el banco de velas. El HTML tiene datos del journal: queda en `.data/reports/`,
que no se sube a git.

    PYTHONPATH=. python tools/backtest_vista.py            # el detalle más reciente
    PYTHONPATH=. python tools/backtest_vista.py --detail RUTA.csv --no-open
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from datetime import datetime
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

import config.auto_resolution as cfg
from core.candle_resolution import LADDER
from tools import p0_sistematico as ps
from tools import p2_backtest
from tools.backtest_reglas_1_2 import RR_STRUCTURAL, latest_detail, operator_geometry
from tools.candle_bank import bank_csv_path, read_candle_csv
from tools.p2_vista import _epoch_ms as p2_vista_epoch_ms, open_file

CHART_TFS = {"1H": (72, 48), "4H": (60, 12)}   # temporalidad -> (velas cerradas antes del ancla, velas después)


def _epoch_ms(ts: pd.Timestamp) -> int:
    return p2_vista_epoch_ms(ts.to_pydatetime())


def _digits(price: float) -> int:
    return 2 if price >= 100 else 5


class SymbolSeries:
    """Las velas de las TF del gráfico de un símbolo, con sus EMA sobre toda la historia del banco (en el ancla valen
    lo mismo que en el modelo)."""

    def __init__(self, bank_dir: str):
        self.tf = {}
        for tf in CHART_TFS:
            df = read_candle_csv(bank_csv_path(bank_dir, tf)).sort_values("time").reset_index(drop=True)
            close = df["close"].astype(float)
            emas = {n: p2_backtest._ema(close, n).to_numpy() for n in (20, 100, 200)}
            times = pd.to_datetime(df["time"])
            ends = (times + pd.Timedelta(minutes=p2_backtest.TIMEFRAME_MINUTES[tf])).to_numpy()
            self.tf[tf] = (df, times, ends, emas)

    def chart(self, tf: str, anchor: pd.Timestamp, digits: int) -> Optional[dict]:
        df, times, ends, emas = self.tf[tf]
        before, after = CHART_TFS[tf]
        n_closed = int(np.searchsorted(ends, np.datetime64(anchor), side="right"))
        if n_closed == 0:
            return None
        lo, hi = max(0, n_closed - before), min(len(df), n_closed + after)
        part = df.iloc[lo:hi]
        r = lambda v: round(float(v), digits)
        return {
            "n_before": n_closed - lo,
            "bars": [[_epoch_ms(t), r(o), r(h), r(l), r(c)] for t, o, h, l, c in
                     zip(times.iloc[lo:hi], part["open"], part["high"], part["low"], part["close"])],
            **{f"ema{n}": [r(v) for v in emas[n][lo:hi]] for n in (20, 100, 200)},
        }


def build_data(detail_path: str) -> dict:
    df = pd.read_csv(detail_path, parse_dates=["anchor"])
    total = len(df)
    df = df[(df["status"] == "ok") & df["truth"].notna()].copy()
    r12_path = detail_path[:-4] + "_reglas12_detalle.csv"
    r12 = pd.read_csv(r12_path, parse_dates=["anchor"]) if os.path.exists(r12_path) else pd.DataFrame()

    series, ladder = {}, {}
    for symbol in df["symbol"].unique():
        bank_dir = os.path.join(cfg.CANDLE_BANK_DIR, symbol)
        series[symbol] = SymbolSeries(bank_dir)
        ladder[symbol] = {tf: ps.read_candles(bank_csv_path(bank_dir, tf)) for tf in set(LADDER) | {"4H"}}
    geometry = {"atr": {s: [1.0, 1.0] for s in series}}
    geometry["operador"] = {s: [g[0], g[1]] for s, g in operator_geometry(ladder, "4H").items()}

    trades: Dict[tuple, dict] = {}
    for row in r12.itertuples():
        trades.setdefault((row.symbol, row.anchor), {})[row.geometria] = {
            "1": [None if pd.isna(row.r_long) else round(float(row.r_long), 3), bool(row.fill_long),
                  None if pd.isna(row.exit_long) else row.exit_long],
            "-1": [None if pd.isna(row.r_short) else round(float(row.r_short), 3), bool(row.fill_short),
                   None if pd.isna(row.exit_short) else row.exit_short],
        }

    items = []
    for row in df.sort_values(["anchor", "symbol"]).itertuples():
        digits = _digits(row.start)
        p2_ok = row.p2_status == "ok" and not pd.isna(row.p2_rescaled)
        p2_dir = int(np.sign(row.p2_rescaled)) if p2_ok else 0
        items.append({
            "sym": row.symbol, "t": _epoch_ms(row.anchor), "has": bool(row.has_analysis),
            "s": round(float(row.start), digits), "atr": round(float(row.atr), digits),
            "p0": int(row.p0_dir) if not pd.isna(row.p0_dir) else 0,
            "p0s": None if pd.isna(row.p0_strength) else row.p0_strength,
            "p2": p2_dir, "p2r": None if pd.isna(row.p2_raw) else round(float(row.p2_raw), 3),
            "p2q": int(row.p2_rescaled) if p2_ok else None, "p2st": row.p2_status,
            "truth": row.truth, "h": None if pd.isna(row.hours_to_touch) else round(float(row.hours_to_touch), 1),
            "tr": trades.get((row.symbol, row.anchor), {}),
            "charts": {tf: series[row.symbol].chart(tf, row.anchor, digits) for tf in CHART_TFS},
        })
    return {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "source": os.path.basename(detail_path),
            "total_anchors": total, "geometry": geometry, "rr": RR_STRUCTURAL, "window_h": cfg.S4_WINDOW_H,
            "items": items}


def render_html(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.replace("__TITLE__", html.escape("Backtest P0 y P2 sistemáticos")).replace("__DATA__", payload)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Arma el HTML con todos los análisis del backtest.")
    ap.add_argument("--detail", default=None, help="CSV de detalle (por defecto, el más reciente)")
    ap.add_argument("--no-open", action="store_true", help="solo guardar el HTML")
    args = ap.parse_args(argv)
    detail_path = args.detail or latest_detail()
    path = detail_path[:-4] + "_vista.html"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(render_html(build_data(detail_path)))
    print(path)
    if not args.no_open:
        open_file(path)
    return 0


TEMPLATE = r"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #898781; --grid: #e1e0d9;
  --axis: #c3c2b7; --border: rgba(11, 11, 11, 0.10); --candle-up: #ffffff; --candle-up-edge: #6f6e69;
  --candle-down: #8f8e88; --wick: #8f8e88; --ema20: #2a78d6; --ema100: #eb6834; --ema200: #1baf7a;
  --future: rgba(11, 11, 11, 0.04); --chip: #f0efec; --hit: #1baf7a; --miss: #d6453d; --none: #898781;
  --sel: rgba(42, 120, 214, 0.10);
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #ffffff; --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a;
    --axis: #383835; --border: rgba(255, 255, 255, 0.10); --candle-up: #f4f3ef; --candle-up-edge: #f4f3ef;
    --candle-down: #6e6d68; --wick: #8a8984; --ema20: #3987e5; --ema100: #d95926; --ema200: #199e70;
    --future: rgba(255, 255, 255, 0.04); --chip: #262624; --hit: #2bbd86; --miss: #e5605a; --none: #898781;
    --sel: rgba(57, 135, 229, 0.18);
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #ffffff; --ink-2: #c3c2b7; --muted: #898781; --grid: #2c2c2a;
  --axis: #383835; --border: rgba(255, 255, 255, 0.10); --candle-up: #f4f3ef; --candle-up-edge: #f4f3ef;
  --candle-down: #6e6d68; --wick: #8a8984; --ema20: #3987e5; --ema100: #d95926; --ema200: #199e70;
  --future: rgba(255, 255, 255, 0.04); --chip: #262624; --hit: #2bbd86; --miss: #e5605a; --none: #898781;
  --sel: rgba(57, 135, 229, 0.18);
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body { margin: 0; background: var(--page); color: var(--ink); font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
.wrap { max-width: 1180px; margin: 0 auto; padding: 28px 16px 48px; }
.eyebrow { margin: 0 0 4px; font-size: 0.78rem; letter-spacing: 0.04em; text-transform: uppercase; color: var(--muted); }
h1 { margin: 0; font-size: 1.6rem; font-weight: 600; line-height: 1.25; }
h2 { margin: 0 0 4px; font-size: 1.15rem; font-weight: 600; }
.sub { margin: 0; color: var(--ink-2); }
.small { font-size: 0.85rem; color: var(--ink-2); }
header { margin-bottom: 20px; }
header .meta { margin-top: 8px; font-size: 0.88rem; color: var(--ink-2); }
section { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 20px; margin-bottom: 20px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 14px 0 4px; }
.tile { border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }
.tile .label { display: block; font-size: 0.8rem; color: var(--ink-2); }
.tile .value { display: block; margin-top: 2px; font-size: 1.3rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.tile .note { display: block; margin-top: 2px; font-size: 0.8rem; color: var(--ink-2); }
.filters { display: flex; flex-wrap: wrap; gap: 10px 18px; align-items: end; margin: 12px 0 14px; }
.filters label { display: flex; flex-direction: column; gap: 3px; font-size: 0.78rem; color: var(--ink-2); }
select { font: inherit; font-size: 0.88rem; padding: 5px 8px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface); color: var(--ink); }
.count { font-size: 0.85rem; color: var(--ink-2); margin-left: auto; }
.list { max-height: 380px; overflow: auto; border: 1px solid var(--border); border-radius: 10px; }
table { border-collapse: collapse; width: 100%; font-size: 0.86rem; }
th, td { text-align: left; padding: 7px 10px; border-bottom: 1px solid var(--grid); white-space: nowrap; }
th { font-weight: 500; color: var(--ink-2); font-size: 0.78rem; position: sticky; top: 0; background: var(--surface); z-index: 1; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
tbody tr { cursor: pointer; }
tbody tr:hover { background: var(--chip); }
tbody tr[aria-selected="true"] { background: var(--sel); }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; vertical-align: middle; }
.v-hit { color: var(--hit); } .v-miss { color: var(--miss); } .v-none { color: var(--muted); }
.nav { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
.btn { font: inherit; font-size: 0.85rem; padding: 5px 12px; border-radius: 8px; border: 1px solid var(--border); background: transparent; color: var(--ink); cursor: pointer; }
.btn:disabled { opacity: 0.4; cursor: default; }
.controls { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px; margin: 14px 0 10px; }
.tabs { display: inline-flex; flex-wrap: wrap; gap: 4px; }
.tabs button { font: inherit; font-size: 0.85rem; padding: 4px 10px; border-radius: 8px; border: 1px solid var(--border); background: transparent; color: var(--ink-2); cursor: pointer; }
.tabs button[aria-pressed="true"] { background: var(--chip); color: var(--ink); font-weight: 600; }
.btn:focus-visible, .tabs button:focus-visible, .chart:focus-visible, select:focus-visible, tbody tr:focus-visible, label:focus-within { outline: 2px solid var(--ema20); outline-offset: 2px; }
.toggle { font-size: 0.85rem; color: var(--ink-2); display: inline-flex; align-items: center; gap: 6px; cursor: pointer; }
.legend { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 0.8rem; color: var(--ink-2); margin-bottom: 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.key-up { width: 9px; height: 14px; background: var(--candle-up); border: 1px solid var(--candle-up-edge); border-radius: 1px; }
.key-down { width: 9px; height: 14px; background: var(--candle-down); border-radius: 1px; }
.key-line { width: 16px; height: 2px; border-radius: 1px; }
.key-dash { width: 16px; height: 0; border-top: 2px dashed; }
.chart-box { position: relative; }
.chart { display: block; width: 100%; height: 420px; touch-action: pan-y; }
.chart text { font: 11px system-ui, -apple-system, "Segoe UI", sans-serif; fill: var(--muted); font-variant-numeric: tabular-nums; }
.chart .elabel { fill: var(--ink-2); }
.tip { position: absolute; pointer-events: none; min-width: 150px; padding: 8px 10px; border-radius: 8px; background: var(--surface); border: 1px solid var(--border); box-shadow: 0 4px 16px rgba(0, 0, 0, 0.12); font-size: 0.8rem; color: var(--ink-2); font-variant-numeric: tabular-nums; }
.tip .when { color: var(--muted); margin-bottom: 4px; }
.tip .big { color: var(--ink); font-weight: 600; font-size: 0.95rem; }
.callout { border-left: 3px solid var(--axis); padding: 8px 12px; margin-top: 14px; color: var(--ink-2); font-size: 0.88rem; }
footer { font-size: 0.8rem; color: var(--muted); }
footer p { margin: 4px 0; }
@media (max-width: 560px) { h1 { font-size: 1.3rem; } section { padding: 16px; } .chart { height: 320px; } .count { margin-left: 0; } }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <p class="eyebrow">Backtest · días sin análisis del operador</p>
    <h1>P0 sistemático (O2-v1.0) y P2 sistemático (D600)</h1>
    <p class="meta" id="meta"></p>
  </header>

  <section aria-labelledby="t-lista">
    <h2 id="t-lista">Todos los análisis</h2>
    <p class="sub small">Un análisis sintético por ancla (06:00 y 18:00 GT). Acierta si el precio toca primero el nivel del lado del bias, a ±1 ATR14 de 4H, dentro de 48 h (S4 estricto). Las cifras de arriba siguen los filtros.</p>
    <div class="filters">
      <label>Símbolo <select id="f-sym"></select></label>
      <label>Días <select id="f-days">
        <option value="no">Sin análisis del operador</option><option value="yes">Con análisis (control)</option><option value="all">Todos</option>
      </select></label>
      <label>Modelo <select id="f-model">
        <option value="p0">P0 O2-v1.0</option><option value="p2">P2 D600</option><option value="both">P0 y P2 de acuerdo</option>
      </select></label>
      <label>Resultado del modelo <select id="f-res">
        <option value="all">Todos</option><option value="hit">Acierta</option><option value="miss">Falla</option><option value="none">No opina</option>
      </select></label>
      <label>Niveles de las Reglas 1+2 <select id="f-geo">
        <option value="atr">±1 ATR (simétricos)</option><option value="operador">Tu geometría típica</option>
      </select></label>
      <span class="count" id="count"></span>
    </div>
    <div class="tiles" id="tiles"></div>
    <div class="list" style="margin-top:14px">
      <table aria-label="Análisis del backtest">
        <thead><tr><th>Ancla (GT)</th><th>Símbolo</th><th>Días</th><th>P0</th><th>P2</th><th>Precio fue</th><th>Modelo</th><th class="n">Reglas 1+2</th></tr></thead>
        <tbody id="rows"></tbody>
      </table>
    </div>
  </section>

  <section aria-labelledby="t-det" id="detail">
    <div class="nav">
      <div><p class="eyebrow" id="d-eyebrow"></p><h2 id="t-det"></h2></div>
      <div><button class="btn" id="prev" type="button">← Anterior</button> <button class="btn" id="next" type="button">Siguiente →</button></div>
    </div>
    <p class="sub small" id="d-sub"></p>
    <div class="tiles" id="d-tiles"></div>
    <div class="controls">
      <div class="tabs" id="tabs" role="group" aria-label="Temporalidad"></div>
      <label class="toggle"><input type="checkbox" id="after" checked> Mostrar lo que pasó después</label>
      <label class="toggle"><input type="checkbox" id="orders" checked> Dibujar la orden de las Reglas 1+2</label>
    </div>
    <div class="legend">
      <span><i class="key-up"></i>Vela alcista</span><span><i class="key-down"></i>Vela bajista</span>
      <span><i class="key-line" style="background:var(--ema20)"></i>EMA 20</span>
      <span><i class="key-line" style="background:var(--ema100)"></i>EMA 100</span>
      <span><i class="key-line" style="background:var(--ema200)"></i>EMA 200</span>
      <span><i class="key-dash" style="border-color:var(--hit)"></i>Nivel del lado del bias</span>
      <span><i class="key-dash" style="border-color:var(--miss)"></i>Nivel contrario</span>
      <span><i class="key-dash" style="border-color:var(--ink-2)"></i>Entrada, stop y TP de las Reglas 1+2</span>
    </div>
    <div class="chart-box" id="chart-box">
      <svg class="chart" id="chart" tabindex="0" role="img"></svg>
      <div class="tip" id="tip" hidden></div>
    </div>
    <p class="callout" id="d-note"></p>
  </section>

  <footer>
    <p id="generated"></p>
    <p>Teclas: J y K (o ↓ y ↑) pasan de un análisis al siguiente; ← y → recorren las velas del gráfico.</p>
  </footer>
</div>
<script id="data" type="application/json">__DATA__</script>
<script>
(function () {
  "use strict";
  const D = JSON.parse(document.getElementById("data").textContent);
  const TZ = "America/Guatemala";
  const fmtDT = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, day: "2-digit", month: "short", year: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const fmtLong = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const fmtShort = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const fmtTime = t => new Intl.DateTimeFormat("es-GT", { timeZone: TZ, hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date(t));
  const nf = d => new Intl.NumberFormat("es-GT", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pct = x => nf(1).format(100 * x) + "%";
  const sR = x => (x > 0 ? "+" : x < 0 ? "−" : "") + nf(2).format(Math.abs(x)) + "R";
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
  function svg(tag, attrs) { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; }
  const STR = { Strong: "fuerte", Mid: "media", Weak: "débil" };
  const dirWord = d => d > 0 ? "Long" : d < 0 ? "Short" : "No opina";
  const truthWord = { up: "Subió primero", down: "Bajó primero", none: "No tocó en 48 h" };
  const exitWord = { sl: "stop", tp2: "TP2 (toda la posición)", tp1_be: "TP1 y breakeven", tp1_tp2: "TP1 y TP2", open: "abierto" };
  const MODEL = { p0: "P0 O2-v1.0", p2: "P2 D600", both: "P0 y P2 de acuerdo" };
  const pad = s => String(s);

  function modelDir(it, m) { return m === "p0" ? it.p0 : m === "p2" ? it.p2 : (it.p0 === it.p2 ? it.p0 : 0); }
  function verdict(it, d) { if (!d) return "none"; return (d > 0 && it.truth === "up") || (d < 0 && it.truth === "down") ? "hit" : "miss"; }
  function trade(it, d, geo) { const g = it.tr[geo]; if (!d || !g) return null; const t = g[String(d)]; return t ? { r: t[0], filled: t[1], exit: t[2] } : null; }

  /* Filtros */
  const fSym = document.getElementById("f-sym"), fDays = document.getElementById("f-days"), fModel = document.getElementById("f-model"),
    fRes = document.getElementById("f-res"), fGeo = document.getElementById("f-geo");
  const syms = [...new Set(D.items.map(i => i.sym))].sort();
  fSym.appendChild(new Option("Todos", "all")); syms.forEach(s => fSym.appendChild(new Option(s, s)));
  try { const saved = JSON.parse(localStorage.getItem("bt-vista-filtros") || "{}");
    for (const [k, e] of [["sym", fSym], ["days", fDays], ["model", fModel], ["res", fRes], ["geo", fGeo]]) if (saved[k] && [...e.options].some(o => o.value === saved[k])) e.value = saved[k];
  } catch (e) {}
  let list = [], sel = 0;

  function apply(keepKey) {
    const m = fModel.value, geo = fGeo.value;
    list = D.items.filter(it => (fSym.value === "all" || it.sym === fSym.value) &&
      (fDays.value === "all" || (fDays.value === "yes") === it.has) &&
      (fRes.value === "all" || verdict(it, modelDir(it, m)) === fRes.value));
    try { localStorage.setItem("bt-vista-filtros", JSON.stringify({ sym: fSym.value, days: fDays.value, model: m, res: fRes.value, geo: geo })); } catch (e) {}
    document.getElementById("count").textContent = list.length + " análisis";
    renderTiles(); renderRows();
    const idx = keepKey ? list.findIndex(it => it.sym + it.t === keepKey) : -1;
    select(idx >= 0 ? idx : 0, false);
  }

  function renderTiles() {
    const m = fModel.value, geo = fGeo.value;
    const op = list.filter(it => modelDir(it, m));
    const hits = op.filter(it => verdict(it, modelDir(it, m)) === "hit").length;
    const pUp = list.length ? list.filter(i => i.truth === "up").length / list.length : 0;
    const pDn = list.length ? list.filter(i => i.truth === "down").length / list.length : 0;
    const fair = op.length ? op.reduce((a, it) => a + (modelDir(it, m) > 0 ? pUp : pDn), 0) / op.length : 0;
    let R = 0, n = 0, coin = 0, nc = 0;
    for (const it of op) { const t = trade(it, modelDir(it, m), geo); if (t) { R += t.r || 0; n += t.filled ? 1 : 0; }
      const g = it.tr[geo]; if (g) { coin += ((g["1"][0] || 0) + (g["-1"][0] || 0)) / 2; nc++; } }
    const host = document.getElementById("tiles"); host.replaceChildren();
    const tiles = [
      ["Opina", op.length + " de " + list.length, "anclas con dirección de " + MODEL[m]],
      ["Acierto (S4 estricto)", op.length ? pct(hits / op.length) : "—", hits + " aciertos"],
      ["Azar justo", op.length ? pct(fair) : "—", "la misma mezcla de Long y Short, sin saber nada"],
      ["Reglas 1+2", n ? sR(R) : "—", n + " trades · " + (op.length ? sR(R / op.length) + " por ancla" : "")],
      ["Moneda con Reglas 1+2", nc ? sR(coin / nc) : "—", "R por ancla eligiendo la dirección al azar"],
    ];
    for (const t of tiles) { const d = el("div", "tile"); d.append(el("span", "label", t[0]), el("span", "value", t[1]), el("span", "note", t[2])); host.appendChild(d); }
  }

  const VCLASS = { hit: "v-hit", miss: "v-miss", none: "v-none" }, VWORD = { hit: "✓ acierta", miss: "✗ falla", none: "no opina" };
  function renderRows() {
    const m = fModel.value, geo = fGeo.value, body = document.getElementById("rows"); body.replaceChildren();
    list.forEach((it, i) => {
      const d = modelDir(it, m), v = verdict(it, d), t = trade(it, d, geo), tr = el("tr");
      tr.tabIndex = -1; tr.dataset.i = i;
      tr.append(el("td", null, fmtDT(it.t)), el("td", null, it.sym), el("td", null, it.has ? "con análisis" : "sin análisis"),
        el("td", null, dirWord(it.p0) + (it.p0s ? " · " + STR[it.p0s] : "")),
        el("td", null, it.p2q == null ? "—" : dirWord(it.p2) + " (" + (it.p2q > 0 ? "+" : "") + it.p2q + ")"),
        el("td", null, truthWord[it.truth]), el("td", VCLASS[v], VWORD[v]),
        el("td", "n", !t ? "—" : !t.filled ? "sin llenar" : sR(t.r)));
      tr.addEventListener("click", () => select(i, false));
      body.appendChild(tr);
    });
  }

  function select(i, scroll) {
    const rows = document.getElementById("rows").children;
    if (rows[sel]) rows[sel].setAttribute("aria-selected", "false");
    sel = Math.max(0, Math.min(list.length - 1, i));
    document.getElementById("detail").hidden = !list.length;
    if (!list.length) return;
    rows[sel].setAttribute("aria-selected", "true");
    if (scroll) rows[sel].scrollIntoView({ block: "nearest" });
    renderDetail();
  }

  /* Detalle */
  let tf = "1H", view = null, hover = null;
  const tabs = document.getElementById("tabs");
  ["1H", "4H"].forEach(name => { const b = el("button", null, name); b.type = "button"; b.setAttribute("aria-pressed", String(name === tf));
    b.addEventListener("click", () => { tf = name; hover = null; [...tabs.children].forEach(x => x.setAttribute("aria-pressed", String(x.textContent === tf))); draw(); }); tabs.appendChild(b); });
  document.getElementById("after").addEventListener("change", () => draw());
  document.getElementById("orders").addEventListener("change", () => draw());
  document.getElementById("prev").addEventListener("click", () => select(sel - 1, true));
  document.getElementById("next").addEventListener("click", () => select(sel + 1, true));
  document.addEventListener("keydown", e => {
    if (e.target.tagName === "SELECT" || e.target.tagName === "INPUT") return;
    if (e.key === "j" || e.key === "ArrowDown") { select(sel + 1, true); e.preventDefault(); }
    if (e.key === "k" || e.key === "ArrowUp") { select(sel - 1, true); e.preventDefault(); }
  });

  function orderLevels(it, d, geo) {
    const g = (D.geometry[geo] || {})[it.sym]; if (!d || !g) return null;
    const S = it.s, evp = S + d * g[0] * it.atr, si = S - d * g[1] * it.atr, E = (evp + D.rr * si) / (1 + D.rr);
    const entry = (S + E) / 2, R = Math.abs(entry - si);
    return { entry: entry, sl: si, tp1: entry + d * R, tp2: evp };
  }

  function renderDetail() {
    const it = list[sel], m = fModel.value, geo = fGeo.value, d = modelDir(it, m), v = verdict(it, d);
    document.getElementById("d-eyebrow").textContent = (sel + 1) + " de " + list.length + " · " + (it.has ? "día con análisis tuyo (control)" : "día sin análisis tuyo");
    document.getElementById("t-det").textContent = it.sym + " · " + fmtLong(it.t);
    document.getElementById("prev").disabled = sel === 0; document.getElementById("next").disabled = sel === list.length - 1;
    document.getElementById("d-sub").textContent = "Precio de partida " + nf(2).format(it.s) + " · ATR14 4H " + nf(2).format(it.atr) +
      " · niveles en " + nf(2).format(it.s + it.atr) + " y " + nf(2).format(it.s - it.atr) + ".";
    const t = trade(it, d, geo);
    const tiles = [
      ["P0 O2-v1.0", dirWord(it.p0) + (it.p0s ? " · " + STR[it.p0s] : ""), VWORD[verdict(it, it.p0)]],
      ["P2 D600", it.p2q == null ? "Sin valor" : dirWord(it.p2) + " (" + (it.p2q > 0 ? "+" : "") + it.p2q + ")",
        it.p2q == null ? it.p2st : "suma " + (it.p2r > 0 ? "+" : "") + nf(2).format(it.p2r) + " · " + VWORD[verdict(it, it.p2)]],
      ["El precio", truthWord[it.truth], it.h != null && it.truth !== "none" ? "tocó a las " + nf(1).format(it.h) + " h" : "en la ventana de " + D.window_h + " h"],
      ["Reglas 1+2 · " + MODEL[m], !d ? "Sin trade" : !t ? "—" : !t.filled ? "Sin llenar" : sR(t.r),
        !d ? "el modelo no opina" : !t ? "" : !t.filled ? "el precio no volvió a la entrada" : "salida: " + (exitWord[t.exit] || t.exit)],
    ];
    const host = document.getElementById("d-tiles"); host.replaceChildren();
    for (const x of tiles) { const e = el("div", "tile"); e.append(el("span", "label", x[0]), el("span", "value", x[1]), el("span", "note", x[2])); host.appendChild(e); }
    document.getElementById("d-note").textContent = !d
      ? MODEL[m] + " no opina en este análisis: no hay bias que medir ni orden que colocar."
      : "Bias de " + MODEL[m] + ": " + dirWord(d) + ". " + (v === "hit" ? "El precio tocó primero el nivel de su lado: acierta." : it.truth === "none" ? "El precio no tocó ningún nivel en 48 h: falla." : "El precio tocó primero el nivel contrario: falla.") +
        " La orden de las Reglas 1+2 usa " + (geo === "atr" ? "niveles simétricos a ±1 ATR" : "tu geometría típica en " + it.sym) + ".";
    hover = null; draw();
  }

  const chart = document.getElementById("chart"), tip = document.getElementById("tip"), box = document.getElementById("chart-box");
  function niceTicks(lo, hi, count) {
    const span = hi - lo, step0 = span / count, mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map(x => x * mag).find(s => s >= step0);
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v); return out;
  }
  function draw() {
    if (!list.length) return;
    const it = list[sel], c = it.charts[tf];
    if (!c) { chart.replaceChildren(); return; }
    const m = fModel.value, d = modelDir(it, m), nb = c.n_before, showAfter = document.getElementById("after").checked;
    const last = showAfter ? c.bars.length - 1 : nb - 1, idx = []; for (let i = 0; i <= last; i++) idx.push(i);
    const W = Math.max(300, box.clientWidth), H = chart.clientHeight || 420;
    const mg = { l: 56, r: 130, t: 16, b: 26 }, pw = W - mg.l - mg.r, ph = H - mg.t - mg.b;
    let lo = Infinity, hi = -Infinity;
    for (const i of idx) { const b = c.bars[i]; lo = Math.min(lo, b[3], c.ema20[i], c.ema100[i]); hi = Math.max(hi, b[2], c.ema20[i], c.ema100[i]); }
    const up = it.s + it.atr, dn = it.s - it.atr;
    const levels = [["Nivel alto", up, d > 0 ? "var(--hit)" : d < 0 ? "var(--miss)" : "var(--muted)"],
                    ["Nivel bajo", dn, d < 0 ? "var(--hit)" : d > 0 ? "var(--miss)" : "var(--muted)"]];
    const ord = document.getElementById("orders").checked ? orderLevels(it, d, fGeo.value) : null;
    if (ord) [["Entrada", ord.entry], ["Stop", ord.sl], ["TP1", ord.tp1], ["TP2", ord.tp2]].forEach(x => levels.push([x[0], x[1], "var(--ink-2)", true]));
    for (const l of levels) { lo = Math.min(lo, l[1]); hi = Math.max(hi, l[1]); }
    const padv = (hi - lo) * 0.05 || 1; lo -= padv; hi += padv;
    const step = pw / idx.length, X = k => mg.l + step * (k + 0.5), Y = v => mg.t + (hi - v) / (hi - lo) * ph;
    view = { c: c, idx: idx, X: X, step: step, m: mg, W: W };
    chart.setAttribute("viewBox", "0 0 " + W + " " + H);
    chart.setAttribute("aria-label", "Velas de " + tf + " de " + it.sym + " alrededor del ancla, con los niveles y el bias " + dirWord(d) + ".");
    const g = [];
    for (const v of niceTicks(lo, hi, 5)) {
      g.push(svg("line", { x1: mg.l, x2: mg.l + pw, y1: Y(v), y2: Y(v), stroke: "var(--grid)", "stroke-width": 1 }));
      const t = svg("text", { x: mg.l - 8, y: Y(v) + 4, "text-anchor": "end" }); t.textContent = nf(0).format(v); g.push(t);
    }
    g.push(svg("line", { x1: mg.l, x2: mg.l + pw, y1: mg.t + ph, y2: mg.t + ph, stroke: "var(--axis)", "stroke-width": 1 }));
    const anchorX = mg.l + step * nb;
    if (showAfter && c.bars.length > nb) {
      g.push(svg("rect", { x: anchorX, y: mg.t, width: mg.l + pw - anchorX, height: ph, fill: "var(--future)" }));
      const t = svg("text", { x: anchorX + 6, y: mg.t + 12 }); t.textContent = "Después del análisis"; g.push(t);
      const end48 = it.t + D.window_h * 3600e3, k48 = idx.findIndex(i => c.bars[i][0] >= end48);
      if (k48 > 0) { const x48 = mg.l + step * k48; g.push(svg("line", { x1: x48, x2: x48, y1: mg.t, y2: mg.t + ph, stroke: "var(--axis)", "stroke-dasharray": "2 3" }));
        const t2 = svg("text", { x: x48 + 4, y: mg.t + ph - 6 }); t2.textContent = "48 h"; g.push(t2); }
    }
    g.push(svg("line", { x1: anchorX, x2: anchorX, y1: mg.t, y2: mg.t + ph, stroke: "var(--axis)", "stroke-width": 1 }));
    const at = svg("text", { x: anchorX - 6, y: mg.t + 12, "text-anchor": "end" }); at.textContent = fmtTime(it.t); g.push(at);
    const every = Math.ceil(idx.length / Math.max(2, Math.min(6, Math.floor(pw / 110))));
    idx.forEach((i, k) => { if (k % every) return; const t = svg("text", { x: k === 0 ? mg.l : X(k), y: H - 8, "text-anchor": k === 0 ? "start" : "middle" }); t.textContent = fmtShort(c.bars[i][0]); g.push(t); });
    const bw = Math.max(1, Math.min(10, step * 0.62));
    idx.forEach((i, k) => {
      const b = c.bars[i], x = X(k), upBar = b[4] >= b[1], grp = svg("g", i >= nb ? { opacity: 0.55 } : {});
      grp.appendChild(svg("line", { x1: x, x2: x, y1: Y(b[2]), y2: Y(b[3]), stroke: "var(--wick)", "stroke-width": 1 }));
      const top = Y(Math.max(b[1], b[4])), h = Math.max(1, Math.abs(Y(b[1]) - Y(b[4])));
      grp.appendChild(svg("rect", { x: x - bw / 2, y: top, width: bw, height: h, rx: Math.min(1.5, bw / 4), fill: upBar ? "var(--candle-up)" : "var(--candle-down)", stroke: upBar ? "var(--candle-up-edge)" : "none", "stroke-width": upBar ? 1 : 0 }));
      g.push(grp);
    });
    for (const [key, color] of [["ema20", "var(--ema20)"], ["ema100", "var(--ema100)"], ["ema200", "var(--ema200)"]]) {
      const pts = idx.map((i, k) => [X(k), c[key][i]]).filter(p => p[1] >= lo && p[1] <= hi);
      if (pts.length < 2) continue;
      g.push(svg("path", { d: pts.map((p, k) => (k ? "L" : "M") + p[0].toFixed(1) + " " + Y(p[1]).toFixed(1)).join(" "), fill: "none", stroke: color, "stroke-width": 2, "stroke-linejoin": "round", opacity: 0.9 }));
    }
    const labels = [];
    for (const l of levels) {
      g.push(svg("line", { x1: l[3] ? anchorX : mg.l, x2: mg.l + pw, y1: Y(l[1]), y2: Y(l[1]), stroke: l[2], "stroke-width": l[3] ? 1 : 1.5, "stroke-dasharray": l[3] ? "3 3" : "6 4" }));
      labels.push({ y: Y(l[1]), text: l[0] + " " + nf(0).format(l[1]) });
    }
    labels.sort((a, b) => a.y - b.y); let lastY = -Infinity;
    for (const lb of labels) { const y = Math.max(lb.y + 4, lastY + 13); lastY = y; const t = svg("text", { x: mg.l + pw + 6, y: y, class: "elabel" }); t.textContent = lb.text; g.push(t); }
    if (d) { const arrow = svg("text", { x: anchorX + 6, y: Y(it.s) + (d > 0 ? -8 : 16), class: "elabel", "font-weight": 600 });
      arrow.textContent = (d > 0 ? "▲ " : "▼ ") + dirWord(d); arrow.setAttribute("fill", "var(--ink)"); g.push(arrow); }
    g.push(svg("circle", { cx: anchorX, cy: Y(it.s), r: 3.5, fill: "var(--ink)" }));
    g.push(svg("line", { id: "cross", x1: 0, x2: 0, y1: mg.t, y2: mg.t + ph, stroke: "var(--muted)", "stroke-width": 1, visibility: "hidden" }));
    chart.replaceChildren.apply(chart, g);
    if (hover !== null) showHover(hover);
  }
  function showHover(k) {
    if (!view) return;
    k = Math.max(0, Math.min(view.idx.length - 1, k)); hover = k;
    const c = view.c, i = view.idx[k], b = c.bars[i], x = view.X(k), cross = document.getElementById("cross");
    cross.setAttribute("x1", x); cross.setAttribute("x2", x); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(el("div", "when", fmtShort(b[0]) + (i >= c.n_before ? " · después del análisis" : "")),
      el("div", "big", nf(2).format(b[4]) + " cierre"),
      el("div", null, "Ap. " + nf(2).format(b[1]) + " · Máx. " + nf(2).format(b[2]) + " · Mín. " + nf(2).format(b[3])),
      el("div", null, "EMA 20 " + nf(1).format(c.ema20[i]) + " · 100 " + nf(1).format(c.ema100[i]) + " · 200 " + nf(1).format(c.ema200[i])));
    tip.hidden = false;
    const left = x * (box.clientWidth / view.W), tw = tip.offsetWidth;
    tip.style.left = (left + 14 + tw > box.clientWidth ? left - tw - 14 : left + 14) + "px"; tip.style.top = "12px";
  }
  chart.addEventListener("pointermove", e => { if (!view) return; const r = chart.getBoundingClientRect(); showHover(Math.floor(((e.clientX - r.left) * (view.W / r.width) - view.m.l) / view.step)); });
  chart.addEventListener("pointerleave", () => { hover = null; tip.hidden = true; const cr = document.getElementById("cross"); if (cr) cr.setAttribute("visibility", "hidden"); });
  chart.addEventListener("keydown", e => {
    const start = hover === null ? list[sel].charts[tf].n_before - 1 : hover;
    if (e.key === "ArrowLeft") { showHover(start - 1); e.preventDefault(); e.stopPropagation(); }
    if (e.key === "ArrowRight") { showHover(start + 1); e.preventDefault(); e.stopPropagation(); }
  });

  for (const f of [fSym, fDays, fModel, fRes, fGeo]) f.addEventListener("change", () => apply(list[sel] ? list[sel].sym + list[sel].t : null));
  document.getElementById("meta").textContent = D.items.length + " análisis medibles de " + D.total_anchors + " anclas (el resto cae con el mercado cerrado o sin velas suficientes) · fuente " + D.source;
  document.getElementById("generated").textContent = "Generado por blast_master el " + D.generated_at + ". Tiene datos de tu journal: no se comparte ni se sube a git.";
  apply(null);
  if (window.ResizeObserver) new ResizeObserver(() => draw()).observe(box); else window.addEventListener("resize", draw);
})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
