"""
tools/order_screens_preview.py — vista previa de las pantallas de órdenes de la spec 003 (sección O, U7), con datos fijos:
el panel de apertura (escenarios A, B y C de §6.1), la tarjeta de intervención manual (las dos variantes de §6.2) y el
plan de orden (las cuatro variantes de §6.3, con la línea "✓ Sent"). Los números son los ilustrativos de la propuesta
(`specs/003-ordenes-mt5/propuesta-ux-salidas-terminal.md`).

Solo lee su propio código: no abre ninguna DB, el canal de MetaTrader ni el CLI, así que corre en un worktree sin crear
`.data/`:

    python -m tools.order_screens_preview                 # todo
    python -m tools.order_screens_preview opening card    # solo algunas pantallas
    python -m tools.order_screens_preview --width 100
"""
import argparse
import sys
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import List, Optional, Sequence

from rich.console import Console, RenderableType
from rich.rule import Rule
from rich.text import Text

from cli.order_screens import manual_card, opening_screen, plan_screen, sent_line
from core.execution_status import Alert
from tools.execution_engine import (
    SECTION_CLOSED,
    SECTION_NEEDS_YOU,
    SECTION_NOT_SENT,
    SECTION_OPEN,
    ManualTouch,
    OpeningReport,
    PlanOutcome,
    PlanRow,
)

D = Decimal
MANUAL = "manual intervention: reason needed"
MIN_VOLUMES = {"XAUUSD": D("0.01"), "BTCUSD": D("0.01"), "US500": D("0.1"), "USTEC": D("0.1")}
SCREENS = ("opening", "card", "plan")


def _row(short: str, account: str, symbol: str, direction: Optional[str], plan: int, state: str, section: str,
         since: datetime, **kw) -> PlanRow:
    return PlanRow(account=account, symbol=symbol, direction=direction, trade_id=f"{short}-preview", plan_number=plan,
                   state=state, section=section, urgent=section == SECTION_NEEDS_YOU, since_gt=since,
                   saved_gt=kw.pop("saved_gt", since), **kw)


def _report(**kw) -> OpeningReport:
    fields = dict(complete=True, account_login="53056544", checked_at_gt=datetime(2026, 12, 13, 7, 2),
                  status_age_s=3.0, day_pct=D("-0.4"), week_pct=D("-1.1"), daily_cap_pct=D("3"),
                  weekly_cap_pct=D("6"))
    fields.update(kw)
    return OpeningReport(**fields)


# --- §6.2: las tarjetas ------------------------------------------------------------------------------------------------

CARD_CLOSE = {
    "account": "000", "db": "-", "trade_id": "a9bee595-preview", "plan_number": 20, "symbol": "XAUUSD",
    "direction": "buy", "entry": D("4061.75"), "stop": D("4022.00"), "tp_a": D("4101.50"), "tp_b": D("4162.00"),
    "unit": D("39.75"), "volume_half": D("0.02"), "contract_size": D("100"), "filled": ("A", "B"),
    "closed_halves": ("A",), "b_stop_at_entry": False, "market_bias": "Bullish", "calc_edge": D("0.62"),
    "saved_gt": datetime(2026, 12, 11, 6, 58),
    "touches": [ManualTouch(action="close", half="A", at_gt=datetime(2026, 12, 11, 8, 14), price=D("4088.20"),
                            volume=D("0.02"), profit=D("52.90"))]}
CARD_MOVE = {
    "account": "001", "db": "-", "trade_id": "b4dc5caf-preview", "plan_number": 1000018, "symbol": "US500",
    "direction": "sell", "entry": D("6022.40"), "stop": D("6052.40"), "tp_a": D("5992.40"), "tp_b": D("5978.00"),
    "unit": D("30.00"), "volume_half": D("0.3"), "contract_size": D("1"), "filled": ("A", "B"), "closed_halves": (),
    "b_stop_at_entry": False, "market_bias": "Bearish", "calc_edge": D("-0.48"),
    "saved_gt": datetime(2026, 12, 9, 6, 52),
    "touches": [ManualTouch(action="modify", half=h, at_gt=datetime(2026, 12, 9, 7, 40), sl=D("6041.00"), tp=tp)
                for h, tp in (("A", D("5992.40")), ("B", D("5978.00")))]}


# --- §6.1: el panel de apertura ---------------------------------------------------------------------------------------

def scenario_a() -> OpeningReport:
    """Hay algo urgente: la captura del 2026-12-13 reordenada; dirección, niveles y horas ilustrativos."""
    return _report(offline=True, status_age_s=11520.0, day_pct=None, week_pct=None, needs_reason=[CARD_CLOSE, CARD_MOVE],
                   rows=[
        _row("a9bee595", "000", "XAUUSD", "buy", 20, MANUAL, SECTION_NEEDS_YOU, datetime(2026, 12, 11, 8, 14)),
        _row("b4dc5caf", "001", "US500", "sell", 1000018, MANUAL, SECTION_NEEDS_YOU, datetime(2026, 12, 9, 7, 40)),
        _row("b455bc82", "001", "US500", "sell", 1000023, "unreconciled", SECTION_NEEDS_YOU,
             datetime(2026, 12, 10, 13, 5)),
        _row("ec3272e6", "000", "XAUUSD", "buy", 23, "order filled", SECTION_OPEN, datetime(2026, 12, 12, 7, 0),
             entry=D("4061.75"), stop=D("4022.00"), tp_a=D("4101.50"), tp_b=D("4162.00")),
        _row("c2d5d419", "002", "BTCUSD", "sell", 2000020, "order filled", SECTION_OPEN, datetime(2026, 12, 12, 9, 0),
             entry=D("92410"), stop=D("94050"), tp_a=D("90770"), tp_b=D("88100"))],
        problems=[f"ea-20261201T1617{n:02d}Z-1: plan {998000000 + n} is not in account 998" for n in range(1, 56)])


def scenario_b() -> OpeningReport:
    """Nada urgente, con operaciones y planes recientes."""
    return _report(rows=[
        _row("ec3272e6", "000", "XAUUSD", "buy", 23, "order filled", SECTION_OPEN, datetime(2026, 12, 13, 6, 10),
             entry=D("4061.75"), stop=D("4022.00"), tp_a=D("4101.50"), tp_b=D("4162.00")),
        _row("c2d5d419", "002", "BTCUSD", "sell", 2000020, "1R reached & new SL set", SECTION_OPEN,
             datetime(2026, 12, 13, 6, 30), entry=D("92410"), stop=D("94050"), tp_a=D("90770"), tp_b=D("88100"),
             b_stop_at_entry=True, closed_profit={"A": D("98.40")}),
        _row("5e1c0a77", "001", "US500", "buy", 1000024, "not sent: spread_too_wide", SECTION_NOT_SENT,
             datetime(2026, 12, 13, 7, 5), reason="spread_too_wide", detail="spread 0.62, limit 0.50"),
        _row("3f0b91c2", "000", "XAUUSD", "sell", 26, "not sent: lot_below_minimum", SECTION_NOT_SENT,
             datetime(2026, 12, 13, 6, 58), reason="lot_below_minimum",
             detail="196.0000 USD at risk, 11000.00 USD per lot"),
        _row("77aa21b0", "003", "USTEC", None, 3000031, "not sent: choppy", SECTION_NOT_SENT,
             datetime(2026, 12, 13, 6, 40), reason="choppy"),
        _row("1b2c3d4e", "000", "XAUUSD", "buy", 22, "closed: target", SECTION_CLOSED, datetime(2026, 12, 13, 5, 0),
             closed_profit={"A": D("79.50"), "B": D("200.50")})])


def scenario_alert() -> OpeningReport:
    """Un freno y una alerta de RF-41 (no está en la propuesta: muestra cómo entran en NEEDS YOU)."""
    alert = Alert("missing_sl_tp", 23, "ec3272e6-preview", "half A (ticket 9876544) has no stop",
                  "the program closes the position if it is not protected within PROTECTION_TIMEOUT_S (RF-29)")
    return _report(brakes=["kill switch on"], alerts=[alert], rows=[
        _row("ec3272e6", "000", "XAUUSD", "buy", 23, "missing SL/TP", SECTION_NEEDS_YOU,
             datetime(2026, 12, 13, 6, 0), alerts=("missing_sl_tp",), entry=D("4061.75"), stop=D("4022.00"),
             tp_a=D("4101.50"), tp_b=D("4162.00"))])


# --- §6.3: el plan -----------------------------------------------------------------------------------------------------

_SYSTEM = dict(status_age_s=3.0, market_open=True, exposed=1, max_exposed=3, day_pct=D("-0.4"), week_pct=D("-1.1"),
               daily_cap_pct=D("3"), weekly_cap_pct=D("6"), kill_switch=False, risk_pct=D("1"),
               commission_per_lot=D("0"), balance=D("21700.00"))
PLAN_BUY = PlanOutcome(mode="confirm", plan_number=24, symbol="XAUUSD", direction="buy", entry=D("4061.75"),
                       stop=D("4022.00"), tp_a=D("4101.50"), tp_b=D("4162.00"), unit=D("39.75"),
                       volume_total=D("0.04"), volume_half=D("0.02"), contract_size=D("100"), spread=D("0.19"),
                       spread_max=D("0.24"), market_bias="Bullish", calc_edge=D("0.62"), **_SYSTEM)
PLAN_SELL = PlanOutcome(mode="confirm", plan_number=2000031, symbol="BTCUSD", direction="sell", entry=D("92410.00"),
                        stop=D("94050.00"), tp_a=D("90770.00"), tp_b=D("88100.00"), unit=D("1640.00"),
                        volume_total=D("0.12"), volume_half=D("0.06"), contract_size=D("1"), spread=D("12.0"),
                        spread_max=D("30.0"), market_bias="Bearish", calc_edge=D("-0.55"),
                        **dict(_SYSTEM, exposed=2))
PLAN_SINGLE = replace(PLAN_BUY, plan_number=27, tp_a=D("4090.00"), tp_b=D("4090.00"), calc_edge=D("0.41"))
PLAN_NOT_SENT = replace(PLAN_BUY, plan_number=28, direction="sell", reason="stale_data",
                        detail="status age 11520 s, clock skew 0 s", entry=D("4058.10"), stop=D("4089.10"),
                        tp_a=D("4027.10"), tp_b=D("3990.00"), unit=D("31.00"), status_age_s=11520.0, spread=None,
                        spread_max=None, market_bias="Bearish", calc_edge=D("-0.48"))


def screens(names: Sequence[str] = SCREENS) -> List[RenderableType]:
    """Las pantallas pedidas, cada una precedida por su título."""
    out: List[RenderableType] = []

    def add(title: str, *items: RenderableType) -> None:
        out.append(Rule(f"[bold]{title}[/bold]", style="magenta"))
        out.extend(items)

    if "opening" in names:
        for title, report in (("§6.1 · Opening panel · A: something urgent", scenario_a()),
                              ("§6.1 · Opening panel · B: nothing urgent", scenario_b()),
                              ("§6.1 · Opening panel · with a brake and an alert", scenario_alert()),
                              ("§6.1 · Opening panel · C: nothing to show", _report())):
            screen, drawn = opening_screen(report, timeout_s=10, min_volumes=MIN_VOLUMES)
            add(title, screen, Text("Press Enter to open the menu..." if drawn else "(straight to the menu)",
                                    style="dim"))
    if "card" in names:
        add("§6.2 · Manual intervention · 1: one half closed by hand", manual_card(CARD_CLOSE, 1, 2))
        add("§6.2 · Manual intervention · 2: stop moved on both halves", manual_card(CARD_MOVE, 2, 2))
    if "plan" in names:
        add("§6.3 · Order plan · 1: buy with two targets",
            plan_screen(PLAN_BUY, trade_id="a9bee595-preview", account="000"),
            Text("Expires 07:14 GT (14 min left)"),
            Text(sent_line(PLAN_BUY, replace(PLAN_BUY, entry=D("4062.05"), tp_a=D("4102.10"))), style="green"))
        add("§6.3 · Order plan · 2: sell with two targets",
            plan_screen(PLAN_SELL, trade_id="c2d5d419-preview", account="002"))
        add("§6.3 · Order plan · 3: TP1 = TP2 (0.71 R)",
            plan_screen(PLAN_SINGLE, trade_id="5d7e2a10-preview", account="000"),
            Text(sent_line(PLAN_BUY, PLAN_SINGLE), style="green"))
        add("§6.3 · Order plan · 4: not sent",
            plan_screen(PLAN_NOT_SENT, trade_id="3f0b91c2-preview", account="000",
                        min_volume=MIN_VOLUMES["XAUUSD"]),
            Text("The analysis is saved. No order was sent."))
    return out


def main(argv: Optional[Sequence[str]] = None, console: Optional[Console] = None) -> int:
    parser = argparse.ArgumentParser(description="Preview of the spec 003 order screens, with fixed data.")
    parser.add_argument("screens", nargs="*", choices=SCREENS, help="Which screens (default: all).")
    parser.add_argument("--width", type=int, default=None, help="Terminal width to draw with.")
    args = parser.parse_args(argv)
    console = console or Console(width=args.width)
    for item in screens(args.screens or SCREENS):
        console.print(item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
