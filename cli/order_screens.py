"""
cli/order_screens.py — las pantallas de órdenes de la spec 003 en la terminal (sección O de `tasks.md`; propuesta
`specs/003-ordenes-mt5/propuesta-ux-salidas-terminal.md` §6). Solo presentación: cada función recibe los datos que ya
armó el motor (`tools/execution_engine.py`) y devuelve objetos de Rich, sin leer DBs, el canal ni la configuración. Así
`cli/main.py` las muestra y la vista previa (U7) las dibuja con datos fijos.

- U3 (§6.1): el panel de apertura, 1A con el encabezado de 1B (`opening_screen`).

INV-4: ninguna pantalla muestra el P0 sistemático ni los registros en paralelo. Textos en inglés, como el resto del
CLI (decisión D5 del 2026-12-13).
"""
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from rich import box
from rich.console import Console, Group, RenderableType
from rich.markup import escape
from rich.panel import Panel
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

MINUS = "−"
TECHNICAL_COMMAND = "python cli/main.py orders status --technical"

# --- formatos comunes (§6, convenciones) ------------------------------------------------------------------------------


def price_text(value: Any) -> str:
    """Un precio o una cantidad sin los ceros de más (`4060.00000000` → `4060.00`): al menos dos decimales."""
    if value is None:
        return "—"
    text = f"{Decimal(str(value)).normalize():f}"
    whole, _, decimals = text.partition(".")
    return f"{whole}.{decimals.ljust(2, '0')}"


def signed(value: Decimal, places: int = 2) -> str:
    """`+79.50` / `−159.00`, con el signo menos tipográfico."""
    text = f"{abs(value):,.{places}f}"
    return (MINUS if value < 0 else "+") + text


def direction_markup(direction: Optional[str]) -> str:
    if direction == "buy":
        return "[green]▲ BUY[/green]"
    if direction == "sell":
        return "[red]▼ SELL[/red]"
    return "[dim]·[/dim]"


def gt_text(moment: Optional[datetime]) -> str:
    return "—" if moment is None else f"{moment:%d-%m %H:%M}"


def age_text(seconds: Optional[float]) -> str:
    """`3 s`, `4 min`, `3 h 12 min`, `2 d 3 h`."""
    if seconds is None:
        return "?"
    s = max(0, int(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h {s % 3600 // 60} min"
    return f"{s // 86400} d {s % 86400 // 3600} h"


def pct_text(value: Optional[Decimal]) -> str:
    return "?" if value is None else signed(Decimal(value), 1) + "%"


def render_text(renderable: RenderableType, width: int = 120) -> str:
    """El texto que se vería en una terminal de `width` columnas, sin colores (para los tests y la vista previa)."""
    console = Console(record=True, width=width, color_system=None, force_terminal=False, file=_Null())
    console.print(renderable)
    return console.export_text()


class _Null:
    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        pass


# --- U3: motivos de NOT SENT (§6.1, tabla de motivos) -----------------------------------------------------------------

KIND_RETRY = "retry"          # bloqueo del sistema que se puede reintentar: en rojo
KIND_FINAL = "final"
KIND_YOURS = "yours"          # tu decisión
KIND_CONFIG = "config"
KIND_RULE = "rule"            # por regla: en gris tenue, al final de la sección

_RULE_REASONS = ("choppy", "no_levels", "levels_contradict_direction", "backdated", "test_session", "suggest_mode")
_CONFIG_REASONS = ("contract_mismatch", "symbol_not_verified", "clock_not_verified", "not_demo_account",
                   "golden_master_pending")
_FIXED_TEXT = {
    "market_closed": ("Market closed", KIND_FINAL),
    "kill_switch": ("Kill switch on", KIND_FINAL),
    "level_already_touched": ("Target or stop already touched since the analysis", KIND_FINAL),
    "touch_unknown": ("No 1-minute candles to check the levels", KIND_FINAL),
    "instruction_expired": ("MetaTrader never picked up the order", KIND_FINAL),
    "send_failed": ("The order could not be written to the channel", KIND_FINAL),
    "already_processed": ("Another plan of this analysis is already open", KIND_FINAL),
    "declined_by_operator": ("Declined by you", KIND_YOURS),
}
_STATUS_AGE = re.compile(r"status age (-?\d+) s")
_SPREAD = re.compile(r"spread (\S+), limit (\S+)")
_LOT = re.compile(r"(\S+) USD at risk, (\S+) USD per lot")
_CAPS = re.compile(r"day (\S+)%, week (\S+)%")


def _decimal(text: str) -> Optional[Decimal]:
    try:
        return Decimal(text)
    except (InvalidOperation, TypeError):
        return None


def not_sent_text(reason: str, detail: Optional[str], *, symbol: Optional[str] = None,
                  min_volume: Optional[Decimal] = None, data_max_age_s: int = 60, max_exposed: int = 3,
                  confirm_window_min: int = 15) -> Tuple[str, str]:
    """El texto corto de un motivo sin orden, con la cifra que lo causó (sacada del `detail` del cálculo), y su tipo.
    El código queda para `orders status --technical`."""
    detail = (detail or "").strip()
    if reason == "stale_data":
        age = _STATUS_AGE.search(detail)
        if age:
            return f"MetaTrader data too old: {age_text(int(age.group(1)))} (limit {data_max_age_s} s)", KIND_RETRY
        return "MetaTrader data too old" + (f": {detail}" if detail else ""), KIND_RETRY
    if reason == "spread_too_wide":
        spread = _SPREAD.search(detail)
        if spread:
            return f"Spread too wide: {spread.group(1)}, cap {spread.group(2)}", KIND_RETRY
        return "Spread too wide", KIND_RETRY
    if reason == "broker_rejected":
        return "Rejected by the broker" + (f": {detail}" if detail else ""), KIND_RETRY
    if reason == "lot_below_minimum":
        lot = _LOT.search(detail)
        money, per_lot = (_decimal(lot.group(1)), _decimal(lot.group(2))) if lot else (None, None)
        if money is not None and per_lot:
            buys = (money / per_lot).quantize(Decimal("0.001"))
            text = f"Lot below minimum: the risk buys {buys} lots"
            if min_volume is not None:
                text += f", needs {price_text(2 * min_volume)} (2 × {price_text(min_volume)})"
            return text, KIND_FINAL
        return "Lot below minimum", KIND_FINAL
    if reason == "max_exposure":
        return f"Already {max_exposed} analyses open", KIND_FINAL
    if reason in ("daily_loss_cap", "weekly_loss_cap"):
        caps = _CAPS.search(detail)
        which, value = ("Daily", 1) if reason == "daily_loss_cap" else ("Weekly", 2)
        pct = _decimal(caps.group(value)) if caps else None
        return f"{which} loss cap reached" + (f": {pct_text(pct)}" if pct is not None else ""), KIND_FINAL
    if reason == "confirmation_expired":
        return f"Not confirmed within {confirm_window_min} min", KIND_YOURS
    if reason in _CONFIG_REASONS:
        return f"Asset or account not verified: {detail or reason}", KIND_CONFIG
    if reason in _RULE_REASONS:
        return f"No order by rule: {reason}", KIND_RULE
    if reason in _FIXED_TEXT:
        return _FIXED_TEXT[reason]
    return reason.replace("_", " ").capitalize() + (f": {detail}" if detail else ""), KIND_FINAL


# --- U3: panel de apertura (§6.1) -------------------------------------------------------------------------------------

_OPEN_STATE = {
    "order filled": "both halves",
    "order sent": "sent · not placed yet",
    "order set": "placed · not filled yet",
    "1R reached & new SL set": "TP1 hit · B at entry",
    "1R reached but SL not moved": "TP1 hit · B stop not moved",
    "incomplete: one half only": "one half only",
}
_ALERT_TEXT = {
    "missing_sl_tp": "no stop or target on the server",
    "b_stop_not_at_entry": "B's stop is not at entry after TP1",
    "more_than_one_operation": "more than one operation for the analysis",
    "risk_above_cap": "risk above the cap",
}


def _mt5_markup(report: Any) -> str:
    if report.offline:
        color = "red" if report.offline_with_open else "yellow"
        age = "" if report.status_age_s is None else " " + age_text(report.status_age_s)
        return f"[{color}]● OFFLINE{age}[/{color}]"
    if report.status_age_s is None:
        return "[yellow]● no channel[/yellow]"
    return f"[green]● online {age_text(report.status_age_s)}[/green]"


def _brakes_markup(report: Any) -> str:
    if report.brakes:
        return "[red]● " + escape(", ".join(report.brakes)) + "[/red]"
    return "[green]● off[/green]"


def _caps_markup(report: Any) -> str:
    def one(name: str, value: Optional[Decimal], cap: Optional[Decimal]) -> str:
        cap_text = f"{MINUS}{cap.normalize():f}%" if cap is not None else "?"
        value_text = pct_text(value) if value is not None else "[dim]?[/dim]"
        return f"{name} {value_text} of {cap_text}"
    return f"{one('Day', report.day_pct, report.daily_cap_pct)}    {one('Week', report.week_pct, report.weekly_cap_pct)}"


def _count(symbol: str, n: int, text: str, color: str) -> str:
    return f"[dim]{symbol} {n} {text}[/dim]" if n == 0 else f"[{color}]{symbol} {n} {text}[/{color}]"


def _header(report: Any) -> Text:
    from tools.execution_engine import SECTION_CLOSED, SECTION_NOT_SENT, SECTION_OPEN
    line1 = f"MT5 {_mt5_markup(report)}    Brakes {_brakes_markup(report)}    {_caps_markup(report)}"
    line2 = "    ".join([
        _count("⚠", report.urgent_count, "need you", "yellow"),
        _count("●", len(report.section(SECTION_OPEN)), "open", "green"),
        _count("✕", len(report.section(SECTION_NOT_SENT)), "not sent", "white"),
        _count("✓", len(report.section(SECTION_CLOSED)), "closed", "green")])
    return Text.from_markup(line1 + "\n" + line2)


def _analysis(row: Any) -> str:
    return f"{row.short_id} · {row.plan_number if row.plan_number is not None else '—'}"


def _table(*columns: str) -> Table:
    table = Table(box=None, show_header=True, header_style="dim", pad_edge=False, padding=(0, 2, 0, 0), expand=False)
    for name in columns:
        if name in _WRAPPING_COLUMNS:          # si no cabe, Rich parte estas en dos líneas (§6.1)
            table.add_column(name, overflow="fold")
        else:                                  # nunca se cortan: el análisis, los precios, la hora
            table.add_column(name, no_wrap=True, min_width=len(name))
    return table


_WRAPPING_COLUMNS = ("WHAT", "WHY", "RESULT", "STATE", "TP1 / TP2")


def _what(row: Any, alerts: Sequence[Any]) -> str:
    parts = []
    if row.state == "manual intervention: reason needed":
        parts.append("touched by hand → reason needed")
    elif row.state == "unreconciled":
        parts.append("closed, no match in account history (24 h)")
    elif row.state == "missing SL/TP" and "missing_sl_tp" not in row.alerts:
        parts.append("no stop or target on the server")
    elif not row.alerts:
        parts.append(escape(row.state))
    for alert in alerts:
        parts.append(f"{_ALERT_TEXT.get(alert.kind, escape(alert.kind))}: {escape(alert.detail)} "
                     f"[dim]→ {escape(alert.action)}[/dim]")
    return "\n".join(parts)


def _needs_you(report: Any) -> List[RenderableType]:
    from tools.execution_engine import SECTION_NEEDS_YOU, SECTION_OPEN
    out: List[RenderableType] = []
    if report.offline_with_open:
        n = len(report.section(SECTION_OPEN))
        out.append(Text.from_markup(
            f"[yellow]! MetaTrader is offline with {n} open operation{'s' if n != 1 else ''}. The states below are "
            "the last known ones: nothing is checked, fixed or reconciled until MetaTrader is back.[/yellow]"))
    for brake in report.brakes:
        out.append(Text.from_markup(f"[red]! {escape(brake)}[/red]"))
    for alert in report.orphan_alerts:
        out.append(Text.from_markup(f"[red]! alert {escape(alert.kind)} plan {alert.plan_number}: "
                                    f"{escape(alert.detail)}[/red] [dim]→ {escape(alert.action)}[/dim]"))
    rows = report.section(SECTION_NEEDS_YOU)
    if rows:
        table = _table("ACC", "ASSET", "DIR", "ANALYSIS · PLAN", "WHAT", "SINCE")
        for row in rows:
            alerts = [a for a in report.alerts if a.trade_id == row.trade_id]
            table.add_row(row.account, row.symbol, direction_markup(row.direction), _analysis(row),
                          _what(row, alerts), f"[dim]{gt_text(row.since_gt)}[/dim]")
        out.append(table)
    return out


def _targets(row: Any) -> str:
    if row.tp_a is not None and row.tp_a == row.tp_b:
        return f"{price_text(row.tp_a)} (both)"
    tp_a = "—" if "A" in row.closed_profit or row.state.startswith("1R reached") else price_text(row.tp_a)
    return f"{tp_a} / {price_text(row.tp_b)}"


def _open(report: Any) -> List[RenderableType]:
    from tools.execution_engine import SECTION_OPEN
    table = _table("ACC", "ASSET", "DIR", "ANALYSIS · PLAN", "STATE", "ENTRY", "STOP", "TP1 / TP2")
    for row in report.section(SECTION_OPEN):
        stop = row.entry if row.b_stop_at_entry else row.stop
        table.add_row(row.account, row.symbol, direction_markup(row.direction), _analysis(row),
                      escape(_OPEN_STATE.get(row.state, row.state)), price_text(row.entry), price_text(stop),
                      _targets(row))
    return [table]


def _not_sent(report: Any, *, min_volumes: Mapping[str, Decimal], data_max_age_s: int) -> List[RenderableType]:
    from tools.execution_engine import SECTION_NOT_SENT
    table = _table("ACC", "ASSET", "DIR", "ANALYSIS · PLAN", "SAVED", "WHY")
    by_rule = []
    for row in report.section(SECTION_NOT_SENT):
        text, kind = not_sent_text(row.reason or "", row.detail, symbol=row.symbol,
                                   min_volume=min_volumes.get(row.symbol), data_max_age_s=data_max_age_s)
        if kind == KIND_RULE:                  # no son fallas: en gris tenue, al final (§6.1)
            by_rule.append([row.account, row.symbol, "·" if row.direction is None else row.direction.upper(),
                            _analysis(row), gt_text(row.saved_gt), escape(text)])
            continue
        why = f"[red]{escape(text)}[/red]" if kind == KIND_RETRY else escape(text)
        table.add_row(row.account, row.symbol, direction_markup(row.direction), _analysis(row),
                      f"[dim]{gt_text(row.saved_gt)}[/dim]", why)
    for cells in by_rule:
        table.add_row(*cells, style="dim")
    return [table]


def _result(row: Any) -> str:
    if not row.closed_profit:
        return "—"
    parts = [f"{half} {signed(profit)}" for half, profit in sorted(row.closed_profit.items())]
    total = sum(row.closed_profit.values(), Decimal("0"))
    return " · ".join(parts) + f" = {signed(total)} USD"


def _closed(report: Any) -> List[RenderableType]:
    from tools.execution_engine import SECTION_CLOSED
    table = _table("ACC", "ASSET", "DIR", "ANALYSIS · PLAN", "STATE", "RESULT")
    for row in report.section(SECTION_CLOSED):
        table.add_row(row.account, row.symbol, direction_markup(row.direction), _analysis(row), escape(row.state),
                      _result(row))
    return [table]


def _technical_footer(report: Any, timeout_s: float) -> List[RenderableType]:
    out: List[RenderableType] = []
    groups = report.problem_groups
    if groups:
        total = sum(g.count for g in groups)
        causes = "; ".join(f"{escape(g.cause)} ({g.count})" for g in groups)
        out.append(Text.from_markup(f"[dim]{total} technical notice{'s' if total != 1 else ''}: {causes}.\n"
                                    f"Details: {TECHNICAL_COMMAND}[/dim]"))
    if not report.complete:
        out.append(Text.from_markup(f"[yellow]Status check timed out after {timeout_s:g} s: showing what it had."
                                    "[/yellow]"))
    return out


def opening_is_quiet(report: Any) -> bool:
    """Escenario C: nada que mostrar en el panel (ni filas, ni frenos, ni alertas)."""
    return not report.rows and not report.brakes and not report.alerts


def _quiet_line(report: Any, timeout_s: float) -> RenderableType:
    line = f"Orders: nothing open or pending · MT5 {_mt5_markup(report)} · brakes {_brakes_markup(report)}"
    total = sum(g.count for g in report.problem_groups)
    if total:
        line += f" [dim]· {total} technical notice{'s' if total != 1 else ''} ({TECHNICAL_COMMAND})[/dim]"
    if not report.complete:
        line += f" [yellow]· status check timed out after {timeout_s:g} s[/yellow]"
    return Text.from_markup(line)


def opening_screen(report: Any, *, timeout_s: float, min_volumes: Optional[Mapping[str, Decimal]] = None,
                   data_max_age_s: int = 60) -> Tuple[RenderableType, bool]:
    """El panel de apertura (§6.1) y si se dibujó como panel. Sin nada que mostrar (escenario C), una sola línea y
    `False`: no hace falta Enter antes del menú. `min_volumes`: el lote mínimo por símbolo, para el texto de
    `lot_below_minimum`."""
    from tools.execution_engine import SECTION_CLOSED, SECTION_NEEDS_YOU, SECTION_NOT_SENT, SECTION_OPEN
    if opening_is_quiet(report):
        return _quiet_line(report, timeout_s), False
    parts: List[RenderableType] = [_header(report)]
    needs_you = _needs_you(report)
    if needs_you or report.section(SECTION_NEEDS_YOU):
        parts += [Rule("⚠ NEEDS YOU", align="left", style="yellow")] + needs_you
    if report.section(SECTION_OPEN):
        title = "● OPEN · last known" if report.offline else "● OPEN"
        parts += [Rule(title, align="left", style="green")] + _open(report)
    if report.section(SECTION_NOT_SENT):
        parts += [Rule("✕ NOT SENT · last 24 h", align="left", style="dim")] + _not_sent(
            report, min_volumes=min_volumes or {}, data_max_age_s=data_max_age_s)
    if report.section(SECTION_CLOSED):
        parts += [Rule("✓ CLOSED · reconciling", align="left", style="green")] + _closed(report)
    footer = _technical_footer(report, timeout_s)
    if footer:
        parts += [Rule(style="dim")] + footer
    title = "Orders"
    if report.account_login:
        title += f" · demo {report.account_login}"
    if report.checked_at_gt is not None:
        title += f" · {report.checked_at_gt:%a %d-%m %H:%M} GT"
    return Panel(Group(*parts), title=title, title_align="left", border_style="cyan", box=box.ROUNDED), True


def technical_screen(report: Any) -> RenderableType:
    """Lo técnico entero (`orders status --technical`): la línea de RF-40 de cada plan con su código, las alertas y
    cada aviso técnico, sin agrupar."""
    lines = ["[bold]Plan lines (RF-40)[/bold]"] + ([escape(line) for line in report.lines] or ["(none)"])
    if report.alerts:
        lines += ["", "[bold]Alerts (RF-41)[/bold]"] + [
            escape(f"alert {a.kind} plan {a.plan_number}: {a.detail} — {a.action}") for a in report.alerts]
    lines += ["", f"[bold]Technical notices ({len(report.problems)})[/bold]"] + [
        escape(p) for p in report.problems] + ([] if report.problems else ["(none)"])
    return Panel(Text.from_markup("\n".join(lines)), title="Orders · technical", title_align="left",
                 border_style="dim")
