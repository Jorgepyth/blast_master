import pytest
import datetime
import json
from unittest.mock import MagicMock, patch
from cli.main import flow_repair_analysis_audits, get_active_engine
import tools.database
from tools.database import Base, UnifiedDepartment, AnalysisLayer, EfficiencyAudit, TacticalAudit
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from tools.execution_store import insert_event, insert_plan

@pytest.fixture
def in_memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    # Set the global defaults as well
    tools.database.engine_default = engine
    return engine

@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_empty(mock_select, mock_engine_default, in_memory_db):
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db
    
    # When no records exist, it prints a message and returns
    with patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()
        
    mock_select.assert_not_called()

@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_on_the_fly_initialization_and_save(mock_select, mock_engine_default, in_memory_db):
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db
    
    # 1. Create a trade record that does NOT have efficiency or tactical audits (Incomplete)
    with Session(in_memory_db) as session:
        record = UnifiedDepartment(
            id="trade-1234",
            asset="ETH/USDT",
            market_bias="Bearish",
            calc_edge=0.25,
            edge_description="Original edge desc",
            p4_hierarchy="Psych Level",
            p1_timeframe="15M",
            p1_type="1st_iteration",
            nodes_l1=2,
            nodes_l2=4,
            tactical_classification="Continuation_Pressure",
            long_prob=0.25,
            short_prob=0.65,
            no_trade_prob=0.10,
            created_at=datetime.datetime.utcnow(),
            updated_at=datetime.datetime.utcnow()
        )
        session.add(record)
        
        # Add P0, P2, P3, P4, P1 layers
        for layer_name in ["P0", "P2", "P3", "P4", "P1"]:
            dept = "EFFICIENCY" if layer_name in ["P0", "P2", "P3"] else "TACTICAL"
            session.add(AnalysisLayer(
                trade_id="trade-1234",
                department=dept,
                layer_name=layer_name,
                direction="Short",
                strength="Mid",
                thesis="thesis text"
            ))
        session.commit()
        
    # Mock inquirer prompts to select the trade, edit Efficiency Audit, and then confirm & save
    # Let's mock a sequence of selections:
    # 1. Select record #: "1" (via get_mandatory_text, patched below)
    # 2. Select Component to Inspect/Repair: "efficiency"
    # 3. Action inside efficiency: "save" (confirm & save default initialized staging dict)
    # 4. Select Component to Inspect/Repair: "tactical"
    # 5. Action inside tactical: "save" (confirm & save default initialized staging dict)
    # 6. Select Component to Inspect/Repair: "back"
    # 7. Select Trade to Inspect and Repair: "back"

    mock_prompt = MagicMock()
    mock_select.return_value = mock_prompt

    mock_prompt.execute.side_effect = [
        "efficiency",  # Selected Efficiency Audit component
        "save",        # Saved Efficiency Audit (trigger on-the-fly SQL insert)
        "tactical",    # Selected Tactical Audit component
        "save",        # Saved Tactical Audit (trigger on-the-fly SQL insert)
        "back",        # Back to main selection (component menu)
    ]

    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()
        
    # Verify that the databases rows now exist!
    with Session(in_memory_db) as session:
        ea = session.get(EfficiencyAudit, "trade-1234")
        ta = session.execute(select(TacticalAudit).where(TacticalAudit.trade_id == "trade-1234")).scalar()

        assert ea is not None
        assert ea.bias_a == "Choppy / Neutral"
        assert ea.resolution_type == "Open"  # ORM default is 'Open' (not None)
        assert ea.real_bias_b is None or ea.real_bias_b == "Choppy / Neutral"  # Initialized from resolved bias

        assert ta is not None
        assert float(ta.entry_price) == 0.0  # Safe numerical 0.0 fallback (Amendment 1)
        assert float(ta.stop_loss) == 0.0     # Safe numerical 0.0 fallback (Amendment 1)
        assert ta.lesson_learned == ""    # Safe text empty string fallback (Amendment 1)
        assert ta.trade_decision == "Short" # Resolved from active structural direction Short

@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_tactical_math_and_parameterized_updates(mock_select, mock_engine_default, in_memory_db):
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db
    
    # 1. Create a trade record with existing audits
    with Session(in_memory_db) as session:
        record = UnifiedDepartment(
            id="trade-5678",
            asset="XAUUSDT.P",  # VERIFICADO -> contract_size=100 (Fase 2b/2c)
            market_bias="Bullish",
            calc_edge=0.45,
            edge_description="My long trade",
            p4_hierarchy="Psych Level",
            p1_timeframe="5M",
            p1_type="1st_iteration",
            nodes_l1=3,
            nodes_l2=5,
            tactical_classification="Continuation_Pressure",
            long_prob=0.80,
            short_prob=0.10,
            no_trade_prob=0.10,
            created_at=datetime.datetime.utcnow(),
            updated_at=datetime.datetime.utcnow()
        )
        session.add(record)
        
        session.add(EfficiencyAudit(
            id="trade-5678",
            bias_a="Bullish",
            resolution_type="Confirmed",
            real_bias_b="Bullish",
            structural_resolution="Confirmed pero minimal",
            failure_reason="N/A",
            specific_bias_compliance="Valid",
            false_regime_rate="True Positive",
            lesson_learned="no lesson"
        ))
        
        session.add(TacticalAudit(
            trade_id="trade-5678",
            order_filled=True,
            entry_price=100.0,
            closing_price=110.0,
            size=2.0,
            stop_loss=95.0,
            take_profit=120.0,
            mae_adverse=0.1,
            mfe_favorable=2.0,
            could_hit_tp="yes",
            risk_usd=10.0,
            r_r=4.0,
            pnl_and_cost=20.0,
            notional_size=200.0,
            capital_at_risk=10.0,
            trade_decision="Long",
            lesson_learned="nice win"
        ))
        session.commit()
        
    # We will simulate:
    # 1. Select trade: "trade-5678"
    # 2. Select Component: "tactical"
    # 3. Action inside tactical: "edit"
    # 4. Field to edit: "entry_price"
    # 5. Let's patch get_mandatory_float to return 105.0
    #    This should trigger recalculate_tactical_math:
    #    Pass 1: entry_price=105.0, stop_loss=95.0 -> Direction: Long
    #    Pass 2:
    #      notional_size = 105 * 2.0 = 210.0
    #      capital_at_risk = 2.0 * (105.0 - 95.0) = 20.0
    #      risk_usd = 20.0
    #      pnl = (110.0 - 105.0) * 2.0 = 10.0
    #      r_r = (120.0 - 105.0) / 10.0 = 1.5
    #      r_multiple = (110.0 - 105.0) / 10.0 = 0.5
    #      captured_mfe = 0.5 / 2.0 = 0.25
    # 6. Action inside tactical: "save"
    # 7. Component selection: "back"
    # 8. Trade selection: "back"
    
    mock_prompt = MagicMock()
    mock_select.return_value = mock_prompt

    mock_prompt.execute.side_effect = [
        "tactical",    # Selected Tactical Audit component
        "edit",        # Edit a field
        "entry_price", # Selected entry_price to edit
        "save",        # Confirm & Save Tactical Audit
        "back",        # Back to main selection (component menu)
    ]

    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("cli.main.get_mandatory_float", return_value=105.0), \
         patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()
        
    # Verify that the mathematical values were recalculated and persisted perfectly!
    with Session(in_memory_db) as session:
        ta = session.execute(select(TacticalAudit).where(TacticalAudit.trade_id == "trade-5678")).scalar()
        assert ta is not None
        assert ta.entry_price == 105.0
        # Fase 2b/2c/2e: notional_size / capital_at_risk / risk_usd / pnl_and_cost
        # escalan por contract_size=100 (XAUUSDT.P). r_r / r_multiple / captured_* son
        # ratios -> NO escalan.
        assert ta.notional_size == 21000.0   # 105.0 * 2.0 * 100
        assert ta.capital_at_risk == 2000.0  # 2.0 * (105.0 - 95.0) * 100
        assert ta.risk_usd == 2000.0         # 2.0 * |105.0 - 95.0| * 100
        assert ta.pnl_and_cost == 1000.0     # (110.0 - 105.0) * 2.0 * 100 - cost(0)  [Fase 2e: antes 10.0]
        assert ta.r_r == 1.5
        assert ta.r_multiple == 0.5
        assert ta.captured_mfe == 0.25


@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_unverified_symbol_persists_null_risk(mock_select, mock_engine_default, in_memory_db):
    """Fase 2c -- capa de PERSISTENCIA: correr el repair flow completo sobre una fila
    cuyo `asset` no resuelve a un símbolo VERIFICADO y confirmar, leyendo la fila real
    de la DB por SQL crudo, que risk_usd / capital_at_risk / notional_size llegan como
    NULL en la base (no el valor sin contract_size)."""
    from sqlalchemy import text
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db

    with Session(in_memory_db) as session:
        session.add(UnifiedDepartment(
            id="trade-nv", asset="BTC/USDT",  # ni alias ni clave en CONTRACT_SPECS -> UnknownSymbolError
            market_bias="Bullish", calc_edge=0.4, edge_description="x", p4_hierarchy="x",
            p1_timeframe="5M", p1_type="1st_iteration", nodes_l1=1, nodes_l2=1,
            tactical_classification="Continuation_Pressure",
            long_prob=0.7, short_prob=0.2, no_trade_prob=0.1,
            created_at=datetime.datetime.utcnow(), updated_at=datetime.datetime.utcnow(),
        ))
        session.add(EfficiencyAudit(
            id="trade-nv", bias_a="Bullish", resolution_type="Confirmed", real_bias_b="Bullish",
            structural_resolution="x", failure_reason="N/A", specific_bias_compliance="Valid",
            false_regime_rate="True Positive", lesson_learned="no lesson",
        ))
        session.add(TacticalAudit(
            trade_id="trade-nv", order_filled=True, entry_price=100.0, closing_price=110.0,
            size=2.0, stop_loss=95.0, take_profit=120.0, mae_adverse=0.1, mfe_favorable=2.0,
            could_hit_tp="yes", risk_usd=10.0, r_r=4.0, pnl_and_cost=20.0, notional_size=200.0,
            capital_at_risk=10.0, trade_decision="Long", lesson_learned="nice win",
        ))
        session.commit()

    mock_prompt = MagicMock()
    mock_select.return_value = mock_prompt
    mock_prompt.execute.side_effect = ["tactical", "edit", "entry_price", "save", "back"]

    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("cli.main.get_mandatory_float", return_value=105.0), \
         patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()

    with Session(in_memory_db) as session:
        row = session.execute(text(
            "SELECT risk_usd, capital_at_risk, notional_size, entry_price "
            "FROM tactical_audit WHERE trade_id = 'trade-nv'")).one()
    assert row.entry_price == 105.0            # el edit se persistió
    assert row.risk_usd is None               # NULL en la DB, no 2.0*10 = 20.0
    assert row.capital_at_risk is None        # NULL en la DB, no 20.0
    assert row.notional_size is None          # NULL en la DB, no 105.0*2.0 = 210.0
    # notional_size_usd también se anula en el workspace (MONEY_FIELDS_REQUIRING_CONTRACT_SIZE)
    # pero NO es columna de tactical_audit -> no hay fila SQL que verificar. Guardamos que
    # la constante lo cubra, para que un futuro que lo persista no lo deje desprotegido.
    from cli.main import MONEY_FIELDS_REQUIRING_CONTRACT_SIZE
    assert "notional_size_usd" in MONEY_FIELDS_REQUIRING_CONTRACT_SIZE


@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_unified_recalculation_and_singular_sql_save(mock_select, mock_engine_default, in_memory_db):
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db
    
    # 1. Create a trade record
    with Session(in_memory_db) as session:
        record = UnifiedDepartment(
            id="trade-999",
            asset="ETH/USDT",
            market_bias="Bearish",
            calc_edge=-0.35,
            edge_description="Original Desc",
            p4_hierarchy="Psych Level",
            p1_timeframe="15M",
            p1_type="1st_iteration",
            nodes_l1=2,
            nodes_l2=4,
            tactical_classification="Continuation_Pressure",
            long_prob=0.10,
            short_prob=0.80,
            no_trade_prob=0.10,
            created_at=datetime.datetime.utcnow(),
            updated_at=datetime.datetime.utcnow()
        )
        session.add(record)
        
        # Add Short/Strong P-layers
        for layer_name in ["P0", "P2", "P3", "P4", "P1"]:
            dept = "EFFICIENCY" if layer_name in ["P0", "P2", "P3"] else "TACTICAL"
            session.add(AnalysisLayer(
                trade_id="trade-999",
                department=dept,
                layer_name=layer_name,
                direction="Short",
                strength="Strong",
                thesis="Short strong thesis"
            ))
        session.commit()
        
    mock_prompt = MagicMock()
    mock_select.return_value = mock_prompt

    mock_prompt.execute.side_effect = [
        "unified",     # Select Unified Analysis component
        "edit",        # Edit a field
        "p0_dir",      # Select P0 Direction field to edit
        "save",        # Confirm & Save Repair
        "back",        # Back to main selection (component menu)
    ]

    from cli.schemas.efficiency import Direction

    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("cli.main.get_enum_choice") as mock_enum, \
         patch("builtins.input", return_value=""):
        
        # Mock P0 direction input to change to Long
        mock_enum_val = MagicMock()
        mock_enum_val.value = "Long"
        mock_enum.return_value = mock_enum_val
        
        flow_repair_analysis_audits()
        
    # Verify that the database updated singular analysis_layer successfully and recalculations persisted!
    with Session(in_memory_db) as session:
        ud = session.get(UnifiedDepartment, "trade-999")
        assert ud is not None
        assert float(ud.calc_edge) == pytest.approx(-0.4)
        assert float(ud.long_prob) == pytest.approx(0.096, 0.001)
        
        p0_layer = session.execute(
            select(AnalysisLayer).where(AnalysisLayer.trade_id == "trade-999", AnalysisLayer.layer_name == "P0")
        ).scalar()
        assert p0_layer is not None
        assert p0_layer.direction == "Long"
        assert p0_layer.score == 2 # Long Strong = 1 * 2 = 2

@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_flow_repair_analysis_audits_prompts_for_which_tactical_row(mock_select, mock_engine_default, in_memory_db):
    # An analysis with 2+ tactical_audit rows (1:many) must ask which execution to repair,
    # and repairing one must never touch the other.
    mock_engine_default.return_value = in_memory_db
    tools.database.engine_default = in_memory_db

    with Session(in_memory_db) as session:
        record = UnifiedDepartment(
            id="trade-multi",
            asset="XAU/USD",
            market_bias="Bullish",
            calc_edge=0.30,
            edge_description="Scaled into the same edge twice",
            p4_hierarchy="Psych Level",
            p1_timeframe="15M",
            p1_type="1st_iteration",
            nodes_l1=2,
            nodes_l2=4,
            tactical_classification="Continuation_Pressure",
            long_prob=0.70,
            short_prob=0.20,
            no_trade_prob=0.10,
            created_at=datetime.datetime.utcnow(),
            updated_at=datetime.datetime.utcnow()
        )
        session.add(record)

        for layer_name in ["P0", "P2", "P3", "P4", "P1"]:
            dept = "EFFICIENCY" if layer_name in ["P0", "P2", "P3"] else "TACTICAL"
            session.add(AnalysisLayer(
                trade_id="trade-multi",
                department=dept,
                layer_name=layer_name,
                direction="Long",
                strength="Strong",
                thesis="thesis"
            ))

        session.add(TacticalAudit(
            id="ta-first",
            trade_id="trade-multi",
            order_filled=True,
            entry_price=100.0,
            closing_price=110.0,
            size=1.0,
            stop_loss=95.0,
            take_profit=120.0,
            trade_decision="Long",
            lesson_learned="first execution",
            created_at=datetime.datetime(2026, 8, 1, 12, 0, 0),
        ))
        session.add(TacticalAudit(
            id="ta-second",
            trade_id="trade-multi",
            order_filled=True,
            entry_price=200.0,
            closing_price=210.0,
            size=1.0,
            stop_loss=195.0,
            take_profit=220.0,
            trade_decision="Long",
            lesson_learned="second execution",
            created_at=datetime.datetime(2026, 8, 10, 12, 0, 0),
        ))
        session.commit()

    mock_prompt = MagicMock()
    mock_select.return_value = mock_prompt

    mock_prompt.execute.side_effect = [
        "ta-second",   # Which tactical execution to repair
        "tactical",    # Select Component: Tactical Audit
        "edit",        # Edit a field
        "entry_price", # Selected entry_price to edit
        "save",        # Confirm & Save Tactical Audit
        "back",        # Back to main selection (component menu)
    ]

    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("cli.main.get_mandatory_float", return_value=205.0), \
         patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()

    with Session(in_memory_db) as session:
        ta1 = session.get(TacticalAudit, "ta-first")
        ta2 = session.get(TacticalAudit, "ta-second")
        assert ta1.entry_price == 100.0  # untouched
        assert ta2.entry_price == 205.0  # the one that was actually selected and edited



# --- spec 003, T47: purga bloqueada con una orden enviada (RF-49) -----------------------------------------------------


def _analysis_with_plan(engine, sent):
    with Session(engine) as session:
        session.add(UnifiedDepartment(
            id="trade-purge", asset="US500", market_bias="Bearish", calc_edge=-0.3, p4_hierarchy="Psych Level",
            p1_timeframe="15M", p1_type="1st_iteration", nodes_l1=1, nodes_l2=1,
            tactical_classification="Continuation_Pressure", long_prob=0.2, short_prob=0.6, no_trade_prob=0.2,
            created_at=datetime.datetime(2026, 11, 2, 6, 45), updated_at=datetime.datetime(2026, 11, 2, 6, 45)))
        session.commit()
        saved = datetime.datetime(2026, 11, 2, 6, 45, 21)
        plan = insert_plan(session, account_key="001", trade_id="trade-purge", kind="on_save",
                           mode="auto" if sent else "suggest", created_at=saved, anchor_at=saved, saved_at=saved,
                           reason=None if sent else "suggest_mode")
        if sent:
            insert_event(session, event_uid="bm-1", plan_number=plan.plan_number, trade_id="trade-purge",
                         source="blast_master", kind="sent",
                         at_utc=datetime.datetime(2026, 11, 2, 12, 45, 24, tzinfo=datetime.timezone.utc))


@pytest.mark.parametrize("sent", [True, False])
@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_purge_is_blocked_only_with_a_sent_order(mock_select, mock_engine_default, in_memory_db, sent, capsys):
    tools.database.engine_default = in_memory_db
    _analysis_with_plan(in_memory_db, sent)
    mock_select.return_value.execute.side_effect = ["delete_record", "back"] if sent else ["delete_record"]
    mock_text = MagicMock()
    mock_text.return_value.execute.return_value = "yes"
    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), patch("builtins.input", return_value=""), \
            patch("InquirerPy.inquirer.text", mock_text):
        flow_repair_analysis_audits()
    with Session(in_memory_db) as session:
        assert (session.get(UnifiedDepartment, "trade-purge") is not None) == sent
        plans = session.execute(select(tools.database.OrderPlan)).scalars().all()
        assert [p.trade_id for p in plans] == ["trade-purge"]          # el plan queda como historial
    out = " ".join(capsys.readouterr().out.split())
    assert ("cannot be purged" in out) == sent


# --- spec 003, T48: la reparación no ofrece filas demo_auto (RF-47) ---------------------------------------------------

@patch("tools.database.engine_default")
@patch("InquirerPy.inquirer.select")
def test_repair_never_offers_demo_auto_rows(mock_select, mock_engine_default, in_memory_db, capsys):
    """Una fila manual y una `demo_auto`: la reparación no pregunta cuál (solo hay una reparable), edita la manual y
    deja la automática igual."""
    tools.database.engine_default = in_memory_db
    with Session(in_memory_db) as session:
        session.add(UnifiedDepartment(
            id="trade-auto", asset="XAU/USD", market_bias="Bullish", calc_edge=0.30, edge_description="x",
            p4_hierarchy="Psych Level", p1_timeframe="15M", p1_type="1st_iteration", nodes_l1=2, nodes_l2=4,
            tactical_classification="Continuation_Pressure", long_prob=0.70, short_prob=0.20, no_trade_prob=0.10,
            created_at=datetime.datetime(2026, 11, 2, 6, 45), updated_at=datetime.datetime(2026, 11, 2, 6, 45)))
        for layer_name in ["P0", "P2", "P3", "P4", "P1"]:
            session.add(AnalysisLayer(trade_id="trade-auto",
                                      department="EFFICIENCY" if layer_name in ["P0", "P2", "P3"] else "TACTICAL",
                                      layer_name=layer_name, direction="Long", strength="Strong", thesis="thesis"))
        session.add(TacticalAudit(id="ta-manual", trade_id="trade-auto", order_filled=True, entry_price=100.0,
                                  closing_price=110.0, size=1.0, stop_loss=95.0, take_profit=120.0,
                                  trade_decision="Long", lesson_learned="manual",
                                  created_at=datetime.datetime(2026, 11, 2, 7, 0)))
        session.add(TacticalAudit(id="ta-auto", trade_id="trade-auto", origin="demo_auto", order_plan_number=1000001,
                                  order_filled=True, entry_price=200.0, closing_price=210.0, size=1.0, stop_loss=195.0,
                                  take_profit=220.0, trade_decision="Long", lesson_learned="",
                                  created_at=datetime.datetime(2026, 11, 2, 8, 0)))
        session.commit()

    mock_select.return_value.execute.side_effect = ["tactical", "edit", "entry_price", "save", "back"]
    with patch("cli.main.get_mandatory_text", side_effect=["1", "b"]), \
         patch("cli.main.get_mandatory_float", return_value=105.0), \
         patch("builtins.input", return_value=""):
        flow_repair_analysis_audits()

    with Session(in_memory_db) as session:
        assert session.get(TacticalAudit, "ta-manual").entry_price == 105.0
        auto = session.get(TacticalAudit, "ta-auto")
        assert (auto.entry_price, auto.origin) == (200.0, "demo_auto")
    assert "Automatic executions (demo_auto) are not offered for repair." in capsys.readouterr().out
