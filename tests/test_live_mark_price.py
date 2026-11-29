"""
tests/test_live_mark_price.py — el Mark Price sale del precio vivo de MetaTrader (spec 003, T76f): se lee del último
estado del programa automático, solo si es reciente, y nunca levanta (RF-62: solo lectura).
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import cli.main as cli
from tests.test_execution_engine_plan import world  # noqa: F401 (fixture)
from tools.execution_channel import FileChannel
from tools.execution_engine import read_live_mark_price

UTC = timezone.utc


def read(ctx, world, asset="US500", symbol_map=None, channel="ctx"):  # noqa: F811
    return read_live_mark_price(asset, channel=ctx.channel if channel == "ctx" else channel,
                                symbol_map=symbol_map or {"US500": "US500"}, now_utc=world.clock(),
                                max_age_s=60, max_skew_s=5)


def test_a_fresh_status_gives_the_bid_and_the_time_of_the_status(world):  # noqa: F811
    ctx, _ = world()
    mark, reason = read(ctx, world)
    assert reason == "" and mark.symbol == "US500"
    assert mark.price == Decimal("7686.00")                                   # el precio de venta, no el de compra
    assert mark.at_gt == datetime(2026, 11, 2, 6, 45, 20)                     # 12:45:20Z en hora de Guatemala


def test_an_old_status_is_not_a_price_for_now(world):  # noqa: F811
    ctx, _ = world()
    world.clock.now += timedelta(seconds=120)
    mark, reason = read(ctx, world)
    assert mark is None and "old" in reason


def test_a_status_from_the_future_beyond_the_skew_is_refused(world):  # noqa: F811
    ctx, _ = world()
    world.clock.now -= timedelta(seconds=30)
    mark, reason = read(ctx, world)
    assert mark is None and "old" in reason


def test_without_a_channel_there_is_no_price(world):  # noqa: F811
    ctx, _ = world()
    mark, reason = read(ctx, world, channel=None)
    assert mark is None and "not configured" in reason


def test_an_asset_without_a_metatrader_symbol(world):  # noqa: F811
    ctx, _ = world()
    mark, reason = read(ctx, world, asset="DOGE")
    assert mark is None and "no MetaTrader symbol" in reason


def test_a_symbol_the_program_does_not_report(world):  # noqa: F811
    ctx, _ = world()
    mark, reason = read(ctx, world, symbol_map={"US500": "NOPE"})
    assert mark is None and "no price for NOPE" in reason


def test_no_status_written_yet(world, tmp_path):  # noqa: F811
    ctx, _ = world()
    mark, reason = read(ctx, world, channel=FileChannel(str(tmp_path / "empty")))
    assert mark is None and "not written a status" in reason


# --- el envoltorio del CLI: `capture_live_mark_price` ---------------------------------------------------------------

def test_the_cli_takes_the_price_of_the_configured_channel(world, monkeypatch):  # noqa: F811
    ctx, _ = world()
    monkeypatch.setattr("config.execution.BROKER_ACCOUNT", ctx.account)
    assert cli.capture_live_mark_price("US500", now_utc=world.clock()) == (
        Decimal("7686.00"), datetime(2026, 11, 2, 6, 45, 20))


def test_the_cli_without_a_channel_saves_without_a_price_and_says_so(capsys):
    assert cli.capture_live_mark_price("US500") is None                          # el conftest: sin canal
    out = " ".join(capsys.readouterr().out.split())
    assert "Mark Price not taken from MetaTrader" in out and "not configured" in out
    assert "repair menu" in out


def test_the_cli_with_an_old_status_does_not_use_it(world, monkeypatch, capsys):  # noqa: F811
    ctx, _ = world()
    monkeypatch.setattr("config.execution.BROKER_ACCOUNT", ctx.account)
    assert cli.capture_live_mark_price("US500", now_utc=world.clock() + timedelta(minutes=10)) is None
    assert "old" in capsys.readouterr().out


def test_the_cli_never_raises_even_if_the_channel_breaks(world, monkeypatch, capsys):  # noqa: F811
    ctx, _ = world()
    monkeypatch.setattr("config.execution.BROKER_ACCOUNT", ctx.account)
    monkeypatch.setattr("tools.execution_channel.FileChannel.read_status",
                        lambda self: (_ for _ in ()).throw(RuntimeError("disk gone")))
    assert cli.capture_live_mark_price("US500", now_utc=world.clock()) is None
    assert "disk gone" in capsys.readouterr().out
