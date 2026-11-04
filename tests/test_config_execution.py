"""
tests/test_config_execution.py — configuración de la spec 003 (T2; RF-11, RF-14; spec.md "Configuración").

`load_execution_config` es una función pura sobre un diccionario de entorno: los tests no recargan el módulo (el patrón
de recarga ya dejó un atributo viejo en el paquete `config`, ver `tests/test_config_auto_resolution.py:22-27`).
"""
import os
from decimal import Decimal

import pytest

import config.execution as execution_config
from config.execution import ExecutionConfigError, load_execution_config


def test_defaults():
    cfg = load_execution_config({})
    assert cfg.mode == "off"
    assert cfg.risk_pct == Decimal("1.0")
    assert cfg.risk_cap_tolerance == Decimal("0.05")
    assert cfg.max_exposed_analyses == 3
    assert cfg.daily_loss_cap_pct == Decimal("3")
    assert cfg.weekly_loss_cap_pct == Decimal("6")
    assert cfg.confirm_window_min == 15
    assert cfg.instruction_max_age_s == 60
    assert cfg.data_max_age_s == 60
    assert cfg.clock_skew_max_s == 5
    assert cfg.account_status_interval_s == 10
    assert cfg.protection_timeout_s == 10
    assert cfg.status_check_timeout_s == 10
    assert cfg.unreconciled_after_h == 24
    assert cfg.spread_max_pct_of_risk == Decimal("10")
    assert cfg.spread_max_price == {}
    assert cfg.commission_per_lot == {}
    assert cfg.shadow_limit_expiry_h == 4
    assert cfg.demo_account_login is None
    assert cfg.demo_server == "ICMarketsSC-Demo"
    assert cfg.mt5_common_files_dir is None
    assert cfg.mt5_metaeditor_path == r"C:\Program Files\MetaTrader 5\MetaEditor64.exe"
    assert cfg.notion_origin_property is None
    assert cfg.market_hours == {}


@pytest.mark.parametrize("mode", ["off", "suggest", "confirm", "auto", " Confirm "])
def test_valid_modes(mode):
    assert load_execution_config({"EXECUTION_MODE": mode}).mode == mode.strip().lower()


def test_invalid_mode_is_rejected():
    with pytest.raises(ExecutionConfigError, match="EXECUTION_MODE"):
        load_execution_config({"EXECUTION_MODE": "live"})


def test_risk_pct_above_one_is_rejected():
    with pytest.raises(ExecutionConfigError, match="RISK_PCT"):
        load_execution_config({"RISK_PCT": "1.5"})


def test_risk_pct_can_be_stricter():
    assert load_execution_config({"RISK_PCT": "0.5"}).risk_pct == Decimal("0.5")


@pytest.mark.parametrize("key, looser", [
    ("RISK_PCT", "1.01"),
    ("RISK_CAP_TOLERANCE", "0.1"),
    ("MAX_EXPOSED_ANALYSES", "4"),
    ("DAILY_LOSS_CAP_PCT", "4"),
    ("WEEKLY_LOSS_CAP_PCT", "7"),
    ("CONFIRM_WINDOW_MIN", "20"),
    ("INSTRUCTION_MAX_AGE_S", "90"),
    ("DATA_MAX_AGE_S", "90"),
])
def test_decided_limits_cannot_be_loosened(key, looser):
    with pytest.raises(ExecutionConfigError, match=key):
        load_execution_config({key: looser})


@pytest.mark.parametrize("key, stricter, attr, expected", [
    ("MAX_EXPOSED_ANALYSES", "2", "max_exposed_analyses", 2),
    ("DAILY_LOSS_CAP_PCT", "2", "daily_loss_cap_pct", Decimal("2")),
    ("CONFIRM_WINDOW_MIN", "10", "confirm_window_min", 10),
])
def test_decided_limits_can_be_tightened(key, stricter, attr, expected):
    assert getattr(load_execution_config({key: stricter}), attr) == expected


@pytest.mark.parametrize("key, value", [
    ("RISK_PCT", "abc"),
    ("MAX_EXPOSED_ANALYSES", "1.5"),
    ("DATA_MAX_AGE_S", "0"),
    ("RISK_PCT", "0"),
    ("COMMISSION_PER_LOT", "XAUUSD=-1"),
    ("COMMISSION_PER_LOT", "7.00"),             # T70: un número sin activo no vale para todos
])
def test_bad_numbers_name_the_key(key, value):
    with pytest.raises(ExecutionConfigError, match=key):
        load_execution_config({key: value})


def test_commission_per_lot_is_per_symbol_and_accepts_zero_and_decimals():
    """T70: la demo no cobra comisión en ningún activo (2026-11-04); otra cuenta puede cobrar solo en algunos."""
    assert load_execution_config({"COMMISSION_PER_LOT": "XAUUSD=7.00; BTCUSD=0"}).commission_per_lot == {
        "XAUUSD": Decimal("7.00"), "BTCUSD": Decimal("0")}


def test_spread_max_price_per_symbol():
    cfg = load_execution_config({"SPREAD_MAX_PRICE": "XAUUSD=0.14; BTCUSD=15"})
    assert cfg.spread_max_price == {"XAUUSD": Decimal("0.14"), "BTCUSD": Decimal("15")}


@pytest.mark.parametrize("raw", ["XAUUSD", "XAUUSD=abc", "XAUUSD=-1", "=0.14"])
def test_spread_max_price_malformed(raw):
    with pytest.raises(ExecutionConfigError, match="SPREAD_MAX_PRICE"):
        load_execution_config({"SPREAD_MAX_PRICE": raw})


def test_market_hours_kept_raw_per_symbol():
    cfg = load_execution_config({"MARKET_HOURS": "XAUUSD=MON 01:05-23:58,TUE 01:05-23:58;BTCUSD=MON 00:00-24:00"})
    assert cfg.market_hours == {"XAUUSD": "MON 01:05-23:58,TUE 01:05-23:58", "BTCUSD": "MON 00:00-24:00"}


def test_optional_strings():
    cfg = load_execution_config({
        "DEMO_ACCOUNT_LOGIN": " 12345678 ",
        "MT5_COMMON_FILES_DIR": "/mnt/c/Users/x/AppData/Roaming/MetaQuotes/Terminal/Common/Files",
        "NOTION_ORIGIN_PROPERTY": "Origin",
        "DEMO_SERVER": "OtherServer-Demo",
    })
    assert cfg.demo_account_login == "12345678"
    assert cfg.mt5_common_files_dir == "/mnt/c/Users/x/AppData/Roaming/MetaQuotes/Terminal/Common/Files"
    assert cfg.notion_origin_property == "Origin"
    assert cfg.demo_server == "OtherServer-Demo"


def test_blank_values_count_as_unset():
    cfg = load_execution_config({"EXECUTION_MODE": "", "MT5_COMMON_FILES_DIR": "  ", "RISK_PCT": ""})
    assert cfg.mode == "off"
    assert cfg.mt5_common_files_dir is None
    assert cfg.risk_pct == Decimal("1.0")


def test_module_config_is_loaded():
    assert execution_config.CONFIG.mode in execution_config.EXECUTION_MODES


def test_every_key_is_in_env_template():
    template = open(os.path.join(execution_config.ROOT_DIR, ".env.template"), encoding="utf-8").read()
    for key in execution_config.ENV_KEYS:
        assert key in template, key
