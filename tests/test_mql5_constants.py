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
from tools import execution_channel

INCLUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mt5", "include", "BlastMaster")


def constants(name):
    with open(os.path.join(INCLUDE, name), encoding="ascii") as f:
        text = f.read()
    found = {}
    for kind, key, value in re.findall(r"const\s+(long|int|string|bool)\s+(BM_\w+)\s*=\s*([^;]+);", text):
        value = value.strip()
        if kind == "string":
            found[key] = value.strip('"')
        elif kind == "bool":
            found[key] = {"true": True, "false": False}[value]
        else:
            found[key] = int(value)
    return found


def test_magic_numbers_match_python():
    magic = constants("Magic.mqh")
    assert magic["BM_MAGIC_BASE"] == execution.MAGIC_BASE
    assert magic["BM_MAGIC_SPAN"] == execution.OWN_MAGIC_SPAN
    assert {"A": magic["BM_HALF_A"], "B": magic["BM_HALF_B"]} == execution.HALF_CODES


def test_channel_folder_matches_python():
    assert constants("Channel.mqh")["BM_CHANNEL_ROOT"] == execution.CHANNEL_ROOT


def test_message_names_and_version_match_python():
    """T60 y T61: la versión del formato, los archivos del estado y de la lista de activos, las carpetas de pedidos y
    respuestas y los tipos de pedido."""
    channel, requests = constants("Channel.mqh"), constants("Requests.mqh")
    assert channel["BM_PROTOCOL_VERSION"] == execution_channel.PROTOCOL_VERSION
    assert channel["BM_STATUS_FILE"] == execution_channel.STATUS + execution_channel.MESSAGE_SUFFIX
    assert channel["BM_SYMBOLS_FILE"] == execution_channel.SYMBOLS + execution_channel.MESSAGE_SUFFIX
    assert (requests["BM_REQUESTS_DIR"], requests["BM_RESPONSES_DIR"]) == (execution_channel.REQUESTS,
                                                                           execution_channel.RESPONSES)
    assert (requests["BM_REQUEST_CANDLES"], requests["BM_REQUEST_DEALS"]) == (execution_channel.REQUEST_CANDLES,
                                                                              execution_channel.REQUEST_DEALS)


def test_the_program_places_on_the_demo_since_t76():
    """T76 (2026-11-27): la colocación en la demo está encendida (antes, T63 la exigía apagada: ninguna tarea
    colocaba en la demo salvo T76). Sigue sin enviar nada si el modo no es `confirm` o `auto`, si falta el golden
    master o si el apagado de emergencia está activo; y el programa no arranca en una cuenta que no sea demo."""
    assert constants("Trade.mqh")["BM_DEMO_PLACEMENT_ENABLED"] is True
