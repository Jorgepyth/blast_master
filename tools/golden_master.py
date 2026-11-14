"""
tools/golden_master.py — golden master del programa automático (spec 003, T67; RF-61; plan.md §2.6).

Antes de la primera orden en `confirm`, el programa de MetaTrader tiene que reproducir en el probador de estrategias el
resultado de la simulación del sistema sobre los análisis históricos. Tres pasos, uno por activo de MetaTrader:

1. `--schedule --symbol XAUUSD --login <cuenta>`: los análisis guardados de las cuentas reales (solo lectura), desde que
   el banco tiene velas de 1 minuto. A cada uno se le arma el plan con las funciones de producción (`core/order_plan`:
   dirección, niveles, objetivos) y la entrada del banco al guardar. Los que el sistema no opera (retroactivos, Choppy,
   sin niveles, niveles contra la dirección) quedan fuera, con su motivo. Las órdenes van a `tester/golden/<plan>.txt`,
   cada una con `send_at_server`: la hora del servidor en que se guardó el análisis. Solo en la carpeta del probador.
2. En el probador, el programa con la entrada `InpTesterGolden` suelta cada orden a `instructions/` cuando llega su
   hora, y la orden sigue el camino de siempre (verificaciones de RF-28, colocación, gestión). El probador del activo
   del gráfico, en "1 minute OHLC", desde la fecha que imprime el paso 1.
3. `--compare --symbol XAUUSD --end <hora del servidor del fin de la prueba>`: los eventos del probador contra la
   simulación, mitad por mitad. La simulación recorre las velas de 1 minuto del banco con los mismos cuatro precios que
   el probador en "1 minute OHLC" (apertura, mínimo, máximo y cierre si la vela sube; apertura, máximo, mínimo y cierre
   si baja; a los 0, 20, 40 y 59 segundos), desde el llenado y con los niveles que quedaron en el servidor. La mitad A
   sale por el stop o por su objetivo; la B, por el stop, por el objetivo final o, cuando la A se cerró por su
   objetivo, por el stop en la entrada desde el precio siguiente (el programa lo mueve en el segundo siguiente; RF-30).
   En una compra los cierres van con el precio de venta, el de las velas: tiene que dar igual. En una venta van con el
   precio de compra, que el banco no tiene: un toque que cae dentro del spread puede dar distinto. Se prueba con un
   spread entre 0 y `IN_SPREAD_MARGIN` del activo; si así coincide, el caso queda como `touch_within_spread`. Una vela
   sin dirección (apertura = cierre) en el momento de una decisión deja el orden de sus precios sin saber: queda
   `candle_without_direction`. El resto es `difference`.

   Escribe `tester/golden_comparison.csv` (con ids de análisis: fuera del repo, plan §2.6) y el resumen sin ids en
   `specs/003-ordenes-mt5/exploracion/golden_master_<fecha>.md`. Sale con 1 si no hay eventos del probador y con 2 si
   queda alguna `difference`.
4. `--approve`: con las comparaciones de todos los activos y ninguna `difference` ni orden sin resultado, deja
   `golden_master_passed` en el registro de control (RF-61, T37b): desde ahí `confirm` y `auto` pueden enviar.

Las horas del probador son las del servidor (`TimeGMT()` es la hora del servidor), escritas como si fueran UTC, como en
`tools/ea_scenarios.py`. El banco está en hora de Guatemala; el servidor, en UTC+2 o UTC+3 según `BROKER_DST_RULE`.
"""
import argparse
import bisect
import csv
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, Iterator, List, Mapping, NamedTuple, Optional, Sequence, Tuple

import config.auto_resolution as ar_cfg
from config.contract_specs import CONTRACT_SPECS
from config.execution import CONFIG, plan_number_for
from core import order_plan
from core.execution_rules import GUATEMALA
from core.outcome_metrics import analysis_anchor
from tools.ea_scenarios import clear, tester_channel
from tools.execution_channel import FileChannel, Instruction, instruction_fields, utc_text
from tools.p2_bank_v2 import dst_transition_dates

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLDEN_DIR = "golden"
GOLDEN_ACCOUNT_KEY = "998"            # números de plan del golden master: 998000001, ... (ninguna cuenta del diario)
SEND_AT_KEY = "send_at_server"
COMPARISON_FILE = "golden_comparison.csv"
BROKER_BASE_UTC_OFFSET_H = 2          # el servidor en invierno (status.json del banco: base_utc_offset 2.0)
TICK_OFFSETS_S = (0, 20, 40, 59)
# Cota del spread de una venta al cerrar, en precio: los toques más cerca que esto pueden dar distinto en el probador.
IN_SPREAD_MARGIN = {"XAUUSD": Decimal("0.5"), "BTCUSD": Decimal("30"), "US500": Decimal("1.0"),
                    "USTEC": Decimal("3.0")}

OPEN = "open"
CLOSE_KINDS = ("stop", "first_target", "final_target", "breakeven_missed", "protection_failed", "stop_out")
MATCH, IN_SPREAD, NO_DIRECTION, DIFFERENCE = "match", "touch_within_spread", "candle_without_direction", "difference"
NOT_PLACED, REJECTED, NO_RESULT = "not_placed", "rejected", "no_tester_result"
AFTER_THE_TEST = "after_the_test"      # el análisis se guardó después del fin de la prueba: no se compara
FAILING = (DIFFERENCE, NO_RESULT)


# --- horas ------------------------------------------------------------------------------------------------------------

def server_offset(moment_utc: datetime) -> timedelta:
    start, end = dst_transition_dates(moment_utc.year, ar_cfg.BROKER_DST_RULE)
    return timedelta(hours=BROKER_BASE_UTC_OFFSET_H + (1 if start <= moment_utc.date() < end else 0))


def gt_to_server(moment_gt: datetime) -> datetime:
    """Hora de Guatemala sin zona → hora del servidor sin zona."""
    utc = moment_gt.replace(tzinfo=GUATEMALA).astimezone(timezone.utc).replace(tzinfo=None)
    return utc + server_offset(utc)


def server_to_gt(moment_server: datetime) -> datetime:
    utc = moment_server - server_offset(moment_server - timedelta(hours=BROKER_BASE_UTC_OFFSET_H))
    return utc.replace(tzinfo=timezone.utc).astimezone(GUATEMALA).replace(tzinfo=None)


def as_tester_utc(moment_server: datetime) -> datetime:
    """La hora del servidor como la ve el programa en el probador (escrita como UTC)."""
    return moment_server.replace(tzinfo=timezone.utc)


# --- datos (solo lectura) ---------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Analysis:
    trade_id: str
    account_key: str
    asset: str
    market_bias: str
    validation: Optional[Decimal]
    invalidation: Optional[Decimal]
    created_at: datetime                 # Guatemala, sin zona
    analysis_start_time: Optional[datetime]
    is_backdated: bool


def _time(text: Optional[str]) -> Optional[datetime]:
    return None if text in (None, "") else datetime.fromisoformat(str(text))


def _decimal(value) -> Optional[Decimal]:
    return None if value is None else Decimal(str(value))


def read_analyses(data_dir: str, accounts: Mapping[str, str]) -> List[Analysis]:
    """Los análisis de las cuentas, con columnas explícitas y la DB abierta en solo lectura."""
    out = []
    for key, name in accounts.items():
        path = os.path.join(data_dir, name)
        if not os.path.exists(path):
            continue
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            rows = con.execute("SELECT id, asset, market_bias, edge_validation_price, structural_invalidation, "
                               "created_at, analysis_start_time, is_backdated FROM unified_department").fetchall()
        finally:
            con.close()
        out += [Analysis(r[0], key, r[1], r[2], _decimal(r[3]), _decimal(r[4]), _time(r[5]), _time(r[6]),
                         bool(r[7])) for r in rows if r[5]]
    return out


class Bar(NamedTuple):
    time: datetime                       # apertura, Guatemala sin zona
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def read_bars(bank_root: str, symbol: str) -> List[Bar]:
    """Las velas de 1 minuto del banco de un activo (precio de venta, hora de Guatemala)."""
    with open(os.path.join(bank_root, symbol, "1M.csv"), newline="", encoding="utf-8") as f:
        bars = [Bar(datetime.fromisoformat(r["time"]), Decimal(r["open"]), Decimal(r["high"]), Decimal(r["low"]),
                    Decimal(r["close"])) for r in csv.DictReader(f)]
    return sorted(bars)


def close_before(bars: Sequence[Bar], moment: datetime) -> Optional[Decimal]:
    """El cierre de la última vela ya cerrada en `moment`."""
    i = bisect.bisect_right([b.time for b in bars], moment - timedelta(minutes=1))
    return bars[i - 1].close if i else None


# --- paso 1: el calendario --------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Scheduled:
    analysis: Analysis
    reason: Optional[str]                # None: va al probador
    plan_number: Optional[int] = None
    side: Optional[str] = None
    entry: Optional[Decimal] = None
    stop: Optional[Decimal] = None
    tp_a: Optional[Decimal] = None
    tp_b: Optional[Decimal] = None
    send_at_server: Optional[datetime] = None
    symbol: Optional[str] = None                 # el símbolo de MetaTrader (para el calendario de varios activos)
    volume_half: Optional[Decimal] = None        # con tamaño por riesgo; sin él, el lote mínimo


def build_schedule(analyses: Sequence[Analysis], bars: Sequence[Bar], symbol: str,
                   symbol_map: Optional[Mapping[str, str]] = None,
                   sizing: Optional[Tuple[Decimal, Decimal]] = None) -> List[Scheduled]:
    """Los análisis del activo, en orden de guardado: los que el sistema opera con su plan, y el resto con su motivo.
    `sizing`: (balance, % de riesgo): el tamaño de cada orden como lo calcula blast_master (`order_plan.compute_size`,
    el 1% con las dos mitades iguales y redondeado hacia abajo) sobre ese balance fijo; sin él, el lote mínimo."""
    symbol_map = ar_cfg.MT5_SYMBOL_MAP if symbol_map is None else symbol_map
    mine = sorted((a for a in analyses if symbol_map.get(a.asset) == symbol), key=lambda a: (a.created_at, a.trade_id))
    out, n = [], 0
    for a in mine:
        if a.is_backdated:
            out.append(Scheduled(a, "backdated"))
            continue
        entry = close_before(bars, a.created_at)
        if entry is None:
            out.append(Scheduled(a, "before_the_bank"))
            continue
        check = order_plan.check_direction_and_levels(a.market_bias, a.validation, a.invalidation, entry)
        if check.reason is not None:
            out.append(Scheduled(a, check.reason))
            continue
        targets = order_plan.compute_targets(check.direction, entry, a.validation, a.invalidation)
        half = None
        if sizing is not None:
            spec = CONTRACT_SPECS[symbol]
            size = order_plan.compute_size(entry, targets.stop, balance=sizing[0], risk_pct=sizing[1],
                                           contract_size=spec["contract_size"], commission_per_lot=Decimal("0"),
                                           min_volume=spec["min_volume"], volume_step=spec["volume_step"])
            if size.reason is not None:
                out.append(Scheduled(a, size.reason))
                continue
            half = size.volume_half
        n += 1
        out.append(Scheduled(a, None, plan_number_for(GOLDEN_ACCOUNT_KEY, n), check.direction, entry, targets.stop,
                             targets.tp_a, targets.tp_b, gt_to_server(a.created_at), symbol, half))
    return out


def build_backtest_schedule(analyses: Sequence[Analysis], bars_by_symbol: Mapping[str, Sequence[Bar]],
                            sizing: Tuple[Decimal, Decimal],
                            symbol_map: Optional[Mapping[str, str]] = None) -> List[Scheduled]:
    """Los cuatro activos en un solo calendario, con tamaño por riesgo, en orden de fecha de guardado: los planes se
    numeran de nuevo en ese orden, porque el programa suelta las órdenes por número de plan (RF-61, T67)."""
    placed, left = [], []
    for symbol, bars in bars_by_symbol.items():
        for item in build_schedule(analyses, bars, symbol, symbol_map, sizing):
            (placed if item.reason is None else left).append(item)
    placed.sort(key=lambda i: (i.send_at_server, i.analysis.trade_id))
    placed = [replace(i, plan_number=plan_number_for(GOLDEN_ACCOUNT_KEY, n)) for n, i in enumerate(placed, 1)]
    return placed + left


def instruction_for(item: Scheduled, symbol: str, login: str) -> Instruction:
    """La orden de un análisis para el probador. Los límites son amplios a propósito: el golden master prueba la
    gestión, no el tamaño ni los topes (que tienen sus tests)."""
    spec = CONTRACT_SPECS[symbol]
    send = as_tester_utc(item.send_at_server)
    anchor = as_tester_utc(gt_to_server(analysis_anchor(item.analysis.analysis_start_time, item.analysis.created_at,
                                                        item.analysis.is_backdated)))
    return Instruction(
        plan_number=item.plan_number, trade_id=item.analysis.trade_id, account_login=login, symbol=symbol,
        side=item.side, volume_half=item.volume_half or spec["min_volume"], stop=item.stop, tp_a=item.tp_a,
        tp_b=item.tp_b,
        level_validation=item.analysis.validation, level_invalidation=item.analysis.invalidation, anchor_utc=anchor,
        saved_utc=send, risk_pct=Decimal("100"), balance_used=Decimal("10000.00"), caps_checked_utc=send,
        spread_max_price=Decimal("1000000"), spread_max_pct_of_risk=Decimal("100"), max_exposed_analyses=1000,
        risk_cap_tolerance=Decimal("0"), commission_per_lot=Decimal("0"), contract_size=spec["contract_size"],
        volume_min=spec["min_volume"], volume_step=spec["volume_step"],
        protection_timeout_s=CONFIG.protection_timeout_s)


def write_schedule(common_files_dir: str, schedule: Sequence[Scheduled], symbol: Optional[str], login: str) -> List[str]:
    """Las órdenes en `tester/golden/`, después de vaciar la corrida anterior. Devuelve qué escribió. Sin `symbol`, el
    calendario es de varios activos y cada orden lleva el suyo."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    shutil.rmtree(os.path.join(channel.root, GOLDEN_DIR), ignore_errors=True)
    placed = [s for s in schedule if s.reason is None]
    for item in placed:
        send = as_tester_utc(item.send_at_server)
        fields = instruction_fields(instruction_for(item, symbol or item.symbol, login), written_utc=send,
                                    expires_utc=send + timedelta(seconds=CONFIG.instruction_max_age_s))
        fields[SEND_AT_KEY] = utc_text(send)
        channel.write_message(f"{GOLDEN_DIR}/{item.plan_number}", fields)
    left = {}
    for s in schedule:
        if s.reason is not None:
            left[s.reason] = left.get(s.reason, 0) + 1
    lines = [f"{symbol or 'ALL'}: {len(placed)} orders in {GOLDEN_DIR}/, {sum(left.values())} analyses left out "
             f"({', '.join(f'{k} {v}' for k, v in sorted(left.items())) or 'none'})"]
    if placed:
        lines.append(f"strategy tester: {symbol or 'any of the symbols'}, 1 minute OHLC, from "
                     f"{placed[0].send_at_server:%Y.%m.%d} to a day after today, input InpTesterGolden = true")
    return lines


def read_schedule(common_files_dir: str) -> Dict[int, Dict[str, str]]:
    """Las órdenes que quedaron en `tester/golden/`, por número de plan."""
    channel = tester_channel(common_files_dir)
    folder = os.path.join(channel.root, GOLDEN_DIR)
    out = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith(".txt"):
            fields = channel.read_message(f"{GOLDEN_DIR}/{name[:-4]}")
            if fields is not None:
                out[int(fields["plan_number"])] = fields
    return out


# --- paso 3: la simulación y la comparación ---------------------------------------------------------------------------

class Tick(NamedTuple):
    at: datetime                         # Guatemala, sin zona
    price: Decimal                       # precio de venta
    no_direction: bool                   # vela con apertura = cierre: el orden de sus precios no se sabe


def ticks(bar: Bar) -> Iterator[Tick]:
    """Los cuatro precios de una vela en "1 minute OHLC" del probador."""
    middle = (bar.low, bar.high) if bar.close > bar.open else (bar.high, bar.low)
    for offset, price in zip(TICK_OFFSETS_S, (bar.open,) + middle + (bar.close,)):
        yield Tick(bar.time + timedelta(seconds=offset), price, bar.close == bar.open)


class HalfOutcome(NamedTuple):
    kind: str                            # OPEN o el evento de cierre
    price: Optional[Decimal] = None


def replay(side: str, entry: Decimal, stop: Decimal, tp_a: Decimal, tp_b: Decimal, bars: Sequence[Bar], *,
           after: datetime, end: Optional[datetime], spread: Decimal = Decimal("0")
           ) -> Tuple[Dict[str, HalfOutcome], bool]:
    """Las dos mitades desde `after` (el llenado) hasta `end` (el fin de la prueba), en hora de Guatemala. Devuelve los
    resultados y si alguna decisión cayó en una vela sin dirección. `spread`: se suma al precio de una venta."""
    buy = side == order_plan.BUY
    stops = {"A": stop, "B": stop}
    targets = {"A": tp_a, "B": tp_b}
    result: Dict[str, HalfOutcome] = {}
    unsure = False
    start = bisect.bisect_left([b.time for b in bars], after.replace(second=0, microsecond=0))
    for bar in bars[start:]:
        for tick in ticks(bar):
            if tick.at <= after:
                continue
            if end is not None and tick.at >= end:
                return {h: result.get(h, HalfOutcome(OPEN)) for h in "AB"}, unsure
            x = tick.price if buy else tick.price + spread
            closed_a = False
            for half in "AB":
                if half in result:
                    continue
                if (x <= stops[half]) if buy else (x >= stops[half]):
                    result[half] = HalfOutcome("stop", stops[half])
                elif (x >= targets[half]) if buy else (x <= targets[half]):
                    result[half] = HalfOutcome("first_target" if half == "A" else "final_target", targets[half])
                    closed_a = half == "A"
                else:
                    continue
                unsure = unsure or tick.no_direction
            if closed_a and "B" not in result:
                if (x > entry) if buy else (x < entry):
                    stops["B"] = entry
                else:
                    result["B"] = HalfOutcome("breakeven_missed", x)
            if len(result) == 2:
                return result, unsure
    return {h: result.get(h, HalfOutcome(OPEN)) for h in "AB"}, unsure


@dataclass
class TesterOutcome:
    plan_number: int
    not_placed: Optional[str] = None
    rejected: Tuple[str, ...] = ()
    fills: Optional[Dict[str, Mapping[str, str]]] = None
    fill_at: Optional[datetime] = None   # hora del servidor, sin zona
    closes: Optional[Dict[str, HalfOutcome]] = None


def tester_outcomes(common_files_dir: str) -> Dict[int, TesterOutcome]:
    """Lo que dejó el programa en los eventos del probador, por plan."""
    out: Dict[int, TesterOutcome] = {}
    for e in sorted(tester_channel(common_files_dir).read_events().events, key=lambda e: e.at_utc):
        if e.plan_number is None:
            continue
        o = out.setdefault(e.plan_number, TesterOutcome(e.plan_number, fills={}, closes={}))
        if e.kind == "not_placed":
            o.not_placed = e.fields.get("reason")
        elif e.kind == "rejected":
            o.rejected += (e.fields.get("reason", ""),)
        elif e.kind == "filled" and e.half in ("A", "B"):
            o.fills[e.half] = e.fields
            o.fill_at = o.fill_at or e.at_utc.replace(tzinfo=None)
        elif e.half in ("A", "B") and e.half not in o.closes and (
                e.kind in CLOSE_KINDS or (e.kind == "manual_intervention" and e.fields.get("action") == "close")):
            o.closes[e.half] = HalfOutcome(e.kind, Decimal(e.fields["price"]) if e.fields.get("price") else None)
    return out


@dataclass
class Comparison:
    plan_number: int
    trade_id: str
    symbol: str
    side: str
    send_at_server: str
    status: str
    detail: str = ""
    tester: str = ""
    simulation: str = ""
    r_tester: Optional[Decimal] = None
    r_simulation: Optional[Decimal] = None


def _r(side: str, entry: Decimal, stop: Decimal, halves: Mapping[str, HalfOutcome]) -> Optional[Decimal]:
    """El resultado del análisis en unidades de riesgo: la mitad de cada mitad. `None` si alguna sigue abierta."""
    if any(h.kind == OPEN or h.price is None for h in halves.values()):
        return None
    sign = 1 if side == order_plan.BUY else -1
    unit = abs(entry - stop)
    return sum((sign * (h.price - entry) / unit / 2 for h in halves.values()), Decimal("0")).quantize(Decimal("0.0001"))


def _text(halves: Mapping[str, HalfOutcome]) -> str:
    return " / ".join(f"{h} {o.kind}" + (f" {o.price}" if o.price is not None else "") for h, o in sorted(halves.items()))


def _same(a: Mapping[str, HalfOutcome], b: Mapping[str, HalfOutcome], tolerance: Decimal) -> bool:
    for half in "AB":
        x, y = a.get(half, HalfOutcome(OPEN)), b.get(half, HalfOutcome(OPEN))
        if x.kind != y.kind or (x.price is None) != (y.price is None):
            return False
        if x.price is not None and abs(x.price - y.price) > tolerance:
            return False
    return True


def compare_one(order: Mapping[str, str], outcome: Optional[TesterOutcome], bars: Sequence[Bar], *,
                end_server: Optional[datetime], margin: Decimal, tolerance: Decimal = Decimal("0.001")) -> Comparison:
    side, symbol = order["side"], order["symbol"]
    row = Comparison(int(order["plan_number"]), order["trade_id"], symbol, side, order[SEND_AT_KEY], NO_RESULT)
    send = datetime.strptime(order[SEND_AT_KEY], "%Y-%m-%dT%H:%M:%SZ")
    if outcome is None and end_server is not None and send >= end_server:
        row.status, row.detail = AFTER_THE_TEST, "saved after the end of the test"
        return row
    if outcome is None:
        row.detail = "the program left no event for this order"
        return row
    if outcome.not_placed is not None:
        row.status, row.detail = NOT_PLACED, outcome.not_placed
        return row
    if not outcome.fills:
        row.status, row.detail = REJECTED, ", ".join(outcome.rejected)
        return row
    fill = outcome.fills.get("A") or outcome.fills.get("B")
    entry, stop = Decimal(fill["price"]), Decimal(fill["sl"])
    tp_a = Decimal(outcome.fills["A"]["tp"]) if "A" in outcome.fills else Decimal(order["tp_a"])
    tp_b = Decimal(outcome.fills["B"]["tp"]) if "B" in outcome.fills else Decimal(order["tp_b"])
    after = server_to_gt(outcome.fill_at)
    end = None if end_server is None else server_to_gt(end_server)
    tester = {h: outcome.closes.get(h, HalfOutcome(OPEN)) for h in "AB" if h in outcome.fills}
    simulated, unsure = replay(side, entry, stop, tp_a, tp_b, bars, after=after, end=end)
    simulated = {h: o for h, o in simulated.items() if h in outcome.fills}
    row.tester, row.simulation = _text(tester), _text(simulated)
    row.r_tester, row.r_simulation = _r(side, entry, stop, tester), _r(side, entry, stop, simulated)
    if _same(tester, simulated, tolerance):
        row.status = MATCH
    elif side == order_plan.SELL and any(
            _same(tester, {h: o for h, o in replay(side, entry, stop, tp_a, tp_b, bars, after=after, end=end,
                                                   spread=s)[0].items() if h in outcome.fills}, tolerance)
            for s in (margin / 4, margin / 2, margin)):
        row.status, row.detail = IN_SPREAD, f"matches with a spread of at most {margin}"
    elif unsure:
        row.status, row.detail = NO_DIRECTION, "a decision fell on a candle whose open equals its close"
    else:
        row.status, row.detail = DIFFERENCE, "unexplained: review by hand"
    return row


def compare(common_files_dir: str, bars: Sequence[Bar], symbol: str, *, end_server: Optional[datetime],
            margin: Optional[Decimal] = None) -> List[Comparison]:
    margin = IN_SPREAD_MARGIN.get(symbol, Decimal("0")) if margin is None else margin
    outcomes = tester_outcomes(common_files_dir)
    return [compare_one(order, outcomes.get(plan), bars, end_server=end_server, margin=margin)
            for plan, order in sorted(read_schedule(common_files_dir).items()) if order["symbol"] == symbol]


COLUMNS = ("plan_number", "trade_id", "symbol", "side", "send_at_server", "status", "detail", "tester", "simulation",
           "r_tester", "r_simulation")


def write_comparison(common_files_dir: str, rows: Sequence[Comparison], symbol: str) -> str:
    """Reemplaza las filas del activo en `tester/golden_comparison.csv` y devuelve la ruta."""
    path = os.path.join(tester_channel(common_files_dir).root, COMPARISON_FILE)
    kept = []
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            kept = [r for r in csv.DictReader(f) if r["symbol"] != symbol]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(kept)
        writer.writerows({c: ("" if getattr(r, c) is None else getattr(r, c)) for c in COLUMNS} for r in rows)
    return path


def read_comparison(common_files_dir: str) -> List[Dict[str, str]]:
    path = os.path.join(tester_channel(common_files_dir).root, COMPARISON_FILE)
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def summary(rows: Sequence[Mapping[str, str]], *, today: date) -> str:
    """El resumen para el repo: conteos por activo y motivo, sin ids, fechas ni dirección de los análisis (plan §2.6;
    los datos del diario no van al repo)."""
    symbols = sorted({r["symbol"] for r in rows})
    statuses = (MATCH, IN_SPREAD, NO_DIRECTION, NOT_PLACED, REJECTED, AFTER_THE_TEST, DIFFERENCE, NO_RESULT)
    lines = [f"# Golden master del programa automático ({today.isoformat()})", "",
             "Spec 003, T67 (RF-61). Generado por `python -m tools.golden_master --compare`. Sin ids de análisis: el "
             "detalle está en `Common/Files/BlastMaster/tester/golden_comparison.csv`, fuera del repo.", "",
             "| Activo | " + " | ".join(statuses) + " |", "|---|" + "---|" * len(statuses)]
    for s in symbols:
        mine = [r for r in rows if r["symbol"] == s]
        lines.append(f"| {s} | " + " | ".join(str(sum(r["status"] == st for r in mine)) for st in statuses) + " |")
    failing = [r for r in rows if r["status"] in FAILING]
    lines += ["", f"**Veredicto:** {'pasa' if rows and not failing else 'no pasa'} "
                  f"({len(failing)} casos sin explicar o sin resultado del probador).", "",
              "Casos que no son `match`, por activo y motivo (sin ids, fechas ni dirección: son datos del diario):", ""]
    cases: Dict[Tuple[str, str, str], int] = {}
    for r in rows:
        if r["status"] != MATCH:
            key = (r["symbol"], r["status"], r["detail"])
            cases[key] = cases.get(key, 0) + 1
    lines += [f"- {symbol}: {count} {status}" + (f" ({detail})" if detail else "")
              for (symbol, status, detail), count in sorted(cases.items())] or ["- ninguno"]
    return "\n".join(lines) + "\n"


def approve(rows: Sequence[Mapping[str, str]], symbols: Sequence[str], *, data_dir: Optional[str] = None,
            now_gt: Optional[datetime] = None) -> Dict[str, object]:
    """Deja `golden_master_passed` en el registro de control si están todos los activos y nada falla."""
    from tools.execution_store import CONTROL_GOLDEN_MASTER_PASSED, append_control
    missing = sorted(set(symbols) - {r["symbol"] for r in rows})
    failing = [r for r in rows if r["status"] in FAILING]
    if missing or failing:
        raise ValueError(f"not approved: symbols without a comparison {missing}, {len(failing)} failing cases")
    now_gt = datetime.now(GUATEMALA).replace(tzinfo=None, microsecond=0) if now_gt is None else now_gt
    counts = {st: sum(r["status"] == st for r in rows) for st in sorted({r["status"] for r in rows})}
    return append_control(CONTROL_GOLDEN_MASTER_PASSED, at=now_gt, data_dir=data_dir, symbols=sorted(symbols),
                          counts=counts)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.golden_master")
    step = parser.add_mutually_exclusive_group(required=True)
    step.add_argument("--schedule", action="store_true", help="write the historical orders for the tester")
    step.add_argument("--compare", action="store_true", help="compare the tester events with the simulation")
    step.add_argument("--approve", action="store_true", help="record golden_master_passed in the control log")
    parser.add_argument("--symbol", help="the MetaTrader symbol (XAUUSD, BTCUSD, US500, USTEC), or ALL with --schedule "
                                         "--balance for the four in one backtest")
    parser.add_argument("--balance", type=Decimal, help="with --schedule: size each order by risk on this balance")
    parser.add_argument("--risk-pct", type=Decimal, default=Decimal("1"), help="with --balance: % of the balance at risk")
    parser.add_argument("--login", help="the account number the tester runs with (--schedule)")
    parser.add_argument("--end", help="server time the test ended, 2026-11-04T00:00 (--compare)")
    parser.add_argument("--data-dir", default=ar_cfg.ACCOUNTS_DATA_DIR, help="the journal accounts, read only")
    parser.add_argument("--bank-dir", default=ar_cfg.CANDLE_BANK_DIR, help="the candle bank, read only")
    args = parser.parse_args(argv)
    if not CONFIG.mt5_common_files_dir:
        print("MT5_COMMON_FILES_DIR is not set", file=sys.stderr)
        return 1
    common = CONFIG.mt5_common_files_dir
    if args.approve:
        symbols = sorted(set(ar_cfg.MT5_SYMBOL_MAP.values()))
        entry = approve(read_comparison(common), symbols, data_dir=args.data_dir)
        print(f"golden_master_passed recorded at {entry['at']}: {entry['counts']}")
        return 0
    if not args.symbol:
        parser.error("--symbol is required")
    if args.schedule and args.symbol == "ALL":
        if not args.login or args.balance is None:
            parser.error("--login and --balance are required with --symbol ALL")
        symbols = sorted(set(ar_cfg.MT5_SYMBOL_MAP.values()))
        schedule = build_backtest_schedule(read_analyses(args.data_dir, ar_cfg.REAL_ACCOUNTS),
                                           {s: read_bars(args.bank_dir, s) for s in symbols},
                                           (args.balance, args.risk_pct))
        print("\n".join(write_schedule(common, schedule, None, args.login)))
        return 0
    bars = read_bars(args.bank_dir, args.symbol)
    if args.schedule:
        if not args.login:
            parser.error("--login is required with --schedule")
        sizing = None if args.balance is None else (args.balance, args.risk_pct)
        schedule = build_schedule(read_analyses(args.data_dir, ar_cfg.REAL_ACCOUNTS), bars, args.symbol, sizing=sizing)
        print("\n".join(write_schedule(common, schedule, args.symbol, args.login)))
        return 0
    end = datetime.strptime(args.end, "%Y-%m-%dT%H:%M") if args.end else None
    rows = compare(common, bars, args.symbol, end_server=end)
    if not tester_outcomes(common):
        print("no tester events: run the strategy tester first", file=sys.stderr)
        return 1
    path = write_comparison(common, rows, args.symbol)
    today = date.today()
    out = os.path.join(ROOT_DIR, "specs", "003-ordenes-mt5", "exploracion", f"golden_master_{today.isoformat()}.md")
    with open(out, "w", encoding="utf-8") as f:
        f.write(summary(read_comparison(common), today=today))
    counts = {st: sum(r.status == st for r in rows) for st in sorted({r.status for r in rows})}
    print(f"{args.symbol}: {counts}\n{path}\n{out}")
    return 2 if any(r.status in FAILING for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
