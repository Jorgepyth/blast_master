"""
tests/test_mql5_constants.py — el programa de MetaTrader y blast_master usan los mismos valores del protocolo (spec 003,
T59; RF-35, plan.md §2.4 y §2.5).

El código MQL5 no tiene tests automáticos (plan §6): este test lee las constantes de `mt5/include/BlastMaster/*.mqh` y
las compara con `config/execution.py`. Si alguien cambia un lado sin el otro, las posiciones quedarían sin dueño o el
canal en otra carpeta.
"""
import os
import re

from config import execution

INCLUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mt5", "include", "BlastMaster")


def constants(name):
    with open(os.path.join(INCLUDE, name), encoding="ascii") as f:
        text = f.read()
    found = {}
    for kind, key, value in re.findall(r"const\s+(long|int|string)\s+(BM_\w+)\s*=\s*([^;]+);", text):
        found[key] = value.strip().strip('"') if kind == "string" else int(value)
    return found


def test_magic_numbers_match_python():
    magic = constants("Magic.mqh")
    assert magic["BM_MAGIC_BASE"] == execution.MAGIC_BASE
    assert magic["BM_MAGIC_SPAN"] == execution.OWN_MAGIC_SPAN
    assert {"A": magic["BM_HALF_A"], "B": magic["BM_HALF_B"]} == execution.HALF_CODES


def test_channel_folder_matches_python():
    assert constants("Channel.mqh")["BM_CHANNEL_ROOT"] == execution.CHANNEL_ROOT
