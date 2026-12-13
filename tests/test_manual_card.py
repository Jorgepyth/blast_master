"""
tests/test_manual_card.py — la tarjeta de una intervención manual (spec 003, sección O, U5; RF-43, INV-4; propuesta
§6.2): las dos variantes de la propuesta, la lista de motivos según lo que se tocó, "Answer later" que no anota nada y
un motivo elegido que quita la alerta. Verifican contenido y orden, no el dibujo exacto.
"""
import json
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest

import cli.main as cli
from cli.order_screens import (
    CHOICE_LATER,
    CHOICE_OTHER,
    CLOSE_REASONS,
    MODIFY_REASONS,
    manual_card,
    manual_reason_choices,
    manual_reason_text,
    opening_screen,
    render_text,
    touch_summary,
)
from tests.test_execution_engine_plan import ANALYSIS, save_analysis, world  # noqa: F401 (fixture)
from tools.execution_engine import (SECTION_NEEDS_YOU, ManualTouch, OpeningReport, PlanRow, opening_check,
                                    plan_on_save, record_manual_reason)


def flat(renderable):
    return " ".join(render_text(renderable, width=110).split())


def before(text, *parts):
    """Las partes aparecen en el texto, en ese orden (una parte repetida se busca después de la anterior)."""
    at = 0
    for part in parts:
        at = text.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return True


# Variante 1 de §6.2: la mitad A de a9bee595 (compra de XAUUSD) cerrada a mano; los números de la propuesta.
CLOSE_ONE = {
    "account": "000", "db": "flight_account_001_xauusd.db", "trade_id": "a9bee595-0000-4000-8000-000000000000",
    "plan_number": 20, "symbol": "XAUUSD", "direction": "buy", "entry": Decimal("4061.75"), "stop": Decimal("4022.00"),
    "tp_a": Decimal("4101.50"), "tp_b": Decimal("4162.00"), "unit": Decimal("39.75"), "volume_half": Decimal("0.02"),
    "contract_size": Decimal("100"), "filled": ("A", "B"), "closed_halves": ("A",), "b_stop_at_entry": False,
    "market_bias": "Bullish", "calc_edge": Decimal("0.62"), "saved_gt": datetime(2026, 12, 11, 6, 58),
    "touches": [ManualTouch(action="close", half="A", at_gt=datetime(2026, 12, 11, 8, 14), price=Decimal("4088.20"),
                            volume=Decimal("0.02"), profit=Decimal("52.90"))]}

# Variante 2: el stop de las dos mitades de b4dc5caf (venta de US500) movido de 6052.40 a 6041.00.
MOVED = {
    "account": "001", "db": "flight_account_000_us500.db", "trade_id": "b4dc5caf-0000-4000-8000-000000000000",
    "plan_number": 1000018, "symbol": "US500", "direction": "sell", "entry": Decimal("6022.40"),
    "stop": Decimal("6052.40"), "tp_a": Decimal("5992.40"), "tp_b": Decimal("5978.00"), "unit": Decimal("30.00"),
    "volume_half": Decimal("0.3"), "contract_size": Decimal("1"), "filled": ("A", "B"), "closed_halves": (),
    "b_stop_at_entry": False, "market_bias": "Bearish", "calc_edge": Decimal("-0.48"),
    "saved_gt": datetime(2026, 12, 9, 6, 52),
    "touches": [ManualTouch(action="modify", half=h, at_gt=datetime(2026, 12, 9, 7, 40), sl=Decimal("6041.00"),
                            tp=tp) for h, tp in (("A", Decimal("5992.40")), ("B", Decimal("5978.00")))]}


def test_variant_1_one_half_closed_by_hand():
    text = flat(manual_card(CLOSE_ONE, 1, 2))
    assert "Manual intervention · 1 of 2" in text
    assert "XAUUSD ▲ BUY a9bee595 · plan 20 · account 000" in text
    assert "Bias Bullish · Edge +0.62 · analysis saved 11-12 06:58 GT" in text
    assert before(text, "WHAT CHANGED", "PLANNED", "BY HAND", "WHEN (GT)", "Half A", "TP1 4101.50 →",
                  "closed at 4088.20", "11-12 08:14", "0.02 lots · +52.90 USD (+0.67 R of the half)", "Half B",
                  "untouched · still open · stop 4022.00")
    assert "P0" not in text and "Tier" not in text                       # INV-4; el Tier no existe todavía


def test_variant_2_stop_moved_on_both_halves():
    text = flat(manual_card(MOVED, 2, 2))
    assert "Manual intervention · 2 of 2" in text and "US500 ▼ SELL b4dc5caf · plan 1000018 · account 001" in text
    assert "Bias Bearish · Edge −0.48 · analysis saved 09-12 06:52 GT" in text
    assert before(text, "Half A", "stop 6052.40 →", "stop 6041.00 (risk −0.38 R)", "09-12 07:40",
                  "Half B", "stop 6052.40 →", "stop 6041.00 (risk −0.38 R)",
                  "targets unchanged: TP1 5992.40 · TP2 5978.00")


def test_both_halves_closed_add_a_total():
    both = dict(CLOSE_ONE, closed_halves=("A", "B"), touches=CLOSE_ONE["touches"] + [
        ManualTouch(action="close", half="B", at_gt=datetime(2026, 12, 11, 8, 20), price=Decimal("4090.00"),
                    volume=Decimal("0.02"), profit=Decimal("56.50"))])
    text = flat(manual_card(both, 1, 1))
    assert "closed at 4090.00" in text and "Both halves closed by hand: total +109.40 USD" in text


def test_the_reasons_depend_on_what_was_touched():
    assert manual_reason_choices(CLOSE_ONE) == ("Why did you close it?",
                                                list(CLOSE_REASONS) + [CHOICE_OTHER, CHOICE_LATER])
    assert manual_reason_choices(MOVED) == ("Why did you move it?",
                                            list(MODIFY_REASONS) + [CHOICE_OTHER, CHOICE_LATER])
    assert CLOSE_REASONS[0] == "Took profit before TP1" and MODIFY_REASONS[0] == "Moved the stop to protect profit"


def test_the_reason_is_saved_as_text_with_the_note():
    assert manual_reason_text("Took profit before TP1", " rechazo en 4088 ") == "Took profit before TP1 — rechazo en 4088"
    assert manual_reason_text("Widened the stop", "") == "Widened the stop"


# --- con el mundo de prueba: lo que queda anotado ---------------------------------------------------------------------


def touched(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    save_analysis(ctx.session)
    plan_on_save(ANALYSIS, ctx)
    ea.process_instructions()
    ea.emit("manual_intervention", plan=1000001, half="A", action="close", price="7660.00", volume="1.2",
            profit="31.20", commission="0", swap="0")
    return ctx


def answer(ctx, monkeypatch, selects, texts=()):
    monkeypatch.setattr("tools.execution_engine.record_manual_reason",            # la misma, sobre tmp_path
                        lambda item, reason: record_manual_reason(item, reason, data_dir=ctx.data_dir,
                                                                  clock=ctx.clock))
    report = opening_check(ctx, OpeningReport())
    with patch("InquirerPy.inquirer.select") as select, patch("InquirerPy.inquirer.text") as text:
        select.return_value.execute.side_effect = list(selects)
        text.return_value.execute.side_effect = list(texts)
        cli.ask_manual_intervention_reasons(report)
    return select


def test_answer_later_records_nothing_and_asks_again(world, monkeypatch, capsys):  # noqa: F811
    ctx = touched(world)
    select = answer(ctx, monkeypatch, [CHOICE_LATER])
    assert select.call_args.kwargs["message"] == "Why did you close it?"
    assert "Manual intervention · 1 of 1" in " ".join(capsys.readouterr().out.split())
    assert [e["kind"] for e in world.events()].count("manual_reason") == 0
    assert len(opening_check(ctx, OpeningReport()).needs_reason) == 1    # la próxima apertura vuelve a preguntar


def test_a_chosen_reason_clears_the_alert(world, monkeypatch, capsys):  # noqa: F811
    ctx = touched(world)
    answer(ctx, monkeypatch, ["Took profit before TP1"], ["rechazo en 7660 en 5M"])
    assert "✓ Reason recorded for plan 1000001." in capsys.readouterr().out
    (reason,) = [e for e in world.events() if e["kind"] == "manual_reason"]
    assert json.loads(reason["payload"]) == {"reason": "Took profit before TP1 — rechazo en 7660 en 5M"}
    assert opening_check(ctx, OpeningReport()).needs_reason == []


@pytest.mark.parametrize("written, recorded", [("Broker freeze, closed to be safe", True), ("  ", False)])
def test_other_writes_its_own_reason(world, monkeypatch, written, recorded):  # noqa: F811
    ctx = touched(world)
    answer(ctx, monkeypatch, [CHOICE_OTHER], [written])
    assert len(opening_check(ctx, OpeningReport()).needs_reason) == (0 if recorded else 1)


def test_cards_go_oldest_first(monkeypatch, capsys):
    report = OpeningReport(needs_reason=[CLOSE_ONE, MOVED])               # MOVED es del 09-12, CLOSE_ONE del 11-12
    monkeypatch.setattr("tools.execution_engine.record_manual_reason", lambda item, reason: True)
    with patch("InquirerPy.inquirer.select") as select, patch("InquirerPy.inquirer.text") as text:
        select.return_value.execute.side_effect = [CHOICE_LATER, CHOICE_LATER]
        text.return_value.execute.return_value = ""
        cli.ask_manual_intervention_reasons(report)
    out = " ".join(capsys.readouterr().out.split())
    assert before(out, "1 of 2", "b4dc5caf", "2 of 2", "a9bee595")


def test_needs_you_says_what_was_touched():
    """La línea de NEEDS YOU (§6.1) dice qué se tocó, con los datos de la tarjeta."""
    assert touch_summary(CLOSE_ONE) == "half A closed by hand"
    assert touch_summary(MOVED) == "stop moved by hand"
    assert touch_summary(dict(MOVED, touches=[])) == "touched by hand"
    rows = [PlanRow(account=i["account"], symbol=i["symbol"], direction=i["direction"], trade_id=i["trade_id"],
                    plan_number=i["plan_number"], state="manual intervention: reason needed",
                    section=SECTION_NEEDS_YOU, urgent=True, since_gt=i["touches"][0].at_gt, saved_gt=i["saved_gt"])
            for i in (CLOSE_ONE, MOVED)]
    rendered, _ = opening_screen(OpeningReport(complete=True, rows=rows, needs_reason=[CLOSE_ONE, MOVED]),
                                 timeout_s=10)
    text = " ".join(render_text(rendered, width=160).split())
    assert before(text, "b4dc5caf · 1000018 stop moved by hand → reason needed",
                  "a9bee595 · 20 half A closed by hand → reason needed")
