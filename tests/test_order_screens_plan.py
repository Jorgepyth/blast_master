"""
tests/test_order_screens_plan.py — el plan de orden como escalera de precios y la vista previa de las pantallas (spec
003, sección O, U7; RF-14 a RF-18, INV-2, INV-4; propuesta §6.3). Verifican contenido y orden, no el dibujo exacto.
"""
import os
import subprocess
import sys
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from rich.console import Console

from cli.order_screens import expiry_line, gap_rows, plan_screen, render_text, sent_line
from tools import order_screens_preview as preview
from tools.order_screens_preview import PLAN_BUY, PLAN_NOT_SENT, PLAN_SELL, PLAN_SINGLE

D = Decimal
ROOT = Path(__file__).resolve().parent.parent


def flat(outcome, **kw):
    return " ".join(render_text(plan_screen(outcome, **kw), width=170).split())


def lines(outcome):
    return render_text(plan_screen(outcome, trade_id="a9bee595-x", account="000"), width=130).splitlines()


def before(text, *parts):
    at = 0
    for part in parts:
        at = text.find(part, at)
        if at < 0:
            return False
        at += len(part)
    return True


def test_variant_1_buy_levels_from_highest_to_lowest():
    text = flat(PLAN_BUY, trade_id="a9bee595-x", account="000")
    assert "Order plan 24 · XAUUSD ▲ BUY · confirm mode" in text
    assert "a9bee595 · account 000 · Bias Bullish · Edge +0.62" in text
    assert before(text, "TP2 4162.00 ──● B 0.02 closes +200.50 total +280.00 +1.29% +1.76 R",
                  "TP1 4101.50 ──● A 0.02 closes +79.50 total +79.50 +0.37% +0.50 R",
                  "then B's stop moves to entry: B risks 0",
                  "▶ ENTRY 4061.75 ══╡ 0.04 lots = A 0.02 + B 0.02 (re-priced when you confirm)",
                  "STOP 4022.00 ──✕ A+B 0.04 close −159.00 total −159.00 −0.73% −1.00 R",
                  "1R = 39.75 · risk 159.00 of the 217.00 cap (1% of 21,700.00)",
                  "● MT5 online 3 s ● market open ● spread 0.19 ≤ 0.24 ● open 1 of 3",
                  "● day −0.4% of −3% ● week −1.1% of −6% ● kill switch off")
    assert "Single target" not in text and "P0" not in text and "Tier" not in text      # INV-4


def test_variant_2_sell_puts_the_stop_on_top():
    text = flat(PLAN_SELL, trade_id="c2d5d419-x", account="002")
    assert "Order plan 2000031 · BTCUSD ▼ SELL · confirm mode" in text
    assert before(text, "STOP 94050.00 ──✕ A+B 0.12 close −196.80 total −196.80 −0.91% −1.00 R",
                  "▶ ENTRY 92410.00", "TP1 90770.00 ──● A 0.06 closes +98.40",
                  "TP2 88100.00 ──● B 0.06 closes +258.60 total +357.00 +1.65% +1.81 R")


def test_the_spacing_is_one_row_every_half_r_between_1_and_6():
    assert [gap_rows(D(d), D("39.75")) for d in ("39.75", "60.50", "5", "400")] == [2, 3, 1, 6]
    rows = lines(PLAN_BUY)
    at = {name: next(i for i, line in enumerate(rows) if name in line) for name in ("TP2", "TP1", "ENTRY", "STOP")}
    assert (at["TP1"] - at["TP2"], at["ENTRY"] - at["TP1"], at["STOP"] - at["ENTRY"]) == (4, 3, 3)


def test_variant_3_single_target_has_one_line_and_the_warning():
    text = flat(PLAN_SINGLE)
    assert text.count("TP1 = TP2") == 1 and text.count("TP2") == 1 and "TP1 4" not in text      # una sola línea
    assert "TP1 = TP2 4090.00 ──● A+B 0.04 close together +113.00 +0.52% +0.71 R" in text
    assert "then B's stop moves" not in text                              # sin paso a breakeven (RF-30 no aplica)
    assert ("⚠ Single target: your validation is 0.71 R away (closer than 1 R), so both halves close there. No partial "
            "close and no stop move. Reward < risk.") in text


def test_single_target_at_exactly_1_r_says_reward_equals_risk():
    text = flat(replace(PLAN_SINGLE, tp_a=D("4101.50"), tp_b=D("4101.50")))
    assert "+1.00 R" in text and "exactly 1 R away" in text and "Reward = risk." in text


def test_variant_4_not_sent_shows_the_reason_and_what_it_would_have_been():
    text = flat(PLAN_NOT_SENT, trade_id="3f0b91c2-x", account="000")
    assert "Order plan 28 · XAUUSD ▼ SELL · NOT SENT" in text
    assert before(text, "✕ MetaTrader data too old: 3 h 12 min (limit 60 s)",
                  "Open MetaTrader with the program on the XAUUSD chart.", "What it would have been:",
                  "STOP 4089.10 ──✕", "ENTRY 4058.10", "TP1 4027.10 · TP2 3990.00",
                  "● MT5 OFFLINE 3 h 12 min", "? spread")
    assert "closes" not in text and "Retry" not in text                    # sin escalera; reintentar es D7, aparte


def test_a_plan_by_rule_without_levels_shows_only_the_reason():
    text = flat(replace(PLAN_BUY, reason="choppy", direction=None, entry=None, stop=None, tp_a=None, tp_b=None))
    assert "NOT SENT" in text and "No order by rule: choppy" in text and "What it would have been" not in text


def test_sent_line_with_and_without_changes():
    moved = replace(PLAN_BUY, entry=D("4062.05"), tp_a=D("4102.10"))
    assert sent_line(PLAN_BUY, moved) == ("✓ Sent · plan 24 · entry 4061.75 → 4062.05 · TP1 4101.50 → 4102.10 · "
                                          "lots 0.04 (unchanged)")
    assert sent_line(PLAN_BUY, PLAN_BUY) == ("✓ Sent · plan 24 · entry 4061.75 (unchanged) · TP1 4101.50 (unchanged) · "
                                             "lots 0.04 (unchanged)")
    assert sent_line(PLAN_BUY, replace(PLAN_BUY, volume_total=D("0.02"))).endswith("lots 0.02 (was 0.04)")


def test_sent_line_says_when_the_targets_go_from_two_to_one_or_back():
    assert sent_line(PLAN_BUY, PLAN_SINGLE).endswith("targets: 2 → 1 (TP1 = TP2 = 4090.00)")
    assert sent_line(PLAN_SINGLE, PLAN_BUY).endswith("targets: 1 → 2 (TP1 4101.50 · TP2 4162.00)")


def test_expiry_line_is_a_fixed_time():
    from datetime import datetime
    assert expiry_line(datetime(2026, 12, 13, 7, 14), 14 * 60 + 32) == "Expires 07:14 GT (14 min left)"
    assert expiry_line(datetime(2026, 12, 13, 7, 14), -5) == "Expires 07:14 GT (0 min left)"


# --- la vista previa ---------------------------------------------------------------------------------------------------


def test_the_preview_draws_every_screen():
    console = Console(record=True, width=120, color_system=None, file=open(os.devnull, "w"))
    assert preview.main([], console=console) == 0
    text = " ".join(console.export_text().split())
    for title in ("A: something urgent", "B: nothing urgent", "C: nothing to show", "Manual intervention · 1 of 2",
                  "Manual intervention · 2 of 2", "Order plan 24 · XAUUSD ▲ BUY", "Order plan 2000031 · BTCUSD ▼ SELL",
                  "TP1 = TP2 4090.00", "Order plan 28 · XAUUSD ▼ SELL · NOT SENT", "✓ Sent · plan 24"):
        assert title in text, title


@pytest.mark.parametrize("args", [["plan"], ["opening", "card", "--width", "90"]])
def test_the_preview_runs_alone_without_creating_data(args, tmp_path):
    """Como programa suelto, desde la raíz: no crea `.data/` (si el checkout ya la tiene, no la toca)."""
    data = ROOT / ".data"
    existed = data.exists()
    entries = sorted(os.listdir(data)) if existed else None
    result = subprocess.run([sys.executable, "-m", "tools.order_screens_preview", *args], cwd=ROOT,
                            capture_output=True, text=True, timeout=60, env={**os.environ, "COLUMNS": "120"})
    assert result.returncode == 0, result.stderr
    assert "Order plan" in result.stdout or "Opening panel" in result.stdout
    assert data.exists() == existed and (sorted(os.listdir(data)) if existed else None) == entries
