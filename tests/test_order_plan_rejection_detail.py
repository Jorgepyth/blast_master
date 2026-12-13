"""
tests/test_order_plan_rejection_detail.py — `order_plan` guarda el detalle del rechazo y los niveles que el plan vio
(spec 003, T76e: ver después por qué un plan no salió; antes solo quedaba el código del motivo).

Usa el mundo de prueba de `tests/test_execution_engine_plan.py` (US500, venta, validación 7640, invalidación 7726,
precio de venta 7686.00, de compra 7686.50).
"""
import sqlite3
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from tests.fakes.fake_ea import candles_from
from tests.test_execution_engine_plan import ANALYSIS, minute_rows, world  # noqa: F401 (fixture)
from tools.database import init_db
from tools.execution_engine import plan_on_save


def only_plan(world):  # noqa: F811
    (row,) = world.plans()
    return row


def test_spread_too_wide_keeps_its_detail_and_the_levels(world):  # noqa: F811
    ctx, ea = world(mode="auto")
    ea.write_status(US500__ask="7688.00")                                  # spread 2.00, tope 1.0
    assert plan_on_save(ANALYSIS, ctx).reason == "spread_too_wide"
    row = only_plan(world)
    assert row["reason"] == "spread_too_wide"
    assert "spread 2" in row["detail"] and "limit 1" in row["detail"]
    assert (Decimal(str(row["validation_price"])), Decimal(str(row["invalidation_price"]))) == (
        Decimal("7640"), Decimal("7726"))


def test_levels_contradiction_says_which_prices_it_judged(world):  # noqa: F811
    ctx, _ = world()
    bad = replace(ANALYSIS, invalidation_price=Decimal("7680"))           # en una venta, el stop quedó debajo del precio
    assert plan_on_save(bad, ctx).reason == "levels_contradict_direction"
    row = only_plan(world)
    assert row["detail"] == "entry 7686.00, validation 7640, invalidation 7680"
    assert Decimal(str(row["invalidation_price"])) == Decimal("7680")


def test_a_touched_level_names_the_window_and_the_levels(world):  # noqa: F811
    ctx, ea = world()
    ea.candles["US500"] = candles_from(minute_rows(special={"12:40": ("7700", "7639")}))
    assert plan_on_save(ANALYSIS, ctx).reason == "level_already_touched"
    detail = only_plan(world)["detail"]
    assert "from anchor 2026-11-02 12:34Z" in detail and "validation 7640" in detail and "invalidation 7726" in detail


def test_stale_data_keeps_the_status_age(world):  # noqa: F811
    ctx, _ = world()
    world.clock.now = datetime(2026, 11, 2, 12, 47, 0, tzinfo=timezone.utc)
    assert plan_on_save(ANALYSIS, ctx).reason == "stale_data"
    assert "status age" in only_plan(world)["detail"]


def test_choppy_still_stores_the_levels_it_had(world):  # noqa: F811
    ctx, _ = world()
    out = plan_on_save(replace(ANALYSIS, market_bias="Choppy / Neutral"), ctx)
    assert out.reason == "choppy"
    row = only_plan(world)
    assert row["detail"] is None and Decimal(str(row["validation_price"])) == Decimal("7640")


def test_a_plan_that_goes_out_has_levels_and_no_detail(world):  # noqa: F811
    ctx, _ = world()
    assert plan_on_save(ANALYSIS, ctx).reason == "suggest_mode"
    row = only_plan(world)
    assert row["detail"] is None and Decimal(str(row["invalidation_price"])) == Decimal("7726")


def test_an_older_journal_gets_the_columns_and_stays_append_only(tmp_path):
    """El `ALTER TABLE` real que `create_all` no ejercita: una DB con `order_plan` sin las tres columnas nuevas."""
    path = tmp_path / "flight_account_000_us500.db"
    url = f"sqlite:///{path}"
    init_db(url).dispose()
    con = sqlite3.connect(path)
    for column in ("detail", "validation_price", "invalidation_price"):
        con.execute(f"ALTER TABLE order_plan DROP COLUMN {column}")
    con.execute("INSERT INTO order_plan (plan_number, trade_id, account_key, kind, mode, created_at, anchor_at, saved_at,"
                " reason) VALUES (1000001, 'old', '001', 'on_save', 'suggest', '2026-11-02 06:45:00', "
                "'2026-11-02 06:34:00', '2026-11-02 06:45:00', 'choppy')")
    con.commit()
    con.close()

    init_db(url).dispose()                                                # lo que hace el CLI al abrir la cuenta

    con = sqlite3.connect(path)
    columns = {row[1] for row in con.execute("PRAGMA table_info(order_plan)")}
    assert {"detail", "validation_price", "invalidation_price"} <= columns
    assert con.execute("SELECT reason, detail, validation_price FROM order_plan").fetchall() == [("choppy", None, None)]
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        con.execute("UPDATE order_plan SET detail = 'x'")
    con.close()
