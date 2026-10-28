"""
tests/test_config_broker_account.py — la cuenta del broker y la carpeta del canal (spec 003, T3; RF-22, RF-62; plan.md
§2.4, T25, T29).

La carpeta del canal sale de `MT5_COMMON_FILES_DIR/BlastMaster/<número de cuenta>`. Sin la carpeta o sin el número,
el canal queda desactivado con un error claro: nunca se arma una ruta por defecto.
"""
import pytest

import config.execution as execution_config
from config.execution import (
    BrokerAccount,
    ChannelNotConfigured,
    ExecutionConfigError,
    broker_account_from_config,
    load_execution_config,
)

COMMON = "/mnt/c/Users/x/AppData/Roaming/MetaQuotes/Terminal/Common/Files"


def test_channel_dir_is_derived_from_the_login():
    cfg = load_execution_config({"MT5_COMMON_FILES_DIR": COMMON, "DEMO_ACCOUNT_LOGIN": "12345678",
                                 "EXECUTION_MODE": "suggest"})
    account = broker_account_from_config(cfg)
    assert account == BrokerAccount(login="12345678", server="ICMarketsSC-Demo", kind="demo", mode="suggest",
                                    common_files_dir=COMMON)
    assert account.channel_enabled
    assert account.channel_dir == f"{COMMON}/BlastMaster/12345678"


def test_trailing_slash_in_common_dir_is_harmless():
    account = broker_account_from_config(load_execution_config({"MT5_COMMON_FILES_DIR": COMMON + "/",
                                                                "DEMO_ACCOUNT_LOGIN": "12345678"}))
    assert account.channel_dir == f"{COMMON}/BlastMaster/12345678"


def test_without_common_files_dir_the_channel_is_disabled():
    account = broker_account_from_config(load_execution_config({"DEMO_ACCOUNT_LOGIN": "12345678"}))
    assert not account.channel_enabled
    with pytest.raises(ChannelNotConfigured, match="MT5_COMMON_FILES_DIR"):
        account.channel_dir


def test_without_login_the_channel_is_disabled():
    account = broker_account_from_config(load_execution_config({"MT5_COMMON_FILES_DIR": COMMON}))
    assert not account.channel_enabled
    with pytest.raises(ChannelNotConfigured, match="DEMO_ACCOUNT_LOGIN"):
        account.channel_dir


def test_channel_not_configured_is_a_config_error():
    assert issubclass(ChannelNotConfigured, ExecutionConfigError)


@pytest.mark.parametrize("login", ["12a45678", "../12345678", "123 456"])
def test_login_must_be_digits(login):
    with pytest.raises(ExecutionConfigError, match="DEMO_ACCOUNT_LOGIN"):
        BrokerAccount(login=login, server="ICMarketsSC-Demo", kind="demo", mode="off", common_files_dir=COMMON)


def test_only_demo_accounts_are_supported():
    with pytest.raises(ExecutionConfigError, match="demo"):
        BrokerAccount(login="12345678", server="ICMarketsSC-Live", kind="real", mode="off", common_files_dir=COMMON)


def test_module_account_never_invents_a_path():
    account = execution_config.BROKER_ACCOUNT
    assert account.kind == "demo"
    if execution_config.CONFIG.mt5_common_files_dir is None:
        assert not account.channel_enabled
