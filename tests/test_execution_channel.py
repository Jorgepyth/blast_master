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
    Deal,
    FileChannel,
    MinuteCandle,
    RequestFailed,
    ResponseTimeout,
    Instruction,
    decode,
    encode,
    instruction_expiry,
    main,
    parse_event_line,
    parse_status,
    parse_utc,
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
    caps_checked_utc=at("2026-11-02 12:45:23"), spread_max_price=Decimal("1.0"), spread_max_pct_of_risk=Decimal("10"),
    max_exposed_analyses=3, risk_cap_tolerance=Decimal("0.05"), commission_per_lot=Decimal("0"),
    contract_size=Decimal("1"), volume_min=Decimal("0.1"), volume_step=Decimal("0.1"), protection_timeout_s=10)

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
caps_state=ok@2026-11-02T12:45:23Z
spread_max_price=1.0
spread_max_pct_of_risk=10
max_exposed_analyses=3
risk_cap_tolerance=0.05
commission_per_lot=0
contract_size=1
volume_min=0.1
volume_step=0.1
protection_timeout_s=10""".split("\n")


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


# --- T15: el estado y la lista de activos -----------------------------------------------------------------------------

# plan.md §2.4 (fragmento), con un número de cuenta de prueba y las sesiones completas
STATUS_EXAMPLE = {
    "written_utc": "2026-11-02T12:45:20Z",
    "account_login": "1234544",
    "account_server": "ICMarketsSC-Demo",
    "account_trade_mode": "demo",
    "margin_mode": "hedging",
    "currency": "USD",
    "balance": "10000.00",
    "terminal_trade_allowed": "1",
    "ea_trade_allowed": "1",
    "US500.bid": "7686.00",
    "US500.ask": "7686.50",
    "US500.last_tick_server": "2026-11-02T14:45:19",
    "US500.contract_size": "1",
    "US500.tick_value": "0.01",
    "US500.tick_size": "0.01",
    "US500.volume_min": "0.1",
    "US500.volume_step": "0.1",
    "US500.volume_max": "250",
    "US500.stops_level": "0",
    "US500.trade_open": "1",
    "US500.sessions": "MON 01:05-23:15;TUE 01:05-23:15;WED 01:05-23:15;THU 01:05-23:15;FRI 01:05-22:00",
}


def write_status(root, fields=STATUS_EXAMPLE):
    os.makedirs(root, exist_ok=True)
    with open(os.path.join(root, "status.txt"), "wb") as f:
        f.write(encode(fields))


def test_reads_the_plan_status_example(tmp_path):
    write_status(tmp_path)
    status = FileChannel(str(tmp_path)).read_status()
    assert status.written_utc == at("2026-11-02 12:45:20")
    assert (status.account_login, status.account_server, status.account_trade_mode, status.margin_mode,
            status.currency) == ("1234544", "ICMarketsSC-Demo", "demo", "hedging", "USD")
    assert status.balance == Decimal("10000.00")
    assert status.terminal_trade_allowed is True and status.ea_trade_allowed is True
    us500 = status.symbols["US500"]
    assert (us500.bid, us500.ask, us500.spread) == (Decimal("7686.00"), Decimal("7686.50"), Decimal("0.50"))
    assert (us500.contract_size, us500.tick_value, us500.tick_size) == (Decimal("1"), Decimal("0.01"), Decimal("0.01"))
    assert (us500.volume_min, us500.volume_step, us500.volume_max) == (Decimal("0.1"), Decimal("0.1"), Decimal("250"))
    assert us500.stops_level == 0 and us500.trade_open is True
    assert us500.last_tick_server == "2026-11-02T14:45:19"
    assert us500.sessions.startswith("MON 01:05-23:15;")
    assert status.extra == {}
    assert status.age_seconds(at("2026-11-02 12:45:50")) == 30


def test_no_status_yet(tmp_path):
    assert FileChannel(str(tmp_path)).read_status() is None


def test_missing_data_is_none_for_the_rules_to_judge():
    status = parse_status({"US500.bid": "7686.00"})
    assert status.written_utc is None and status.balance is None and status.account_trade_mode is None
    assert status.symbols["US500"].ask is None and status.symbols["US500"].spread is None


def test_symbol_names_with_dots_and_unknown_keys():
    status = parse_status({"US500.cash.bid": "1", "last_alive_utc": "2026-11-02T12:45:20Z", "US500.colour": "red"})
    assert status.symbols["US500.cash"].bid == Decimal("1")
    assert status.extra == {"last_alive_utc": "2026-11-02T12:45:20Z", "US500.colour": "red"}


@pytest.mark.parametrize("fields", [
    {"balance": "ten"},
    {"balance": "NaN"},
    {"US500.bid": "7686,00"},
    {"US500.trade_open": "yes"},
    {"terminal_trade_allowed": "true"},
    {"written_utc": "2026-11-02 12:45:20"},
    {"written_utc": "2026-11-02T12:45:20+00:00"},
])
def test_unreadable_values_are_malformed(fields):
    with pytest.raises(ChannelFileError) as e:
        parse_status(fields)
    assert e.value.code == ERROR_MALFORMED


def test_parse_utc_with_milliseconds():
    assert parse_utc("2026-11-02T12:46:01.123Z") == at("2026-11-02 12:46:01") + timedelta(milliseconds=123)


def test_writes_symbols_it_receives(tmp_path):
    channel = FileChannel(str(tmp_path))
    channel.write_symbols(["XAUUSD", "US500", "BTCUSD", "USTEC", "US500"], written_utc=at("2026-11-02 12:45:20"))
    assert channel.read_message("symbols") == {"written_utc": "2026-11-02T12:45:20Z",
                                               "symbols": "BTCUSD,US500,USTEC,XAUUSD"}


def test_empty_symbol_list_is_allowed(tmp_path):
    channel = FileChannel(str(tmp_path))
    channel.write_symbols([], written_utc=at("2026-11-02 12:45:20"))
    assert channel.read_message("symbols")["symbols"] == ""


@pytest.mark.parametrize("bad", ["US 500", "A,B", "", "año"])
def test_bad_symbol_names_are_refused(tmp_path, bad):
    with pytest.raises(ValueError, match="symbol"):
        FileChannel(str(tmp_path)).write_symbols([bad], written_utc=at("2026-11-02 12:45:20"))


def account_in(tmp_path, login="1234544"):
    return BrokerAccount(login=login, server="ICMarketsSC-Demo", kind="demo", mode="suggest",
                         common_files_dir=str(tmp_path))


@pytest.mark.parametrize("change", [dict(spread_max_price=None), dict(commission_per_lot=Decimal("-1")),
                                    dict(max_exposed_analyses=0), dict(max_exposed_analyses=True),
                                    dict(protection_timeout_s=0), dict(protection_timeout_s=True)])
def test_an_order_without_valid_limits_is_refused(change):
    """T62: el programa verifica con los límites que trae la orden; sin ellos no se arma."""
    with pytest.raises(ValueError):
        replace(PLAN_EXAMPLE, **change)


def test_status_command_prints_the_status_with_its_age(tmp_path, capsys):
    write_status(tmp_path / "BlastMaster" / "1234544")
    assert main(["status"], account=account_in(tmp_path), now_utc=at("2026-11-02 12:45:50")) == 0
    out = capsys.readouterr().out
    assert "Account 1234544 on ICMarketsSC-Demo (demo, hedging, USD), balance 10000.00" in out
    assert "Written 2026-11-02T12:45:20Z, 30 s ago" in out
    assert "US500: bid 7686.00 ask 7686.50 spread 0.50 open True" in out


def test_market_hours_command_prints_the_env_line(tmp_path, capsys):
    """T69: la línea de `MARKET_HOURS` sale de las sesiones del estado, con `,` entre días."""
    write_status(tmp_path / "BlastMaster" / "1234544")
    assert main(["market-hours"], account=account_in(tmp_path)) == 0
    assert capsys.readouterr().out.strip() == (
        "MARKET_HOURS=US500=MON 01:05-23:15,TUE 01:05-23:15,WED 01:05-23:15,THU 01:05-23:15,FRI 01:05-22:00")


def test_status_command_without_status(tmp_path, capsys):
    assert main(["status"], account=account_in(tmp_path)) == 1
    assert "No status yet" in capsys.readouterr().err


def test_status_command_without_channel(capsys):
    account = BrokerAccount(login=None, server="ICMarketsSC-Demo", kind="demo", mode="off", common_files_dir=None)
    assert main(["status"], account=account) == 1
    assert "not configured" in capsys.readouterr().err


def test_status_command_with_a_corrupt_status(tmp_path, capsys):
    folder = tmp_path / "BlastMaster" / "1234544"
    write_status(folder)
    data = (folder / "status.txt").read_bytes().replace(b"balance=10000.00", b"balance=99999.00")
    (folder / "status.txt").write_bytes(data)
    assert main(["status"], account=account_in(tmp_path)) == 1
    assert "bad_checksum" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [[], ["state"], ["status", "extra"]])
def test_status_command_usage(argv, capsys):
    assert main(argv) == 2


# --- T16: eventos -----------------------------------------------------------------------------------------------------

# plan.md §2.4
FILLED = ("at=2026-11-02T12:46:01.123Z|uid=ea-1234544-000123|plan=1000042|half=A|kind=filled|ticket=9876543|"
          "price=7685.80|volume=0.1|deal_reason=expert")
PLACED = "at=2026-11-02T12:45:58Z|uid=ea-1234544-000122|plan=1000042|kind=placed"
FILLED_B = "at=2026-11-02T12:46:01.200Z|uid=ea-1234544-000124|plan=1000042|half=B|kind=filled|price=7685.80"


def write_log(root, name, data):
    folder = root / "events"
    folder.mkdir(exist_ok=True)
    (folder / name).write_bytes(data)


def test_parse_the_plan_event_example():
    event = parse_event_line(FILLED)
    assert (event.uid, event.kind, event.plan_number, event.half) == ("ea-1234544-000123", "filled", 1000042, "A")
    assert event.at_utc == at("2026-11-02 12:46:01") + timedelta(milliseconds=123)
    assert event.fields["price"] == "7685.80" and event.fields["deal_reason"] == "expert"


def test_reads_complete_lines_in_order(tmp_path):
    write_log(tmp_path, "20261102.log", f"{PLACED}\n{FILLED}\n".encode())
    read = FileChannel(str(tmp_path)).read_events()
    assert [e.uid for e in read.events] == ["ea-1234544-000122", "ea-1234544-000123"]
    assert read.problems == [] and read.pending == 0


def test_line_cut_in_the_middle_is_ignored_until_complete(tmp_path):
    channel = FileChannel(str(tmp_path))
    write_log(tmp_path, "20261102.log", f"{PLACED}\n{FILLED[:40]}".encode())
    read = channel.read_events()
    assert [e.kind for e in read.events] == ["placed"]
    assert read.pending == 1 and read.problems == []
    write_log(tmp_path, "20261102.log", f"{PLACED}\n{FILLED}\n".encode())     # el programa terminó la línea
    read = channel.read_events()
    assert [e.kind for e in read.events] == ["placed", "filled"] and read.pending == 0


def test_repeated_event_is_read_once(tmp_path):
    write_log(tmp_path, "20261102.log", f"{PLACED}\n{FILLED}\n{FILLED}\n".encode())
    write_log(tmp_path, "20261103.log", f"{FILLED}\n{FILLED_B}\n".encode())   # repetido en el archivo del día siguiente
    read = FileChannel(str(tmp_path)).read_events()
    assert [e.uid for e in read.events] == ["ea-1234544-000122", "ea-1234544-000123", "ea-1234544-000124"]
    assert read.problems == []


def test_same_uid_with_other_data_is_a_problem(tmp_path):
    other = FILLED.replace("price=7685.80", "price=7690.00")
    write_log(tmp_path, "20261102.log", f"{FILLED}\n{other}\n".encode())
    read = FileChannel(str(tmp_path)).read_events()
    assert [e.fields["price"] for e in read.events] == ["7685.80"]
    assert [(p.source, p.reason) for p in read.problems] == [("events/20261102.log:2", "uid_conflict")]


@pytest.mark.parametrize("line", [
    "uid=x|kind=filled",                                  # sin hora
    "at=2026-11-02T12:46:01Z|kind=filled",                # sin uid
    "at=2026-11-02T12:46:01Z|uid=x",                      # sin tipo
    "at=2026-11-02 12:46:01|uid=x|kind=filled",           # hora sin formato UTC
    "at=2026-11-02T12:46:01Z|uid=x|kind=filled|plan=abc",
    "at=2026-11-02T12:46:01Z|uid=x|kind=filled|half=C",
    "at=2026-11-02T12:46:01Z|uid=x|kind=filled|no-equals",
    "at=2026-11-02T12:46:01Z|uid=x|kind=filled|kind=placed",
])
def test_unreadable_complete_lines_are_reported(tmp_path, line):
    write_log(tmp_path, "20261102.log", f"{PLACED}\n{line}\n".encode())
    read = FileChannel(str(tmp_path)).read_events()
    assert [e.kind for e in read.events] == ["placed"]
    assert [(p.source, p.reason) for p in read.problems] == [("events/20261102.log:2", "bad_line")]


def test_non_ascii_line_is_reported(tmp_path):
    write_log(tmp_path, "20261102.log", "at=2026-11-02T12:46:01Z|uid=x|kind=filled|note=año\n".encode("utf-8"))
    assert FileChannel(str(tmp_path)).read_events().problems[0].reason == "bad_line"


def test_crlf_blank_lines_and_other_files(tmp_path):
    write_log(tmp_path, "20261102.log", f"{PLACED}\r\n\r\n{FILLED}\r\n".encode())
    write_log(tmp_path, ".20261102.log.tmp", b"garbage")
    write_log(tmp_path, "notes.txt", b"garbage")
    read = FileChannel(str(tmp_path)).read_events()
    assert [e.kind for e in read.events] == ["placed", "filled"] and read.problems == []


def test_no_events_folder(tmp_path):
    read = FileChannel(str(tmp_path)).read_events()
    assert (read.events, read.problems, read.pending) == ([], [], 0)


# --- T17: pedidos y respuestas ----------------------------------------------------------------------------------------

class FakeClock:
    """Reloj que avanza solo cuando el canal espera."""

    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now


def responder(channel, clock, answer, after_waits=1):
    """Una función de espera que, a la `after_waits`-ésima espera, hace de programa automático: lee el pedido y escribe
    la respuesta que arma `answer(request)`."""
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        clock.now += timedelta(seconds=seconds)
        if len(waits) == after_waits:
            folder = os.path.join(channel.root, "requests")
            (name,) = [n for n in os.listdir(folder) if n.endswith(".txt")]
            request = channel.read_message(f"requests/{name[:-4]}")
            fields = answer(request)
            if fields is not None:
                channel.write_message(f"responses/{request['request_id']}", fields)
    sleep.waits = waits
    return sleep


CANDLES = [("2026-11-02T12:34:00Z", "7690.10", "7691.00", "7689.50", "7690.80"),
           ("2026-11-02T12:35:00Z", "7690.80", "7692.25", "7690.00", "7692.00")]


def candles_answer(request):
    fields = {"request_id": request["request_id"], "kind": request["kind"], "status": "ok", "count": len(CANDLES)}
    fields.update({f"candle.{n}": ",".join(c) for n, c in enumerate(CANDLES, start=1)})
    return fields


def test_candles_round_trip(tmp_path):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    seen = {}

    def answer_and_keep(request):
        seen.update(request)
        return candles_answer(request)

    sleep = responder(channel, clock, answer_and_keep, after_waits=2)
    candles = channel.request_candles("US500", at("2026-11-02 12:34:25"), at("2026-11-02 12:45:20"), timeout_s=10,
                                      clock=clock, sleep=sleep, poll_s=0.5)
    assert candles == [
        MinuteCandle(at("2026-11-02 12:34:00"), Decimal("7690.10"), Decimal("7691.00"), Decimal("7689.50"),
                     Decimal("7690.80")),
        MinuteCandle(at("2026-11-02 12:35:00"), Decimal("7690.80"), Decimal("7692.25"), Decimal("7690.00"),
                     Decimal("7692.00"))]
    assert {k: seen[k] for k in ("kind", "symbol", "from_utc", "to_utc")} == {
        "kind": "candles_1m", "symbol": "US500", "from_utc": "2026-11-02T12:34:25Z", "to_utc": "2026-11-02T12:45:20Z"}
    assert sleep.waits == [0.5, 0.5]
    assert os.listdir(tmp_path / "requests") == [] and os.listdir(tmp_path / "responses") == []   # se limpia


def test_deals_round_trip(tmp_path):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))

    def answer(request):
        assert request["since_utc"] == "2026-11-02T06:00:00Z"
        return {"request_id": request["request_id"], "kind": "deals", "status": "ok", "count": 2,
                "deal.1.ticket": "9876543", "deal.1.time": "2026-11-02T12:46:01Z", "deal.1.type": "sell",
                "deal.1.entry": "in", "deal.1.symbol": "US500", "deal.1.volume": "0.1", "deal.1.price": "7685.80",
                "deal.1.profit": "0.00", "deal.1.commission": "0.00", "deal.1.swap": "0.00",
                "deal.1.magic": "300310000421", "deal.1.position_id": "555", "deal.1.reason": "expert",
                "deal.2.ticket": "9876600", "deal.2.time": "2026-11-02T13:00:00Z", "deal.2.type": "balance",
                "deal.2.profit": "500.00"}

    deals = channel.request_deals(at("2026-11-02 06:00:00"), timeout_s=10, clock=clock,
                                  sleep=responder(channel, clock, answer))
    assert deals[0] == Deal(ticket=9876543, time=at("2026-11-02 12:46:01"), type="sell", entry="in", symbol="US500",
                            volume=Decimal("0.1"), price=Decimal("7685.80"), profit=Decimal("0.00"),
                            commission=Decimal("0.00"), swap=Decimal("0.00"), magic=300310000421, position_id=555,
                            reason="expert")
    assert deals[1] == Deal(ticket=9876600, time=at("2026-11-02 13:00:00"), type="balance", profit=Decimal("500.00"))


def test_response_that_never_arrives(tmp_path):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    sleep = responder(channel, clock, lambda request: None)
    with pytest.raises(ResponseTimeout, match="candles_1m"):
        channel.request_candles("US500", at("2026-11-02 12:34:25"), at("2026-11-02 12:45:20"), timeout_s=3,
                                clock=clock, sleep=sleep, poll_s=0.5)
    assert sleep.waits == [0.5] * 6                         # 3 s de espera
    assert os.listdir(tmp_path / "requests") == []          # el pedido se borra: el programa no lo atiende tarde


def test_program_reports_an_error(tmp_path):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    answer = lambda r: {"request_id": r["request_id"], "kind": r["kind"], "status": "error",
                        "error": "symbol US500 not in Market Watch"}
    with pytest.raises(RequestFailed, match="Market Watch"):
        channel.request_candles("US500", at("2026-11-02 12:34:25"), at("2026-11-02 12:45:20"), timeout_s=3,
                                clock=clock, sleep=responder(channel, clock, answer))


def test_response_to_another_request_is_refused(tmp_path):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    answer = lambda r: dict(candles_answer(r), kind="deals")
    with pytest.raises(ChannelFileError, match="does not answer"):
        channel.request_candles("US500", at("2026-11-02 12:34:25"), at("2026-11-02 12:45:20"), timeout_s=3,
                                clock=clock, sleep=responder(channel, clock, answer))


@pytest.mark.parametrize("change", [
    {"count": "3"},                                                        # falta una vela
    {"count": "x"},
    {"candle.3": "2026-11-02T12:36:00Z,1,1,1,1"},                          # sobra una vela
    {"candle.2": "2026-11-02T12:34:00Z,7690.80,7692.25,7690.00,7692.00"},  # hora repetida
    {"candle.2": "2026-11-02T12:35:00Z,7690.80,7692.25,7690.00"},          # faltan precios
    {"candle.2": "2026-11-02T12:35:00Z,7690.80,7689.00,7690.00,7692.00"},  # máximo debajo del cierre
    {"candle.2": "2026-11-02 12:35:00,7690.80,7692.25,7690.00,7692.00"},   # hora sin formato UTC
])
def test_bad_candle_responses_are_malformed(tmp_path, change):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    with pytest.raises(ChannelFileError) as e:
        channel.request_candles("US500", at("2026-11-02 12:34:25"), at("2026-11-02 12:45:20"), timeout_s=3,
                                clock=clock, sleep=responder(channel, clock, lambda r: dict(candles_answer(r), **change)))
    assert e.value.code == ERROR_MALFORMED


@pytest.mark.parametrize("extra", [
    {"deal.2.ticket": "1"},                     # un número fuera de count
    {"deal.1.colour": "red"},                   # dato desconocido
    {"deal.1.magic": "3.5"},
])
def test_bad_deal_responses_are_malformed(tmp_path, extra):
    channel = FileChannel(str(tmp_path))
    clock = FakeClock(at("2026-11-02 12:45:20"))
    answer = lambda r: {"request_id": r["request_id"], "kind": "deals", "status": "ok", "count": 1,
                        "deal.1.ticket": "1", "deal.1.time": "2026-11-02T12:46:01Z", "deal.1.type": "sell", **extra}
    with pytest.raises(ChannelFileError):
        channel.request_deals(at("2026-11-02 06:00:00"), timeout_s=3, clock=clock,
                              sleep=responder(channel, clock, answer))


def test_delete_message_refuses_mnt_c_in_tests():
    with pytest.raises(ChannelWriteRefused):
        FileChannel(WINDOWS_COMMON).delete_message("requests/x")


# --- T18: apagado de emergencia ---------------------------------------------------------------------------------------

def test_kill_switch_on_and_off(tmp_path):
    channel = FileChannel(str(tmp_path))
    assert not channel.kill_switch_on()
    channel.set_kill_switch(True, at_utc=at("2026-11-05 15:20:00"), by="cli")
    assert channel.kill_switch_on()
    flag = tmp_path / "kill_switch.flag"
    assert decode(flag.read_bytes()) == {"state": "on", "at_utc": "2026-11-05T15:20:00Z", "by": "cli"}
    channel.set_kill_switch(False, at_utc=at("2026-11-05 16:00:00"), by="cli")
    assert not channel.kill_switch_on() and not flag.exists()


def test_kill_switch_repeated_states_change_nothing(tmp_path):
    channel = FileChannel(str(tmp_path))
    channel.set_kill_switch(False, at_utc=at("2026-11-05 15:00:00"), by="cli")     # apagado y apagar: nada
    channel.set_kill_switch(True, at_utc=at("2026-11-05 15:20:00"), by="cli")
    channel.set_kill_switch(True, at_utc=at("2026-11-05 15:30:00"), by="menu")    # ya encendido: queda el primero
    assert decode((tmp_path / "kill_switch.flag").read_bytes())["at_utc"] == "2026-11-05T15:20:00Z"
    assert os.listdir(tmp_path) == ["kill_switch.flag"]


def test_kill_switch_refuses_mnt_c_in_tests():
    with pytest.raises(ChannelWriteRefused):
        FileChannel(WINDOWS_COMMON).set_kill_switch(True, at_utc=at("2026-11-05 15:20:00"), by="cli")
    with pytest.raises(ChannelWriteRefused):
        FileChannel(WINDOWS_COMMON).set_kill_switch(False, at_utc=at("2026-11-05 15:20:00"), by="cli")


def test_status_server_offset():
    assert parse_status({"server_utc_offset_s": "7200"}).server_utc_offset_s == 7200
    assert parse_status({"server_utc_offset_s": "-3600"}).server_utc_offset_s == -3600
    assert parse_status({}).server_utc_offset_s is None
    with pytest.raises(ChannelFileError):
        parse_status({"server_utc_offset_s": "7200.5"})


def test_status_positions():
    fields = {"position.1.ticket": "9876544", "position.1.magic": "300310000421", "position.1.symbol": "US500",
              "position.1.side": "sell", "position.1.volume": "0.1", "position.1.price_open": "7685.80",
              "position.1.sl": "7726.00", "position.1.tp": "0"}
    (position,) = parse_status(fields).positions
    assert (position.ticket, position.magic, position.side, position.sl, position.tp) == (
        9876544, 300310000421, "sell", Decimal("7726.00"), None)
    assert parse_status({}).positions == []


@pytest.mark.parametrize("fields", [
    {"position.2.ticket": "1"},                                   # numeración que no empieza en 1
    {"position.1.ticket": "1"},                                   # faltan datos
])
def test_bad_status_positions(fields):
    with pytest.raises(ChannelFileError):
        parse_status(fields)
