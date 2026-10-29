"""
tests/test_execution_channel.py — el canal con el programa automático (spec 003, T13 a T18; RF-28, RF-62, NFR-4; plan.md
§2.4, T27, T28).

Formato `key=value` con `version=1` en la primera línea y `checksum=<SHA-256>` en la última; escritura en un archivo
temporal y renombre; versión desconocida (`unsupported_version`); negativa a escribir bajo `/mnt/c` dentro de los
tests. Todo en `tmp_path`.
"""
import hashlib
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from config.execution import BrokerAccount, ChannelNotConfigured, load_execution_config
from tools import execution_channel as ec
from tools.execution_channel import (
    ERROR_BAD_CHECKSUM,
    ERROR_MALFORMED,
    ERROR_UNSUPPORTED_VERSION,
    Channel,
    ChannelFileError,
    ChannelWriteRefused,
    FileChannel,
    Instruction,
    decode,
    encode,
    instruction_expiry,
    utc_text,
)

# La orden del ejemplo de plan.md §2.4, sin las horas
ORDER = {
    "plan_number": 1000042,
    "trade_id": "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11",
    "account_login": "1234544",
    "symbol": "US500",
    "side": "sell",
    "volume_half": Decimal("0.1"),
    "stop": Decimal("7726.00"),
    "tp_a": Decimal("7646.00"),
    "tp_b": Decimal("7640.00"),
    "caps_state": "ok@2026-11-02T12:45:23Z",
}
AS_TEXT = {k: str(v) for k, v in ORDER.items()}


def checksum_of(lines):
    return hashlib.sha256("".join(line + "\n" for line in lines).encode("ascii")).hexdigest()


def raw(lines):
    """Un archivo armado a mano: las líneas, la suma de las líneas y un salto final."""
    return ("\n".join(lines) + f"\nchecksum={checksum_of(lines)}\n").encode("ascii")


# --- formato ----------------------------------------------------------------------------------------------------------

def test_encode_puts_version_first_and_checksum_last():
    lines = encode(ORDER).decode("ascii").split("\n")
    assert lines[0] == "version=1"
    assert lines[1:11] == [f"{k}={v}" for k, v in AS_TEXT.items()]
    assert lines[11] == f"checksum={checksum_of(lines[:11])}"
    assert lines[12:] == [""]                               # termina en salto de línea


def test_round_trip():
    assert decode(encode(ORDER)) == AS_TEXT


def test_decimals_never_use_exponent_notation():
    assert decode(encode({"x": Decimal("1E+2"), "y": Decimal("0.00001")})) == {"x": "100", "y": "0.00001"}


def test_crlf_from_metatrader_reads_the_same():
    assert decode(encode(ORDER).replace(b"\n", b"\r\n")) == AS_TEXT


def test_value_may_contain_equals_signs_and_spaces():
    fields = {"US500.sessions": "MON 01:05-23:15;TUE 01:05-23:15", "note": "a=b"}
    assert decode(encode(fields)) == fields


@pytest.mark.parametrize("fields, error", [
    ({"bad key": "x"}, ValueError),
    ({"a=b": "x"}, ValueError),
    ({"": "x"}, ValueError),
    ({"version": "2"}, ValueError),            # las claves del sobre las pone el canal
    ({"checksum": "x"}, ValueError),
    ({"note": "two\nlines"}, ValueError),
    ({"note": "carriage\rreturn"}, ValueError),
    ({"note": "año"}, ValueError),             # solo ASCII
    ({"price": 7726.0}, TypeError),            # float: los precios van en Decimal
    ({"flag": True}, TypeError),
    ({"none": None}, TypeError),
])
def test_encode_rejects_bad_fields(fields, error):
    with pytest.raises(error):
        encode(fields)


# --- lectura: suma, versión y archivos rotos --------------------------------------------------------------------------

def test_altered_value_fails_the_checksum():
    data = encode(ORDER).replace(b"volume_half=0.1", b"volume_half=0.9")
    with pytest.raises(ChannelFileError) as e:
        decode(data)
    assert e.value.code == ERROR_BAD_CHECKSUM


def test_altered_checksum_fails():
    data = encode(ORDER)
    flipped = data[:-2] + (b"0" if data[-2:-1] != b"0" else b"1") + b"\n"
    with pytest.raises(ChannelFileError) as e:
        decode(flipped)
    assert e.value.code == ERROR_BAD_CHECKSUM


def test_uppercase_checksum_is_accepted():
    lines = ["version=1", "a=1"]
    data = ("\n".join(lines) + f"\nchecksum={checksum_of(lines).upper()}").encode("ascii")
    assert decode(data) == {"a": "1"}


def test_unknown_version_is_refused_even_with_a_valid_checksum():
    with pytest.raises(ChannelFileError) as e:
        decode(raw(["version=2", "plan_number=1000042"]))
    assert e.value.code == ERROR_UNSUPPORTED_VERSION


@pytest.mark.parametrize("data", [
    b"",
    raw(["plan_number=1000042"]),                          # sin versión
    raw(["version=one", "a=1"]),
    raw(["a=1", "version=1"]),                             # versión fuera de la primera línea
    b"version=1\na=1\n",                                   # sin suma: cortado antes de la última línea
    b"version=1\na=1\nchecksum=abc\n",
    raw(["version=1", "a=1", "a=2"]),                      # clave repetida
    raw(["version=1", "no equals sign"]),
    raw(["version=1", "", "a=1"]),                         # línea vacía
    raw(["version=1", "checksum=" + "0" * 64, "a=1"]),     # suma en el medio
    raw(["version=1", "version=1"]),
    "version=1\nnote=año\n".encode("utf-8"),               # no ASCII
])
def test_malformed_files_are_refused(data):
    with pytest.raises(ChannelFileError) as e:
        decode(data)
    assert e.value.code == ERROR_MALFORMED


def test_truncated_file_is_never_accepted():
    """NFR-4: una orden escrita a medias nunca se ejecuta. Cualquier corte del archivo se rechaza."""
    data = encode(ORDER)
    for cut in range(len(data) - 1):                       # el último byte es el salto final, opcional
        with pytest.raises(ChannelFileError):
            decode(data[:cut])


# --- canal por archivos -----------------------------------------------------------------------------------------------

def test_channel_is_an_interface():
    with pytest.raises(TypeError):
        Channel()
    assert isinstance(FileChannel("x"), Channel)


def test_file_round_trip(tmp_path):
    channel = FileChannel(str(tmp_path))
    channel.write_message("instructions/1000042", ORDER)
    path = tmp_path / "instructions" / "1000042.txt"
    assert path.read_bytes() == encode(ORDER)
    assert channel.read_message("instructions/1000042") == AS_TEXT
    assert os.listdir(tmp_path / "instructions") == ["1000042.txt"]   # sin temporales sueltos


def test_top_level_address(tmp_path):
    FileChannel(str(tmp_path)).write_message("status", {"balance": Decimal("10000.00")})
    assert decode((tmp_path / "status.txt").read_bytes()) == {"balance": "10000.00"}


def test_missing_message_reads_as_none(tmp_path):
    assert FileChannel(str(tmp_path)).read_message("status") is None


def test_corrupt_file_raises_with_its_code(tmp_path):
    (tmp_path / "status.txt").write_bytes(raw(["version=9", "a=1"]))
    with pytest.raises(ChannelFileError) as e:
        FileChannel(str(tmp_path)).read_message("status")
    assert e.value.code == ERROR_UNSUPPORTED_VERSION


@pytest.mark.parametrize("address", ["", "../status", "instructions/../../x", "a//b", "/abs", "status.txt",
                                     "instructions/1000042/", "a b"])
def test_bad_addresses_are_refused(tmp_path, address):
    channel = FileChannel(str(tmp_path))
    with pytest.raises(ValueError, match="address"):
        channel.write_message(address, {"a": "1"})
    with pytest.raises(ValueError, match="address"):
        channel.read_message(address)


def test_the_final_name_appears_only_complete(tmp_path, monkeypatch):
    """NFR-4: mientras se escribe, solo existe un temporal oculto que no termina en `.txt`; el `.txt` aparece de una
    vez, con el renombre."""
    seen = {}
    real_replace = os.replace

    def spy(src, dst):
        seen["listing"] = sorted(os.listdir(os.path.dirname(dst)))
        seen["src"], seen["dst"] = os.path.basename(src), os.path.basename(dst)
        seen["content"] = open(src, "rb").read()
        real_replace(src, dst)

    monkeypatch.setattr(ec.os, "replace", spy)
    FileChannel(str(tmp_path)).write_message("instructions/1000042", ORDER)
    assert seen["dst"] == "1000042.txt"
    assert seen["listing"] == [seen["src"]]
    assert seen["src"].startswith(".") and seen["src"].endswith(".tmp")
    assert seen["content"] == encode(ORDER)


def test_failed_replace_keeps_the_old_file_and_leaves_no_temporary(tmp_path, monkeypatch):
    channel = FileChannel(str(tmp_path))
    channel.write_message("status", {"balance": "1"})

    def broken(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(ec.os, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        channel.write_message("status", {"balance": "2"})
    assert channel.read_message("status") == {"balance": "1"}
    assert os.listdir(tmp_path) == ["status.txt"]


def test_rewrite_replaces_the_whole_file(tmp_path):
    channel = FileChannel(str(tmp_path))
    channel.write_message("status", {"a": "1", "b": "2"})
    channel.write_message("status", {"a": "3"})
    assert channel.read_message("status") == {"a": "3"}


# --- cuenta del broker ------------------------------------------------------------------------------------------------

def test_for_account_uses_the_account_folder(tmp_path):
    account = BrokerAccount(login="1234544", server="ICMarketsSC-Demo", kind="demo", mode="suggest",
                            common_files_dir=str(tmp_path))
    channel = FileChannel.for_account(account)
    assert channel.root == os.path.join(str(tmp_path), "BlastMaster", "1234544")
    channel.write_message("status", {"a": "1"})
    assert (tmp_path / "BlastMaster" / "1234544" / "status.txt").exists()


def test_for_account_without_channel_configured():
    account = BrokerAccount(login=None, server="ICMarketsSC-Demo", kind="demo", mode="off", common_files_dir=None)
    with pytest.raises(ChannelNotConfigured):
        FileChannel.for_account(account)


# --- negativa a escribir bajo /mnt/c dentro de los tests (RF-62) ------------------------------------------------------

WINDOWS_COMMON = "/mnt/c/Users/test/AppData/Roaming/MetaQuotes/Terminal/Common/Files/BlastMaster/1234544"


def test_refuses_to_write_under_mnt_c_in_tests():
    """La negativa es del módulo, antes de tocar el disco: si fuera la guarda de `conftest.py`, el error sería
    `ForbiddenTestPathError` y no `ChannelWriteRefused`."""
    with pytest.raises(ChannelWriteRefused, match="/mnt/c"):
        FileChannel(WINDOWS_COMMON).write_message("instructions/1000042", ORDER)


def test_refuses_mnt_c_itself():
    with pytest.raises(ChannelWriteRefused):
        FileChannel("/mnt/c").write_message("status", {"a": "1"})


def test_refuses_a_link_that_leads_to_mnt_c(tmp_path):
    link = tmp_path / "common"
    os.symlink(WINDOWS_COMMON, link)
    with pytest.raises(ChannelWriteRefused, match="/mnt/c"):
        FileChannel(str(link)).write_message("status", {"a": "1"})


def test_similar_names_are_not_mnt_c(tmp_path):
    root = tmp_path / "mnt" / "cx"
    FileChannel(str(root)).write_message("status", {"a": "1"})
    assert (root / "status.txt").exists()


def test_outside_tests_mnt_c_is_allowed(monkeypatch):
    """Sin `PYTEST_CURRENT_TEST` (fuera de pytest) el chequeo deja pasar `/mnt/c`, que es donde vive el canal real. Se
    prueba solo el chequeo: escribir de verdad ahí lo impide la guarda de `conftest.py`."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    ec.check_write_allowed(os.path.join(WINDOWS_COMMON, "status.txt"))


# --- T14: la orden ----------------------------------------------------------------------------------------------------

CFG = load_execution_config({})
UTC = timezone.utc


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


PLAN_EXAMPLE = Instruction(
    plan_number=1000042, trade_id="4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11", account_login="1234544", symbol="US500",
    side="sell", volume_half=Decimal("0.1"), stop=Decimal("7726.00"), tp_a=Decimal("7646.00"), tp_b=Decimal("7640.00"),
    level_validation=Decimal("7640.00"), level_invalidation=Decimal("7726.00"), anchor_utc=at("2026-11-02 12:34:25"),
    saved_utc=at("2026-11-02 12:45:21"), risk_pct=Decimal("1.0"), balance_used=Decimal("10000.00"),
    caps_checked_utc=at("2026-11-02 12:45:23"))

# plan.md §2.4, con un número de cuenta de prueba en lugar de XXXXXX544
PLAN_EXAMPLE_LINES = """version=1
plan_number=1000042
trade_id=4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11
account_login=1234544
symbol=US500
side=sell
volume_half=0.1
stop=7726.00
tp_a=7646.00
tp_b=7640.00
level_validation=7640.00
level_invalidation=7726.00
anchor_utc=2026-11-02T12:34:25Z
saved_utc=2026-11-02T12:45:21Z
written_utc=2026-11-02T12:45:24Z
expires_utc=2026-11-02T12:46:24Z
risk_pct=1.0
balance_used=10000.00
caps_state=ok@2026-11-02T12:45:23Z""".split("\n")


def test_instruction_file_is_the_plan_example(tmp_path):
    channel = FileChannel(str(tmp_path))
    expires = channel.write_instruction(PLAN_EXAMPLE, written_utc=at("2026-11-02 12:45:24"), cfg=CFG)
    assert expires == at("2026-11-02 12:46:24")
    expected = "\n".join(PLAN_EXAMPLE_LINES) + f"\nchecksum={checksum_of(PLAN_EXAMPLE_LINES)}\n"
    assert (tmp_path / "instructions" / "1000042.txt").read_text(encoding="ascii") == expected
    assert channel.read_message("instructions/1000042")["expires_utc"] == "2026-11-02T12:46:24Z"


def test_expiry_written_right_after_saving_is_write_plus_60_s():
    """Modo auto: guardada 12:45:21, escrita 12:45:24 → vence 12:46:24 (escritura + 60 s)."""
    assert instruction_expiry(at("2026-11-02 12:45:21"), at("2026-11-02 12:45:24"), CFG) == at("2026-11-02 12:46:24")


def test_expiry_confirmed_late_is_save_plus_15_min():
    """Modo confirm: guardada 12:45:21, confirmada y escrita 12:59:51 → vence 13:00:21 (guardado + 15 min), antes que
    13:00:51 (escritura + 60 s)."""
    assert instruction_expiry(at("2026-11-02 12:45:21"), at("2026-11-02 12:59:51"), CFG) == at("2026-11-02 13:00:21")


def test_expiry_follows_the_configured_limits():
    cfg = load_execution_config({"CONFIRM_WINDOW_MIN": "5", "INSTRUCTION_MAX_AGE_S": "30"})
    assert instruction_expiry(at("2026-11-02 12:45:21"), at("2026-11-02 12:45:24"), cfg) == at("2026-11-02 12:45:54")
    assert instruction_expiry(at("2026-11-02 12:45:21"), at("2026-11-02 12:50:00"), cfg) == at("2026-11-02 12:50:21")


def test_an_order_that_would_be_born_expired_is_not_written(tmp_path):
    channel = FileChannel(str(tmp_path))
    with pytest.raises(ValueError, match="expire"):
        channel.write_instruction(PLAN_EXAMPLE, written_utc=at("2026-11-02 13:00:21"), cfg=CFG)
    assert not (tmp_path / "instructions").exists()


def test_times_are_converted_to_utc_and_truncated_to_the_second():
    guatemala = timezone(timedelta(hours=-6))
    assert utc_text(datetime(2026, 11, 2, 6, 45, 21, 987654, tzinfo=guatemala)) == "2026-11-02T12:45:21Z"


def test_times_without_zone_are_refused(tmp_path):
    with pytest.raises(ValueError, match="time zone"):
        utc_text(datetime(2026, 11, 2, 6, 45, 21))
    with pytest.raises(ValueError, match="time zone"):
        replace(PLAN_EXAMPLE, saved_utc=datetime(2026, 11, 2, 6, 45, 21))
    with pytest.raises(ValueError, match="time zone"):
        FileChannel(str(tmp_path)).write_instruction(PLAN_EXAMPLE, written_utc=datetime(2026, 11, 2, 12, 45), cfg=CFG)


@pytest.mark.parametrize("change, match", [
    (dict(side="short"), "side"),
    (dict(volume_half=Decimal("0")), "volume"),
    (dict(account_login="XXXXXX544"), "login"),
    (dict(plan_number=0), "plan number"),
    (dict(plan_number=True), "plan number"),
])
def test_instruction_refuses_bad_values(change, match):
    with pytest.raises(ValueError, match=match):
        replace(PLAN_EXAMPLE, **change)
