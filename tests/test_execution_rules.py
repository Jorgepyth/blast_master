"""
tests/test_execution_rules.py — reglas puras al enviar (spec 003, T20 a T29; plan.md §3.2 a §3.5).

T20: el toque de un nivel con velas de 1 minuto y la cobertura del intervalo (RF-6, plan §3.2). Ejemplo: la venta de
US500 de plan.md §2.4, validación 7640 e invalidación 7726, ancla 12:34:25 UTC, envío 12:45:24 UTC.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import NamedTuple

import pytest

from config.execution import load_execution_config, magic_for
from core.execution_rules import (
    BUY,
    REASON_ALREADY_PROCESSED,
    REASON_BACKDATED,
    REASON_LEVEL_ALREADY_TOUCHED,
    REASON_CONTRACT_MISMATCH,
    REASON_DAILY_LOSS_CAP,
    REASON_MARKET_CLOSED,
    REASON_MAX_EXPOSURE,
    REASON_NOT_DEMO_ACCOUNT,
    REASON_SPREAD_TOO_WIDE,
    REASON_STALE_DATA,
    REASON_TEST_SESSION,
    REASON_TOUCH_UNKNOWN,
    REASON_WEEKLY_LOSS_CAP,
    SELL,
    ClosedTrade,
    contract_check,
    data_age_check,
    day_start_utc,
    demo_account_check,
    duplicate_check,
    eligibility_reason,
    exposure_check,
    level_touch_reason,
    loss_caps_check,
    market_closed_reason,
    next_monday_gt,
    parse_sessions,
    reference_balance,
    session_clock,
    spread_check,
    week_start_utc,
)

UTC = timezone.utc


class Bar(NamedTuple):
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


ANCHOR = at("2026-11-02 12:34:25")
NOW = at("2026-11-02 12:45:24")


def bars(start="2026-11-02 12:34:00", end="2026-11-02 12:45:00", high="7700", low="7680", skip=(), special=None):
    """Una vela por minuto entre `start` y `end`, con el mismo máximo y mínimo; `skip` son minutos sin vela y `special`
    cambia el máximo o el mínimo de alguno."""
    out, minute = [], at(start)
    special = special or {}
    while minute <= at(end):
        text = minute.strftime("%H:%M")
        if text not in skip:
            h, l = special.get(text, (high, low))
            out.append(Bar(minute, Decimal(l), Decimal(h), Decimal(l), Decimal(l)))
        minute += timedelta(minutes=1)
    return out


def sell(candles, **kw):
    return level_touch_reason(SELL, Decimal("7640"), Decimal("7726"), ANCHOR, NOW, candles, **kw)


def buy(candles, **kw):
    """La compra de US500: validación 7770, invalidación 7680 (plan §3.1 y T9)."""
    return level_touch_reason(BUY, Decimal("7770"), Decimal("7680"), ANCHOR, NOW, candles, **kw)


def test_no_touch_full_coverage():
    assert sell(bars()) is None
    assert buy(bars(low="7690")) is None


@pytest.mark.parametrize("special", [
    {"12:40": ("7700", "7640")},       # venta: el mínimo llega a la validación
    {"12:40": ("7726", "7680")},       # venta: el máximo llega a la invalidación
    {"12:44": ("7726.5", "7690")},     # y la pasa
])
def test_touch_in_a_sell(special):
    assert sell(bars(special=special)) == REASON_LEVEL_ALREADY_TOUCHED


@pytest.mark.parametrize("special", [
    {"12:40": ("7770", "7690")},       # compra: el máximo llega a la validación
    {"12:40": ("7700", "7680")},       # compra: el mínimo llega a la invalidación
])
def test_touch_in_a_buy(special):
    assert buy(bars(low="7690", special=special)) == REASON_LEVEL_ALREADY_TOUCHED


def test_the_candle_that_contains_the_anchor_counts():
    """La vela de 12:34 abre antes del ancla (12:34:25) pero la contiene: su toque cuenta, por las dudas."""
    assert sell(bars(special={"12:34": ("7700", "7639")})) == REASON_LEVEL_ALREADY_TOUCHED


def test_candles_outside_the_window_do_not_count():
    early = bars(start="2026-11-02 12:30:00", special={"12:33": ("7700", "7600")})       # antes de la vela del ancla
    assert sell(early) is None


def test_one_missing_minute_is_tolerated():
    assert sell(bars(skip=("12:40",))) is None


def test_hole_of_two_minutes_during_open_market():
    assert sell(bars(skip=("12:40", "12:41"))) == REASON_TOUCH_UNKNOWN


def test_hole_while_the_market_is_closed_is_fine():
    closed = {at("2026-11-02 12:40:00"), at("2026-11-02 12:41:00"), at("2026-11-02 12:42:00")}
    assert sell(bars(skip=("12:40", "12:41", "12:42")), is_open=lambda m: m not in closed) is None


def test_a_touch_wins_over_missing_coverage():
    assert sell(bars(skip=("12:38", "12:39"), special={"12:42": ("7700", "7600")})) == REASON_LEVEL_ALREADY_TOUCHED


@pytest.mark.parametrize("start, end, expected", [
    ("2026-11-02 12:35:00", "2026-11-02 12:45:00", None),                  # primera vela a 35 s del ancla
    ("2026-11-02 12:36:00", "2026-11-02 12:45:00", REASON_TOUCH_UNKNOWN),  # a 1 min 35 s: faltan 12:34 y 12:35
    ("2026-11-02 12:34:00", "2026-11-02 12:43:00", None),                  # última vela a 2 min 24 s de ahora
    ("2026-11-02 12:34:00", "2026-11-02 12:42:00", REASON_TOUCH_UNKNOWN),  # a 3 min 24 s
    ("2026-11-02 12:34:00", "2026-11-02 12:44:00", None),                  # sin la vela del minuto que se forma
])
def test_coverage_at_both_ends(start, end, expected):
    assert sell(bars(start=start, end=end)) == expected


def test_no_candles_at_all():
    assert sell([]) == REASON_TOUCH_UNKNOWN


def test_late_start_while_closed_is_fine():
    """Ancla en la pausa diaria: el mercado abre a las 12:40; las velas empiezan ahí."""
    assert sell(bars(start="2026-11-02 12:40:00"), is_open=lambda m: m >= at("2026-11-02 12:40:00")) is None


@pytest.mark.parametrize("candles", [[], bars()])
def test_direction_must_be_buy_or_sell(candles):
    with pytest.raises(ValueError, match="direction"):
        level_touch_reason("long", Decimal("7640"), Decimal("7726"), ANCHOR, NOW, candles)


# --- T21: edad de los datos y relojes ---------------------------------------------------------------------------------

WRITTEN = at("2026-11-02 12:45:20")


def age(now_offset_s, windows_offset_s=0.0, written=WRITTEN):
    now = WRITTEN + timedelta(seconds=now_offset_s)
    return data_age_check(written, now, now - timedelta(seconds=windows_offset_s), max_age_s=60, max_skew_s=5)


@pytest.mark.parametrize("now_offset, windows_offset, reason, age_s, skew_s", [
    (10, 0.3, None, 10, 0.3),                         # todo en orden
    (60, 0, None, 60, 0),                             # 60 s justos todavía sirven
    (61, 0, REASON_STALE_DATA, 61, 0),                # plan §3.3: 61 s
    (-5, 0, None, -5, 0),
    (-6, 0, REASON_STALE_DATA, -6, 0),                # plan §3.3: −6 s, estado del futuro
    (10, 6, REASON_STALE_DATA, 10, 6),                # plan §3.3: desfase de 6 s
    (10, -6, REASON_STALE_DATA, 10, -6),
    (10, 5, None, 10, 5),
])
def test_data_age_and_clock_skew(now_offset, windows_offset, reason, age_s, skew_s):
    result = age(now_offset, windows_offset)
    assert (result.reason, result.age_s, result.skew_s) == (reason, age_s, skew_s)


def test_missing_times_are_stale():
    now = WRITTEN + timedelta(seconds=10)
    assert data_age_check(None, now, now, max_age_s=60, max_skew_s=5).reason == REASON_STALE_DATA
    assert data_age_check(WRITTEN, now, None, max_age_s=60, max_skew_s=5).reason == REASON_STALE_DATA


def test_limits_come_from_the_config():
    now = WRITTEN + timedelta(seconds=30)
    assert data_age_check(WRITTEN, now, now, max_age_s=20, max_skew_s=5).reason == REASON_STALE_DATA


# --- T22: horario de mercado ------------------------------------------------------------------------------------------

# Sesiones de US500 en hora del servidor (plan.md §2.4); el servidor está en UTC+2 desde el 1 de noviembre
US500_SESSIONS = "MON 01:05-23:15;TUE 01:05-23:15;WED 01:05-23:15;THU 01:05-23:15;FRI 01:05-22:00"
WINTER = 7200
SUMMER = 10800


def closed(now, status_sessions=US500_SESSIONS, configured=None, offset=WINTER, trade_open=True):
    return market_closed_reason(at(now), status_sessions=status_sessions, configured_sessions=configured,
                                server_utc_offset_s=offset, trade_open=trade_open)


@pytest.mark.parametrize("now, expected", [
    ("2026-11-02 12:45:00", None),                    # lunes 14:45 del servidor
    ("2026-11-07 15:00:00", REASON_MARKET_CLOSED),    # sábado
    ("2026-11-08 21:00:00", REASON_MARKET_CLOSED),    # domingo 23:00 del servidor: todavía no abre
    ("2026-11-08 23:10:00", None),                    # lunes 01:10 del servidor: ya abrió
    ("2026-11-03 21:14:00", None),                    # martes 23:14 del servidor
    ("2026-11-03 21:15:00", REASON_MARKET_CLOSED),    # pausa diaria: 23:15 del servidor
    ("2026-11-03 23:00:00", REASON_MARKET_CLOSED),    # miércoles 01:00 del servidor: sigue la pausa
    ("2026-11-03 23:05:00", None),                    # 01:05: abre
    ("2026-11-06 20:00:00", REASON_MARKET_CLOSED),    # viernes 22:00 del servidor: cierre de la semana
])
def test_us500_market_hours(now, expected):
    assert closed(now) == expected


def test_summer_offset_moves_the_utc_hours():
    """Con el servidor en UTC+3, las 20:30 UTC de un martes son las 23:30 del servidor: pausa diaria. En invierno
    (UTC+2) son las 22:30: abierto."""
    assert closed("2026-10-27 20:30:00", offset=SUMMER) == REASON_MARKET_CLOSED
    assert closed("2026-11-03 20:30:00", offset=WINTER) is None


def test_program_says_trading_is_off():
    assert closed("2026-11-02 12:45:00", trade_open=False) == REASON_MARKET_CLOSED


def test_configured_hours_are_the_fallback():
    assert closed("2026-11-02 12:45:00", status_sessions=None, configured=US500_SESSIONS) is None
    assert closed("2026-11-07 15:00:00", status_sessions=None, configured=US500_SESSIONS) == REASON_MARKET_CLOSED


def test_status_sessions_win_over_the_configured_ones():
    assert closed("2026-11-07 15:00:00", configured="SAT 00:00-24:00") == REASON_MARKET_CLOSED


@pytest.mark.parametrize("change", [dict(status_sessions=None), dict(offset=None)])
def test_unknown_hours_or_offset_count_as_closed(change):
    assert closed("2026-11-02 12:45:00", **change) == REASON_MARKET_CLOSED


# T69 (RF-57): los horarios de los cuatro activos como los informó el programa en la demo el 2026-11-04 (hora del
# servidor, UTC+2), la línea de `MARKET_HOURS` del `.env` (`python -m tools.execution_channel market-hours`).
MARKET_HOURS_2026_11_04 = (
    "BTCUSD=MON 00:05-23:59,TUE 00:05-23:59,WED 00:05-23:59,THU 00:05-23:59,FRI 00:05-23:55,SAT 00:45-23:59,"
    "SUN 00:05-23:59;"
    "US500=MON 01:00-23:59,TUE 01:00-23:59,WED 01:00-23:59,THU 01:00-23:59,FRI 01:00-23:55;"
    "USTEC=MON 01:00-23:59,TUE 01:00-23:59,WED 01:00-23:59,THU 01:00-23:59,FRI 01:00-23:59;"
    "XAUUSD=MON 01:02-23:59,TUE 01:02-23:59,WED 01:02-23:59,THU 01:02-23:59,FRI 01:02-23:57")


@pytest.mark.parametrize("symbol, now, expected", [
    ("XAUUSD", "2026-11-04 15:00:00", None),                   # miércoles 17:00 del servidor
    ("XAUUSD", "2026-11-04 22:30:00", REASON_MARKET_CLOSED),   # 00:30 del jueves: pausa diaria hasta las 01:02
    ("XAUUSD", "2026-11-04 23:02:00", None),                   # 01:02: abre
    ("XAUUSD", "2026-11-06 21:57:00", REASON_MARKET_CLOSED),   # viernes 23:57: cierre de la semana
    ("BTCUSD", "2026-11-07 12:00:00", None),                   # sábado: abierto
    ("BTCUSD", "2026-11-06 22:20:00", REASON_MARKET_CLOSED),   # sábado 00:20 del servidor: abre a las 00:45
    ("BTCUSD", "2026-11-07 22:30:00", None),                   # domingo 00:30 del servidor
    ("US500", "2026-11-06 21:56:00", REASON_MARKET_CLOSED),    # viernes 23:56: cerró a las 23:55
    ("USTEC", "2026-11-06 21:56:00", None),                    # viernes 23:56: cierra a las 23:59
    ("US500", "2026-11-08 22:30:00", REASON_MARKET_CLOSED),    # lunes 00:30 del servidor: todavía no abre
    ("USTEC", "2026-11-08 23:01:00", None),                    # lunes 01:01
])
def test_the_configured_market_hours_of_the_four_symbols(symbol, now, expected):
    """T69: el test de T22 con los horarios guardados en la configuración (sin sesiones en el estado)."""
    hours = load_execution_config({"MARKET_HOURS": MARKET_HOURS_2026_11_04}).market_hours
    assert sorted(hours) == ["BTCUSD", "US500", "USTEC", "XAUUSD"]
    assert closed(now, status_sessions=None, configured=hours[symbol]) == expected


def test_several_sessions_a_day_comma_separator_and_midnight():
    is_open = session_clock("MON 00:00-02:00,MON 03:00-24:00", 0)
    assert is_open(at("2026-11-02 01:59:00")) and not is_open(at("2026-11-02 02:30:00"))
    assert is_open(at("2026-11-02 23:59:00")) and not is_open(at("2026-11-03 00:00:00"))


@pytest.mark.parametrize("text", ["", "MON", "MON 01:05", "XYZ 01:05-02:00", "MON 02:00-01:00", "MON 1:5-2:00",
                                  "MON 01:60-02:00", "MON 00:00-24:01"])
def test_bad_sessions(text):
    with pytest.raises(ValueError):
        parse_sessions(text)


def test_session_clock_feeds_the_touch_rule():
    """Las velas faltan en la pausa diaria de US500 (21:15 a 23:05 UTC del martes en invierno): no es `touch_unknown`."""
    anchor, now = at("2026-11-03 21:00:20"), at("2026-11-03 23:10:20")
    candles = [b for b in bars(start="2026-11-03 21:00:00", end="2026-11-03 23:10:00")
               if not at("2026-11-03 21:15:00") <= b.time < at("2026-11-03 23:05:00")]
    is_open = session_clock(US500_SESSIONS, WINTER)
    assert level_touch_reason(SELL, Decimal("7640"), Decimal("7726"), anchor, now, candles, is_open=is_open) is None
    assert level_touch_reason(SELL, Decimal("7640"), Decimal("7726"), anchor, now, candles) == REASON_TOUCH_UNKNOWN


# --- T23: spread ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spread, unit, cap, reason, limit", [
    ("0.55", "3.00", "1.0", REASON_SPREAD_TOO_WIDE, "0.300"),   # revisión 1: stop a 3.00, el 10% es 0.30
    ("0.30", "3.00", "1.0", None, "0.300"),                     # justo en el límite
    ("0.5", "40", "1.0", None, "1.0"),                          # US500 normal: manda el tope fijo
    ("1.2", "40", "1.0", REASON_SPREAD_TOO_WIDE, "1.0"),        # spread de una noticia, por encima del tope fijo
])
def test_spread(spread, unit, cap, reason, limit):
    result = spread_check(Decimal(spread), Decimal(unit), max_pct_of_risk=Decimal("10"), max_price=Decimal(cap))
    assert (result.reason, result.limit) == (reason, Decimal(limit))


def test_spread_follows_the_configured_percentage():
    assert spread_check(Decimal("0.55"), Decimal("3.00"), max_pct_of_risk=Decimal("20"),
                        max_price=Decimal("1.0")).reason is None


def test_spread_without_a_fixed_cap_or_without_prices():
    result = spread_check(Decimal("0.1"), Decimal("40"), max_pct_of_risk=Decimal("10"), max_price=None)
    assert (result.reason, result.limit) == (REASON_SPREAD_TOO_WIDE, None)
    assert spread_check(None, Decimal("40"), max_pct_of_risk=Decimal("10"),
                        max_price=Decimal("1.0")).reason == REASON_SPREAD_TOO_WIDE


# --- T24: cuenta demo y contrato --------------------------------------------------------------------------------------

DEMO = dict(trade_mode="demo", login="1234544", server="ICMarketsSC-Demo", expected_login="1234544",
            expected_server="ICMarketsSC-Demo")


def test_the_configured_demo_account():
    assert demo_account_check(**DEMO).reason is None


@pytest.mark.parametrize("change, field", [
    (dict(trade_mode="real"), "account_trade_mode"),
    (dict(trade_mode="contest"), "account_trade_mode"),
    (dict(login="7654321"), "account_login"),
    (dict(server="ICMarketsSC-Live07"), "account_server"),
    (dict(trade_mode=None), "account_trade_mode"),          # dato faltante
    (dict(login=None), "account_login"),
    (dict(expected_login=None), "account_login"),            # DEMO_ACCOUNT_LOGIN sin configurar
])
def test_not_the_demo_account(change, field):
    result = demo_account_check(**dict(DEMO, **change))
    assert result.reason == REASON_NOT_DEMO_ACCOUNT
    assert [d.split(":")[0] for d in result.differences] == [field]


US500_SPEC = {"contract_size": Decimal("1"), "min_volume": Decimal("0.1"), "volume_step": Decimal("0.1"),
              "confidence": "VERIFICADO"}
XAU_SPEC = {"contract_size": Decimal("100"), "min_volume": Decimal("0.01"), "volume_step": Decimal("0.01"),
            "confidence": "VERIFICADO"}
US500_REPORTED = {"contract_size": Decimal("1"), "tick_size": Decimal("0.01"), "tick_value": Decimal("0.01"),
                  "volume_min": Decimal("0.1"), "volume_step": Decimal("0.1")}


def test_contract_matches():
    assert contract_check(reported=US500_REPORTED, spec=US500_SPEC, account_currency="USD").reason is None
    gold = {"contract_size": Decimal("100"), "tick_size": Decimal("0.01"), "tick_value": Decimal("1.00"),
            "volume_min": Decimal("0.01"), "volume_step": Decimal("0.01")}
    assert contract_check(reported=gold, spec=XAU_SPEC, account_currency="USD").reason is None


@pytest.mark.parametrize("change, field", [
    (dict(contract_size=Decimal("10")), "contract_size"),
    (dict(volume_min=Decimal("1")), "volume_min"),
    (dict(volume_step=Decimal("0.01")), "volume_step"),
    (dict(tick_value=Decimal("0.0085")), "tick_value"),      # un activo que no cotiza en USD
    (dict(tick_size=None), "tick_value"),                    # dato faltante
    (dict(contract_size=None), "contract_size"),
])
def test_contract_mismatch(change, field):
    result = contract_check(reported=dict(US500_REPORTED, **change), spec=US500_SPEC, account_currency="USD")
    assert result.reason == REASON_CONTRACT_MISMATCH
    assert [d.split(":")[0] for d in result.differences] == [field]


@pytest.mark.parametrize("currency", ["EUR", None])
def test_account_currency_must_be_usd(currency):
    result = contract_check(reported=US500_REPORTED, spec=US500_SPEC, account_currency=currency)
    assert result.reason == REASON_CONTRACT_MISMATCH and result.differences[0].startswith("currency")


def test_unverified_symbol_spec_is_a_mismatch():
    spec = {"contract_size": None, "confidence": "NO VERIFICADO"}
    assert contract_check(reported=US500_REPORTED, spec=spec, account_currency="USD").reason == REASON_CONTRACT_MISMATCH


# --- T26: exposición --------------------------------------------------------------------------------------------------

XAU_A = ("001", "4998a838-0d6a-4f7e-9b0e-6c1e2a7f3b11")
XAU_B = ("001", "70ea32f5-1111-2222-3333-444444444444")
US500_A = ("000", "c01c9e93-1111-2222-3333-444444444444")


def test_two_exposed_analyses_from_two_accounts_still_send():
    check = exposure_check([XAU_A, US500_A], max_exposed=3)
    assert check.reason is None and check.differences == ("000:c01c9e93", "001:4998a838")


def test_three_exposed_analyses_block():
    assert exposure_check([XAU_A, XAU_B, US500_A], max_exposed=3).reason == REASON_MAX_EXPOSURE


def test_several_plans_of_one_analysis_count_once():
    """Un reintento después del rechazo, o las dos mitades, no son dos análisis."""
    assert exposure_check([XAU_A, XAU_A, US500_A, US500_A], max_exposed=3).reason is None


def test_nothing_exposed():
    check = exposure_check([], max_exposed=3)
    assert (check.reason, check.differences) == (None, ())


def test_stricter_configured_limit():
    assert exposure_check([XAU_A], max_exposed=1).reason == REASON_MAX_EXPOSURE


# --- T27: topes diario y semanal --------------------------------------------------------------------------------------

class D(NamedTuple):
    """Una transacción de la cuenta, solo lo que mueve el balance."""
    time: datetime
    profit: Decimal = Decimal("0")
    commission: Decimal = None
    swap: Decimal = None
    fee: Decimal = None


def gt(text):
    """Hora de Guatemala → UTC (2026-11-02 es lunes)."""
    return at(text) + timedelta(hours=6)


def caps(now, balance, deals, trades, lift=None, daily="3", weekly="6"):
    return loss_caps_check(now, balance=Decimal(balance), deals=deals, closed_trades=trades,
                           daily_cap_pct=Decimal(daily), weekly_cap_pct=Decimal(weekly), weekly_lift_until_utc=lift)


def test_periods_in_guatemala_time():
    assert day_start_utc(gt("2026-11-03 10:00:00")) == at("2026-11-03 06:00:00")
    assert week_start_utc(gt("2026-11-03 10:00:00")) == at("2026-11-02 06:00:00")
    assert day_start_utc(at("2026-11-02 03:00:00")) == at("2026-11-01 06:00:00")   # domingo 21:00 en Guatemala
    assert week_start_utc(at("2026-11-02 03:00:00")) == at("2026-10-26 06:00:00")


def test_lift_lasts_until_next_monday():
    assert next_monday_gt(datetime(2026, 11, 5, 9, 12)) == datetime(2026, 11, 9)       # plan.md §2.3
    assert next_monday_gt(datetime(2026, 11, 9, 8, 0)) == datetime(2026, 11, 16)       # un lunes: el siguiente


def test_reference_balance_is_rebuilt_from_the_deals():
    """Balance actual 10 200. Desde las 00:00 del martes: depósito de 500 y una operación de −300 (−293 y −7 de
    comisión); el lunes, una manual de +50. El martes a las 00:00 había 10 000; el lunes, 9 950."""
    deals = [D(gt("2026-11-02 14:00:00"), Decimal("50")),
             D(gt("2026-11-03 01:00:00"), Decimal("500")),
             D(gt("2026-11-03 02:00:00"), Decimal("-293"), commission=Decimal("-7"))]
    assert reference_balance(Decimal("10200"), deals, gt("2026-11-03 00:00:00")) == Decimal("10000")
    assert reference_balance(Decimal("10200"), deals, gt("2026-11-02 00:00:00")) == Decimal("9950")


@pytest.mark.parametrize("loss, reason", [("-300", REASON_DAILY_LOSS_CAP), ("-299", None)])
def test_daily_cap_at_minus_3_percent(loss, reason):
    close = gt("2026-11-03 02:00:00")
    balance = 10000 + int(loss)
    result = caps(gt("2026-11-03 10:00:00"), balance, [D(close, Decimal(loss))],
                  [ClosedTrade(1000042, (close, close), Decimal(loss))])
    assert result.reason == reason
    assert result.day_balance == Decimal("10000") and result.day_pct == Decimal(loss) / 100


def test_trade_counts_on_the_day_its_last_half_closes():
    """La mitad A cierra el lunes a las 23:00 (−150) y la B el martes a la 01:00 (−200): los −350 cuentan el martes."""
    a, b = gt("2026-11-02 23:00:00"), gt("2026-11-03 01:00:00")
    deals = [D(a, Decimal("-150")), D(b, Decimal("-200"))]
    trade = ClosedTrade(1000042, (a, b), Decimal("-350"))
    tuesday = caps(gt("2026-11-03 10:00:00"), "9650", deals, [trade])
    assert tuesday.reason == REASON_DAILY_LOSS_CAP
    assert tuesday.day_balance == Decimal("9850") and tuesday.day_pct < Decimal("-3.5")
    monday_night = caps(gt("2026-11-02 23:30:00"), "9850", deals[:1], [])     # la B sigue abierta: no cuenta
    assert monday_night.reason is None and monday_night.day_pct == 0
    wednesday = caps(gt("2026-11-04 10:00:00"), "9650", deals, [trade])
    assert wednesday.reason is None and wednesday.day_pct == 0 and wednesday.week_pct < Decimal("-3.4")


WEEK_TRADES = [ClosedTrade(1, (gt("2026-11-02 09:00:00"),), Decimal("-200")),
               ClosedTrade(2, (gt("2026-11-04 09:00:00"),), Decimal("-250")),
               ClosedTrade(3, (gt("2026-11-05 09:00:00"),), Decimal("-160"))]
WEEK_DEALS = [D(t.close_times_utc[0], t.net) for t in WEEK_TRADES]


def test_weekly_cap_at_minus_6_percent():
    result = caps(gt("2026-11-06 09:00:00"), "9390", WEEK_DEALS, WEEK_TRADES)
    assert result.reason == REASON_WEEKLY_LOSS_CAP
    assert (result.week_balance, result.week_pct, result.day_pct) == (Decimal("10000"), Decimal("-6.1"), 0)


def test_a_valid_lift_lets_orders_through_until_monday():
    lift = gt("2026-11-09 00:00:00")                         # levantado el jueves, vale hasta el lunes
    result = caps(gt("2026-11-06 09:00:00"), "9390", WEEK_DEALS, WEEK_TRADES, lift=lift)
    assert result.reason is None and result.weekly_lifted


def test_an_expired_lift_does_not():
    lift = gt("2026-11-02 00:00:00")                         # el de la semana anterior
    result = caps(gt("2026-11-06 09:00:00"), "9390", WEEK_DEALS, WEEK_TRADES, lift=lift)
    assert result.reason == REASON_WEEKLY_LOSS_CAP and not result.weekly_lifted


def test_the_lift_never_lifts_the_daily_cap():
    close = gt("2026-11-06 08:00:00")
    trades = WEEK_TRADES + [ClosedTrade(4, (close,), Decimal("-300"))]
    deals = WEEK_DEALS + [D(close, Decimal("-300"))]
    result = caps(gt("2026-11-06 09:00:00"), "9090", deals, trades, lift=gt("2026-11-09 00:00:00"))
    assert result.reason == REASON_DAILY_LOSS_CAP


def test_stricter_configured_caps():
    close = gt("2026-11-03 02:00:00")
    result = caps(gt("2026-11-03 10:00:00"), "9800", [D(close, Decimal("-200"))],
                  [ClosedTrade(1, (close,), Decimal("-200"))], daily="2")
    assert result.reason == REASON_DAILY_LOSS_CAP


def test_no_positive_reference_balance_blocks():
    assert caps(gt("2026-11-03 10:00:00"), "0", [], []).reason == REASON_DAILY_LOSS_CAP


# --- T28: duplicados --------------------------------------------------------------------------------------------------

class E(NamedTuple):
    plan_number: int
    kind: str
    half: str = None


class Deal(NamedTuple):
    ticket: int
    time: datetime
    magic: int


PLAN, RETRY = 1000042, 1000043            # el primer plan del análisis y su reintento


def dup(events=(), deals=(), positions=(), plans=(PLAN, RETRY)):
    return duplicate_check(plans, anchor_utc=ANCHOR, events=events, deals=deals, position_magics=positions)


def test_first_send_of_an_analysis():
    assert dup().reason is None


@pytest.mark.parametrize("events", [
    [E(PLAN, "sent")],                                                    # enviado, todavía sin respuesta
    [E(PLAN, "sent"), E(PLAN, "placed")],
    [E(PLAN, "sent"), E(PLAN, "filled", "A"), E(PLAN, "filled", "B")],
    [E(PLAN, "sent"), E(PLAN, "rejected", "A")],                          # rechazo de una sola mitad
    [E(PLAN, "sent"), E(PLAN, "rejected", "A"), E(PLAN, "filled", "B")],
])
def test_events_that_block(events):
    assert dup(events).reason == REASON_ALREADY_PROCESSED


def test_broker_rejected_both_halves_allows_the_retry():
    events = [E(PLAN, "sent"), E(PLAN, "rejected", "A"), E(PLAN, "rejected", "B")]
    assert dup(events).reason is None


def test_but_only_once():
    """El reintento ya se envió: un tercer plan queda bloqueado por el `sent` del reintento."""
    events = [E(PLAN, "sent"), E(PLAN, "rejected", "A"), E(PLAN, "rejected", "B"), E(RETRY, "sent")]
    assert dup(events).reason == REASON_ALREADY_PROCESSED


def test_review_2_a_filled_half_without_its_event():
    """Revisión 2: el broker llenó la mitad A pero el programa cayó antes de anotar el evento, y la B se rechazó. Los
    eventos parecen un rechazo, pero la transacción de la A está en el historial: no se reintenta."""
    events = [E(PLAN, "sent"), E(PLAN, "rejected", "B")]
    deals = [Deal(9876544, at("2026-11-02 12:46:01"), magic_for(PLAN, "A"))]
    check = dup(events, deals)
    assert check.reason == REASON_ALREADY_PROCESSED and "deal 9876544 of plan 1000042 half A" in check.differences


def test_review_2_even_when_both_rejections_were_logged():
    events = [E(PLAN, "sent"), E(PLAN, "rejected", "A"), E(PLAN, "rejected", "B")]
    deals = [Deal(9876544, at("2026-11-02 12:46:01"), magic_for(PLAN, "A"))]
    assert dup(events, deals).reason == REASON_ALREADY_PROCESSED


def test_open_position_blocks():
    assert dup(positions=[magic_for(PLAN, "B")]).reason == REASON_ALREADY_PROCESSED


def test_deals_and_positions_of_other_analyses_or_foreign_do_not_block():
    other = magic_for(1000099, "A")
    deals = [Deal(1, at("2026-11-02 12:40:00"), other), Deal(2, at("2026-11-02 12:40:00"), 12345),
             Deal(3, at("2026-11-02 12:40:00"), None)]
    assert dup(deals=deals, positions=[other, 777]).reason is None


def test_deals_before_the_anchor_do_not_count():
    deals = [Deal(1, at("2026-11-02 12:00:00"), magic_for(PLAN, "A"))]
    assert dup(deals=deals).reason is None


def test_events_of_other_plans_do_not_block():
    assert dup([E(1000099, "filled", "A")]).reason is None


# --- T29: elegibilidad ------------------------------------------------------------------------------------------------

REAL = {"000": "flight_account_001_xauusd.db", "001": "flight_account_000_us500.db",
        "002": "flight_account_002_btcusdtp.db", "003": "flight_account_003_us100.db"}


def eligible(account_key="001", db_filename="flight_account_000_us500.db", is_backdated=False):
    return eligibility_reason(account_key=account_key, db_filename=db_filename, is_backdated=is_backdated,
                              real_accounts=REAL)


def test_normal_analysis_of_a_real_account():
    assert eligible() is None


@pytest.mark.parametrize("account_key, db_filename", [
    ("004", "flight_account_004_prueba.db"),       # sesión de prueba con una clave libre
    ("001", "flight_account_001_prueba.db"),       # una sesión que reusa una clave real con otro archivo
    (None, "flight_account_000_us500.db"),
    ("001", None),
])
def test_test_session_never_sends(account_key, db_filename):
    assert eligible(account_key, db_filename) == REASON_TEST_SESSION


@pytest.mark.parametrize("is_backdated", [True, None])
def test_backdated_or_clone_with_typed_time(is_backdated):
    assert eligible(is_backdated=is_backdated) == REASON_BACKDATED


def test_test_session_wins_over_backdated():
    assert eligible("004", "flight_account_004_prueba.db", True) == REASON_TEST_SESSION


def test_with_the_configured_real_accounts():
    from config.auto_resolution import REAL_ACCOUNTS
    key, filename = next(iter(REAL_ACCOUNTS.items()))
    assert eligibility_reason(account_key=key, db_filename=filename, is_backdated=False,
                              real_accounts=REAL_ACCOUNTS) is None
