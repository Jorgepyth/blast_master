"""
tests/test_notion_origin.py — el origen de la ejecución en la página táctica de Notion (spec 003, T52; RF-46, D37,
plan T17), con `requests_mock`: solo si `NOTION_ORIGIN_PROPERTY` está configurada.
"""
import datetime
from unittest.mock import patch

import pytest
import requests_mock
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import tools.database
from tools.database import Base, LifecycleState, TacticalAudit, UnifiedDepartment
from tools.notion_sync import map_tactical_payload, sync_records

NOTION_URL = "https://api.notion.com/v1/pages"


def _seed(origin):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    tools.database.engine_default = engine
    with Session(engine) as session:
        session.add(UnifiedDepartment(
            id="trade-1", state=LifecycleState.SYNCED.value, asset="US500", market_bias="Bearish", calc_edge=-0.3,
            edge_description="x", p4_hierarchy="x", p1_timeframe="15M", p1_type="x", nodes_l1=1, nodes_l2=1,
            tactical_classification="Continuation_Pressure", long_prob=0.2, short_prob=0.6, no_trade_prob=0.2,
            efficiency_page_id="eff-page", created_at=datetime.datetime(2026, 11, 2, 6, 45),
            updated_at=datetime.datetime(2026, 11, 2, 6, 45)))
        session.add(TacticalAudit(id="ta-1", trade_id="trade-1", origin=origin, order_filled=True,
                                  created_at=datetime.datetime(2026, 11, 2, 9, 0)))
        session.commit()
    return engine


@pytest.mark.parametrize("origin", ["demo_auto", "manual"])
@patch("tools.notion_sync._log_sync_error")
def test_with_the_property_configured_the_origin_is_sent(mock_log, monkeypatch, origin):
    monkeypatch.setenv("NOTION_ORIGIN_PROPERTY", "Origin")
    _seed(origin)
    with requests_mock.Mocker() as m:
        m.post(NOTION_URL, json={"id": "tac-page"}, status_code=200)
        sync_records()
        body = m.request_history[0].json()
    assert body["properties"]["Origin"] == {"select": {"name": origin}}


@pytest.mark.parametrize("value", [None, "", "   "])
@patch("tools.notion_sync._log_sync_error")
def test_without_the_property_nothing_is_sent(mock_log, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("NOTION_ORIGIN_PROPERTY", raising=False)
    else:
        monkeypatch.setenv("NOTION_ORIGIN_PROPERTY", value)
    _seed("manual")
    with requests_mock.Mocker() as m:
        m.post(NOTION_URL, json={"id": "tac-page"}, status_code=200)
        sync_records()
        body = m.request_history[0].json()
    assert "Origin" not in body["properties"] and set(body["properties"]) >= {"Trade ID", "Order Filled"}


def test_a_row_without_origin_reads_as_manual(monkeypatch):
    monkeypatch.setenv("NOTION_ORIGIN_PROPERTY", "Origin")
    payload = map_tactical_payload("trade-1", {"tactical_classification": "x", "calc_edge": 0.1},
                                   {"order_filled": True}, "eff-page", datetime.datetime(2026, 11, 2))
    assert payload["properties"]["Origin"] == {"select": {"name": "manual"}}


# --- R6 (revisión M3): una ejecución automática nunca sube sin su origen -----------------------------------------------

@pytest.mark.parametrize("state", [LifecycleState.SYNCED, LifecycleState.READY_FOR_NOTION])
@patch("tools.notion_sync._log_sync_error")
def test_without_the_property_an_automatic_execution_waits(mock_log, monkeypatch, state):
    """Sin `NOTION_ORIGIN_PROPERTY`, la fila `demo_auto` no sube (ni por la primera pasada ni por la segunda), sin
    error, y el análisis no pasa a FAILED. Con la propiedad configurada, sube con su origen."""
    monkeypatch.delenv("NOTION_ORIGIN_PROPERTY", raising=False)
    engine = _seed("demo_auto")
    with Session(engine) as session:
        session.get(UnifiedDepartment, "trade-1").state = state.value
        session.commit()
    with requests_mock.Mocker() as m:
        m.post(NOTION_URL, json={"id": "page"}, status_code=200)
        sync_records()
        assert [r.json()["properties"].get("Trade ID") for r in m.request_history
                if "Order Filled" in r.json()["properties"]] == []
    mock_log.assert_not_called()
    with Session(engine) as session:
        assert session.get(TacticalAudit, "ta-1").notion_page_id is None
        assert session.get(UnifiedDepartment, "trade-1").state == state.value
    monkeypatch.setenv("NOTION_ORIGIN_PROPERTY", "Origin")
    with requests_mock.Mocker() as m:
        m.post(NOTION_URL, json={"id": "tac-page"}, status_code=200)
        sync_records()
        tactical = [r.json() for r in m.request_history if "Order Filled" in r.json()["properties"]]
    assert [t["properties"]["Origin"] for t in tactical] == [{"select": {"name": "demo_auto"}}]
