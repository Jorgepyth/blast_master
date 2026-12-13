import os
import uuid
import datetime
from enum import Enum
from typing import Dict, Any, List, Optional
from sqlalchemy import String, DateTime, Numeric, Integer, ForeignKey, select, JSON, BigInteger, SmallInteger, Boolean, Text, event, text, DDL
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, Session, relationship
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def _enforce_sqlite_foreign_keys(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()

class LifecycleState(str, Enum):
    ANALYSIS = "ANALYSIS"
    PENDING_TACTICS = "PENDING_TACTICS"
    OPEN = "OPEN"
    PENDING_AUDITS = "PENDING_AUDITS"
    READY_FOR_NOTION = "READY_FOR_NOTION"
    COMPLETED = "COMPLETED"
    SYNCED = "SYNCED"
    FAILED = "FAILED"

def to_local_display(dt, fmt="%Y-%m-%d %H:%M"):
    if dt is None:
        return "N/A"
    
    if isinstance(dt, str):
        dt_str = dt.split(".")[0]
        parsed_dt = None
        for parse_fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                parsed_dt = datetime.datetime.strptime(dt_str, parse_fmt)
                break
            except ValueError:
                continue
        if not parsed_dt:
            try:
                parsed_dt = datetime.datetime.fromisoformat(dt_str.replace(" ", "T"))
            except ValueError:
                return dt
        dt = parsed_dt

    if dt.tzinfo is not None:
        guatemala_offset = datetime.timezone(datetime.timedelta(hours=-6))
        return dt.astimezone(guatemala_offset).strftime(fmt)
    else:
        # If naive, assume it is already local UTC-6 and format directly
        return dt.strftime(fmt)

class Base(DeclarativeBase):
    pass


class AssetBalance(Base):
    __tablename__ = "asset_balance"
    
    asset_code: Mapped[str] = mapped_column(String, primary_key=True)
    amount_atomic: Mapped[int] = mapped_column(BigInteger)
    scale: Mapped[int] = mapped_column(SmallInteger)

class EmotionCatalog(Base):
    __tablename__ = "emotion_catalog"
    
    emotion_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

class AssetConfig(Base):
    __tablename__ = "asset_config"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_name: Mapped[str] = mapped_column(String, unique=True)
    category: Mapped[str] = mapped_column(String)
    code: Mapped[str] = mapped_column(String, unique=True)
    display_name: Mapped[str] = mapped_column(String)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class AnalysisLayer(Base):
    __tablename__ = "analysis_layer"
    
    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trade_id: Mapped[str] = mapped_column(String, ForeignKey("unified_department.id", ondelete="CASCADE"))
    department: Mapped[str] = mapped_column(String)
    layer_name: Mapped[str] = mapped_column(String)
    direction: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    strength: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    thesis: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    unified_department: Mapped["UnifiedDepartment"] = relationship(back_populates="analysis_layers")

class UnifiedDepartment(Base):
    __tablename__ = "unified_department"
    
    id: Mapped[str] = mapped_column(String, primary_key=True)
    state: Mapped[str] = mapped_column(String, default=LifecycleState.ANALYSIS.value)
    asset: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None), onupdate=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))
    
    # Unified Fields
    market_bias: Mapped[str] = mapped_column(String)
    calc_edge: Mapped[float] = mapped_column(Numeric(18, 8))
    edge_description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Tactical fields merged in
    p4_hierarchy: Mapped[str] = mapped_column(String)
    p1_timeframe: Mapped[str] = mapped_column(String)
    p1_type: Mapped[str] = mapped_column(String)
    nodes_l1: Mapped[int] = mapped_column(Integer)
    nodes_l2: Mapped[int] = mapped_column(Integer)
    tactical_classification: Mapped[str] = mapped_column(String)
    long_prob: Mapped[float] = mapped_column(Numeric(18, 8))
    short_prob: Mapped[float] = mapped_column(Numeric(18, 8))
    no_trade_prob: Mapped[float] = mapped_column(Numeric(18, 8))
    is_backdated: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    efficiency_page_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    edge_validation_price: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    structural_invalidation: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    mark_price: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    # Spec 002 (plan.md §2.1), GT naive como `created_at`. `analysis_start_time`: el ancla del análisis (RF-13 a
    # RF-13c); `mark_price_time`: cuándo se tipeó el Mark Price, la hora tipeada en un retroactivo (RF-13d);
    # `saved_at`: la hora real de "Confirm & Save", también en un retroactivo (RF-13e). Vacías en las filas viejas.
    analysis_start_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    mark_price_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    saved_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    analysis_layers: Mapped[List["AnalysisLayer"]] = relationship(back_populates="unified_department", cascade="all, delete-orphan")
    efficiency_audit: Mapped[Optional["EfficiencyAudit"]] = relationship(back_populates="unified_department", cascade="all, delete-orphan", single_parent=True)
    tactical_audits: Mapped[List["TacticalAudit"]] = relationship(back_populates="unified_department", cascade="all, delete-orphan", order_by="TacticalAudit.created_at")

class EfficiencyAudit(Base):
    __tablename__ = "efficiency_audit"
    
    id: Mapped[str] = mapped_column(String, ForeignKey("unified_department.id", ondelete="CASCADE"), primary_key=True)
    bias_a: Mapped[str] = mapped_column(String)
    resolution_type: Mapped[Optional[str]] = mapped_column(String, nullable=True, default="Open")
    real_bias_b: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    structural_resolution: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    failure_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    specific_bias_compliance: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    false_regime_rate: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    efficiency_timeframe: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    resolution_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    # Spec 002 (N1, N25): `resolution_time` pasa a ser la hora del primer toque según las velas; la hora en que se
    # guardó el audit va a `audit_registration_time` (RF-14). `resolution_time_source` dice de dónde salió
    # `resolution_time` (`candles`, `corrected`) o por qué está vacío (el código de motivo) (RF-14b).
    audit_registration_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    resolution_time_source: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    lesson_learned: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Structural_MAE/MFE: entrada MANUAL (no hay feed de precio en el sistema —
    # evaluado explícitamente, ver commit). Precio real (no score 0-10), igual
    # convención que mark_price/edge_validation_price/structural_invalidation
    # en UnifiedDepartment. Se capturan en el wizard de RESOLUCIÓN del audit
    # (cli/main.py, rama audit_choice == "eff"), no en el de creación, porque
    # solo se conocen en retrospectiva.
    structural_mae: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    structural_mfe: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None), onupdate=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))

    unified_department: Mapped["UnifiedDepartment"] = relationship(back_populates="efficiency_audit")

class TacticalAudit(Base):
    __tablename__ = "tactical_audit"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trade_id: Mapped[str] = mapped_column(String, ForeignKey("unified_department.id", ondelete="CASCADE"))
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None), onupdate=lambda: datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None))
    notion_page_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    entry_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    exit_time: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    # Gates
    g1_trend_15m: Mapped[bool] = mapped_column(Boolean, default=False)
    g2_fractal_trend: Mapped[bool] = mapped_column(Boolean, default=False)
    g3_limit_order: Mapped[bool] = mapped_column(Boolean, default=False)
    g4_breathing: Mapped[bool] = mapped_column(Boolean, default=False)
    g5_manual_cooldown: Mapped[bool] = mapped_column(Boolean, default=False)
    g6_sl_validated: Mapped[bool] = mapped_column(Boolean, default=False)
    g7_tp_validated: Mapped[bool] = mapped_column(Boolean, default=False)

    # Confirmations
    c1_kl_support: Mapped[bool] = mapped_column(Boolean, default=False)
    c2_fractal_std: Mapped[bool] = mapped_column(Boolean, default=False)
    c3_fractal_1m: Mapped[bool] = mapped_column(Boolean, default=False)
    c4_fractal_1h: Mapped[bool] = mapped_column(Boolean, default=False)
    c5_kl_target: Mapped[bool] = mapped_column(Boolean, default=False)
    c6_liquidity: Mapped[bool] = mapped_column(Boolean, default=False)
    c7_retracement: Mapped[bool] = mapped_column(Boolean, default=False)
    c8_convergence_15m: Mapped[bool] = mapped_column(Boolean, default=False)

    # Metrics
    gates_failed: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    confirmations_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mfe_potencial_estimado: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)


    # Categorical data
    tier_setup: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    market_state: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    session: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    exit_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    trade_decision: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    followed_plan: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    primary_emotion: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    setup_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    htf_trend_context: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    ltf_trend_context: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    confirmation_5m_15m: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    confirmation_status: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Stop Deviation Journaling (auditable, no bloqueante) -- valor de StopDeviationReason.value
    stop_deviation_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Numeric scales
    anxiety_level: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    impatience_level: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mental_clarity_level: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    # Multi-Select fields
    emotions: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    behavioral_errors: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    cognitive_patterns: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    # Financial and execution metrics
    risk_usd: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    size: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    r_r: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    entry_price: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    closing_price: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    could_hit_tp: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    take_profit: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    stop_loss: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    # Stop Deviation Journaling: (stop_loss vs unified_department.structural_invalidation)
    stop_slippage_r: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    pnl_and_cost: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    mae_adverse: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    captured_mae: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    r_multiple: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    captured_mfe: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    mfe_favorable: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    notional_size: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    capital_at_risk: Mapped[Optional[float]] = mapped_column(Numeric(18, 8), nullable=True)
    order_filled: Mapped[bool] = mapped_column(Boolean, default=True)
    skip_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Text blocks
    lesson_learned: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    visual_lesson_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Justificación obligatoria del gate emocional (anxiety_level >= 4). Gate
    # independiente del Tier D/F -- ver ARCHITECTURE.md §15.
    emotional_gate_override_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    # Stop Deviation Journaling: nota libre opcional, nunca validada
    stop_deviation_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    pre_trade_emotions: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    mid_trade_emotions: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    post_trade_emotions: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    confirmation_params: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)

    # Trazabilidad de la migración histórica de `size` (Track B, tools/apply_historical_size_migration.py)
    size_source: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    size_match_confidence: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    size_migrated_at: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Spec 003 (RF-46, D27; plan.md §2.2): origen de la ejecución, `manual` o `demo_auto`. Las filas de antes de la
    # spec se leen `manual` (INV-7). `order_plan_number` une una ejecución automática con su plan; nulo en las manuales.
    origin: Mapped[str] = mapped_column(String, nullable=False, default="manual", server_default="manual")
    order_plan_number: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    unified_department: Mapped["UnifiedDepartment"] = relationship(back_populates="tactical_audits")

class BackfillHistory(Base):
    """
    Spec 002 (RF-18, N27; plan.md §2.2): una fila por cada cambio que aplica el backfill, en la DB de cada cuenta.
    Solo acepta inserciones: dos triggers abortan cualquier UPDATE o DELETE (se crean junto con la tabla).
    `kind` es `fill`, `accepted_conflict` o `legacy_move`; `source`, `candles` o un código de motivo.
    """
    __tablename__ = "backfill_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    run_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    table_name: Mapped[str] = mapped_column(String, nullable=False)
    record_id: Mapped[str] = mapped_column(String, nullable=False)
    field: Mapped[str] = mapped_column(String, nullable=False)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String, nullable=False)


for _statement in ("UPDATE", "DELETE"):
    event.listen(BackfillHistory.__table__, "after_create", DDL(
        f"CREATE TRIGGER IF NOT EXISTS backfill_history_no_{_statement.lower()} BEFORE {_statement} ON backfill_history "
        "BEGIN SELECT RAISE(ABORT, 'backfill_history is append-only'); END"))


class OrderPlan(Base):
    """
    Spec 003 (RF-1, RF-49, NFR-1; plan.md §2.1): un registro por cada cálculo de un plan de orden (al guardar, al
    confirmar y en cada reintento), haya orden o no; si no la hay, `reason` lleva el motivo. Solo acepta inserciones:
    dos triggers abortan cualquier UPDATE o DELETE. **Sin clave foránea** hacia `unified_department`: el plan conserva
    el `trade_id` aunque el análisis se purgue. `plan_number` = índice de la cuenta × 1 000 000 + `id` (T7).
    """
    __tablename__ = "order_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_number: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    trade_id: Mapped[str] = mapped_column(String(36), nullable=False)
    account_key: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    mode: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    anchor_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    saved_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    symbol: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    direction: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    entry_ref: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    stop: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    tp_a: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    tp_b: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    unit: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    volume_total: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    volume_half: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    balance_used: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    risk_pct: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    commission_per_lot: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    spread_at_calc: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    caps_snapshot: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    shadow_limit_entry: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    # Cuando hay `reason`, el detalle con el que falló la regla ("spread 0.2, limit 0.14") y los niveles del análisis
    # que el plan vio al calcular. Los niveles se pueden corregir después en el análisis (`updated_at`); aquí queda lo
    # que el plan juzgó. Los planes anteriores a esta columna los tienen nulos (se agregan por el shim de `init_db`).
    detail: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    validation_price: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)
    invalidation_price: Mapped[Optional[float]] = mapped_column(Numeric, nullable=True)


class OrderEvent(Base):
    """
    Spec 003 (RF-37, NFR-1; plan.md §2.1): cada evento de un plan, del programa automático (`source = ea`) o de
    blast_master (`source = blast_master`), en el orden en que llega. `event_uid` es único, así una ingesta repetida
    no duplica nada. `half` es `A`, `B` o nulo; `payload` es JSON (ticket, precio, volumen, resultado, comisión, swap,
    motivo). El estado de un plan se deriva de sus eventos (plan.md §3.6). Solo inserciones, sin clave foránea.
    """
    __tablename__ = "order_event"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_uid: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    plan_number: Mapped[int] = mapped_column(Integer, nullable=False)
    trade_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    at_utc: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    half: Mapped[Optional[str]] = mapped_column(String(1), nullable=True)
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class ShadowSignal(Base):
    """
    Spec 003 (RF-50 a RF-52; plan.md §2.1): registros en paralelo de cada análisis — qué habrían hecho la orden límite
    a mitad de camino (`limit_midpoint_4h`, `limit_midpoint_noexp`), el edge mixto (`mixed_edge`), O2 (`o2`), y el
    resultado medido del plan (`plan_outcome`). `row_type` es `signal` o `result`. `mixed_edge` y `o2` nunca se
    muestran (INV-4, RF-51). Solo inserciones, sin clave foránea.
    """
    __tablename__ = "shadow_signal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trade_id: Mapped[str] = mapped_column(String(36), nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    row_type: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


for _table in (OrderPlan.__table__, OrderEvent.__table__, ShadowSignal.__table__):
    for _statement in ("UPDATE", "DELETE"):
        event.listen(_table, "after_create", DDL(
            f"CREATE TRIGGER IF NOT EXISTS {_table.name}_no_{_statement.lower()} BEFORE {_statement} ON {_table.name} "
            f"BEGIN SELECT RAISE(ABORT, '{_table.name} is append-only'); END"))

engine_default = None


class ExecutionSchemaPending(RuntimeError):
    """Spec 003 (NFR-1, T73; revisión A2): una DB del diario que ya existe todavía no tiene las tablas de la spec 003.
    `init_db` no las agrega sola: las agrega `python -m tools.migrate_execution_schema` (T73), después del ensayo sobre
    copias, el backup y la aprobación del usuario. La DB queda sin tocar."""


def execution_schema_pending(db_url: str) -> bool:
    """Spec 003 (revisión A2): si el archivo ya es un diario (tiene `unified_department`) y todavía no tiene
    `order_plan`. Lee en solo lectura (`mode=ro`), antes de abrir el motor. Una DB nueva, vacía o en memoria no está
    pendiente: `create_all` la crea entera."""
    import sqlite3
    from contextlib import closing
    from pathlib import Path
    path = db_url[len("sqlite:///"):] if db_url.startswith("sqlite:///") else ""
    if path in ("", ":memory:") or not os.path.exists(path):
        return False
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as con:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    return "unified_department" in tables and "order_plan" not in tables


def init_db(db_url: str = "sqlite:///.data/flight_account_001_xauusd.db", *, migrate_execution_schema: bool = False):
    """Abre (y crea o completa) una DB del diario. `migrate_execution_schema=True` lo pasa solo la migración de T73 y los
    tests de migraciones: sin eso, un diario que ya existe sin las tablas de la spec 003 levanta `ExecutionSchemaPending`
    sin tocarlo (NFR-1, revisión A2)."""
    global engine_default
    if not migrate_execution_schema and execution_schema_pending(db_url):
        raise ExecutionSchemaPending(
            f"{db_url}: this journal database does not have the spec 003 tables yet. They are added only by "
            "`python -m tools.migrate_execution_schema` (task T73: rehearsal on copies, backup and approval). "
            "Nothing was changed.")
    if db_url.startswith("sqlite:///.data"):
        os.makedirs(os.path.dirname(db_url.split("sqlite:///")[1]), exist_ok=True)
    engine = create_engine(db_url, connect_args={'check_same_thread': False, 'timeout': 15})

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    Base.metadata.create_all(engine)
    
    # Safe migration for legacy state
    from sqlalchemy import inspect
    with engine.begin() as conn:
        try:
            conn.execute(text("UPDATE unified_department SET state = 'PENDING_AUDITS' WHERE state = 'PENDING_TACTICAL_AUDIT'"))
        except Exception:
            pass
            
        inspector = inspect(engine)
        if "unified_department" in inspector.get_table_names():
            ud_columns = [col['name'] for col in inspector.get_columns('unified_department')]
            if 'edge_validation_price' not in ud_columns:
                conn.execute(text("ALTER TABLE unified_department ADD COLUMN edge_validation_price NUMERIC"))
            if 'structural_invalidation' not in ud_columns:
                conn.execute(text("ALTER TABLE unified_department ADD COLUMN structural_invalidation NUMERIC"))
            if 'mark_price' not in ud_columns:
                conn.execute(text("ALTER TABLE unified_department ADD COLUMN mark_price NUMERIC"))

        # Migrate TacticalAudit table
        # NOTE: the 1:1 -> 1:many restructuring (surrogate `id` PK, new `trade_id` FK,
        # `created_at`/`updated_at`/`notion_page_id` columns) is NOT handled by this
        # additive-only shim -- it requires a table rebuild (PK change) with a backup,
        # done by the dedicated, explicitly-gated tools/migrate_tactical_audit_1n.py.
        if "tactical_audit" in inspector.get_table_names():
            columns = [col['name'] for col in inspector.get_columns('tactical_audit')]
            if 'could_hit_tp' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN could_hit_tp VARCHAR"))
            if 'ltf_trend_context' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN ltf_trend_context VARCHAR"))
            if 'notional_size' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN notional_size NUMERIC DEFAULT 0.0"))
            if 'capital_at_risk' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN capital_at_risk NUMERIC DEFAULT 0.0"))
            if 'visual_lesson_path' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN visual_lesson_path TEXT"))
            if 'pre_trade_emotions' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN pre_trade_emotions VARCHAR"))
            if 'mid_trade_emotions' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN mid_trade_emotions VARCHAR"))
            if 'post_trade_emotions' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN post_trade_emotions VARCHAR"))
            if 'confirmation_params' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN confirmation_params JSON"))
            if 'confirmation_5m_15m' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN confirmation_5m_15m VARCHAR"))
            if 'followed_plan' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN followed_plan VARCHAR"))
            
            # Motor B Additions
            for gate in ['g1_trend_15m', 'g2_fractal_trend', 'g3_limit_order', 'g4_breathing', 'g5_manual_cooldown', 'g6_sl_validated', 'g7_tp_validated']:
                if gate not in columns:
                    conn.execute(text(f"ALTER TABLE tactical_audit ADD COLUMN {gate} BOOLEAN DEFAULT 0"))
            
            for conf in ['c1_kl_support', 'c2_fractal_std', 'c3_fractal_1m', 'c4_fractal_1h', 'c5_kl_target', 'c6_liquidity', 'c7_retracement', 'c8_convergence_15m']:
                if conf not in columns:
                    conn.execute(text(f"ALTER TABLE tactical_audit ADD COLUMN {conf} BOOLEAN DEFAULT 0"))
            
            if 'gates_failed' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN gates_failed INTEGER"))
            if 'confirmations_count' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN confirmations_count INTEGER"))
            if 'mfe_potencial_estimado' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN mfe_potencial_estimado NUMERIC"))
            if 'r_multiple' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN r_multiple NUMERIC"))
            if 'captured_mfe' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN captured_mfe NUMERIC"))
            if 'order_filled' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN order_filled BOOLEAN DEFAULT 1"))
            if 'skip_reason' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN skip_reason VARCHAR"))
            for _sz_col in ('size_source', 'size_match_confidence', 'size_migrated_at'):
                if _sz_col not in columns:
                    conn.execute(text(f"ALTER TABLE tactical_audit ADD COLUMN {_sz_col} VARCHAR"))
            if 'emotional_gate_override_reason' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN emotional_gate_override_reason VARCHAR"))
            if 'stop_slippage_r' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN stop_slippage_r NUMERIC"))
            if 'stop_deviation_reason' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN stop_deviation_reason VARCHAR"))
            if 'stop_deviation_note' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN stop_deviation_note TEXT"))
            # Spec 003 (RF-46, plan.md §2.2): las filas que ya existen quedan `manual` por el DEFAULT.
            if 'origin' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN origin VARCHAR NOT NULL DEFAULT 'manual'"))
            if 'order_plan_number' not in columns:
                conn.execute(text("ALTER TABLE tactical_audit ADD COLUMN order_plan_number INTEGER"))

        # Migrate OrderPlan table (spec 003): el detalle del rechazo y los niveles que vio el plan. Solo agrega columnas;
        # los triggers de solo-inserción (UPDATE/DELETE) no se tocan, y el guard de `execution_schema_pending` ya
        # garantizó que la tabla existe si la DB es un diario.
        if "order_plan" in inspector.get_table_names():
            columns = [col['name'] for col in inspector.get_columns('order_plan')]
            if 'detail' not in columns:
                conn.execute(text("ALTER TABLE order_plan ADD COLUMN detail TEXT"))
            for _lv_col in ('validation_price', 'invalidation_price'):
                if _lv_col not in columns:
                    conn.execute(text(f"ALTER TABLE order_plan ADD COLUMN {_lv_col} NUMERIC"))

        # Migrate EfficiencyAudit table
        if "efficiency_audit" in inspector.get_table_names():
            columns = [col['name'] for col in inspector.get_columns('efficiency_audit')]
            if 'false_regime_rate' not in columns:
                pass
            if 'efficiency_timeframe' not in columns:
                conn.execute(text("ALTER TABLE efficiency_audit ADD COLUMN efficiency_timeframe VARCHAR"))
            if 'structural_mae' not in columns:
                conn.execute(text("ALTER TABLE efficiency_audit ADD COLUMN structural_mae NUMERIC"))
            if 'structural_mfe' not in columns:
                conn.execute(text("ALTER TABLE efficiency_audit ADD COLUMN structural_mfe NUMERIC"))

        # Migrate UnifiedDepartment table
        if "unified_department" in inspector.get_table_names():
            columns = [col['name'] for col in inspector.get_columns('unified_department')]
            if 'efficiency_page_id' not in columns:
                conn.execute(text("ALTER TABLE unified_department ADD COLUMN efficiency_page_id VARCHAR"))
            if 'is_backdated' not in columns:
                conn.execute(text("ALTER TABLE unified_department ADD COLUMN is_backdated BOOLEAN DEFAULT 0"))
            # Spec 002 (plan.md §2.1, NFR-1): solo agregados, vacíos en las filas viejas.
            for _col in ("analysis_start_time", "mark_price_time", "saved_at"):
                if _col not in columns:
                    conn.execute(text(f"ALTER TABLE unified_department ADD COLUMN {_col} DATETIME"))

        if "efficiency_audit" in inspector.get_table_names():
            columns = [col['name'] for col in inspector.get_columns('efficiency_audit')]
            if 'audit_registration_time' not in columns:
                conn.execute(text("ALTER TABLE efficiency_audit ADD COLUMN audit_registration_time DATETIME"))
            if 'resolution_time_source' not in columns:
                conn.execute(text("ALTER TABLE efficiency_audit ADD COLUMN resolution_time_source VARCHAR"))
                
    if db_url == "sqlite:///.data/flight_account_001_xauusd.db":
        engine_default = engine
    return engine

def copy_assets_to_current_db(target_engine):
    from sqlalchemy.orm import Session
    from sqlalchemy import create_engine, select
    
    # Bind explicitly to the migrated main account database
    main_db_path = "sqlite:///.data/flight_account_001_xauusd.db"
    source_engine = create_engine(main_db_path)
    
    with Session(source_engine) as main_session:
        assets = main_session.scalars(select(AssetConfig)).all()
        if not assets:
            return
            
        with Session(target_engine) as target_session:
            for asset in assets:
                # Duplicate the configuration structure into the new flight account database mappings
                # Ensure to clear instance state attributes to avoid SQLAlchemy identity mapper collisions
                target_session.merge(AssetConfig(
                    asset_name=asset.asset_name,
                    category=asset.category,
                    code=asset.code,
                    display_name=asset.display_name,
                    active=asset.active
                ))
            target_session.commit()

def get_assets(engine=None) -> List[str]:
    eng = engine or engine_default
    with Session(eng) as session:
        return [a.asset_name for a in session.scalars(select(AssetConfig)).all()]

def add_asset(asset_name: str, category: str = "Crypto", code: str = None, display_name: str = None, engine=None) -> None:
    if code is None:
        code = asset_name
    if display_name is None:
        display_name = asset_name

    eng = engine or engine_default
    with Session(eng) as session:
        existing = session.scalar(select(AssetConfig).where(AssetConfig.asset_name == asset_name))
        if not existing:
            new_asset = AssetConfig(asset_name=asset_name, category=category, code=code, display_name=display_name)
            session.add(new_asset)
            session.commit()

def _to_primitives(model: Any) -> dict:
    if hasattr(model, 'model_dump'):
        d = model.model_dump()
    elif isinstance(model, dict):
        d = model.copy()
    else:
        return {}
    return {k: v.value if hasattr(v, 'value') else v for k, v in d.items()}

def update_record_state(record_id: str, new_state: LifecycleState, append_payload: dict = None, tactical_audit_id: Optional[str] = None, engine=None):
    from rich.console import Console
    console = Console()
    eng = engine or engine_default
    append_payload = append_payload or {}
    with Session(eng) as session:
        try:
            stmt = select(UnifiedDepartment).where(UnifiedDepartment.id == record_id)
            record = session.scalars(stmt).first()
            if not record:
                return False
                
            record.state = new_state.value

            if 'audit_efficiency' in append_payload:
                ae_dict = append_payload['audit_efficiency']
                valid_keys = {c.key for c in EfficiencyAudit.__table__.columns}
                filtered_ae = {}
                import math
                for k, v in ae_dict.items():
                    if k in valid_keys:
                        col = EfficiencyAudit.__table__.columns.get(k)
                        is_nan = False
                        if isinstance(v, str) and v.lower() == "nan":
                            is_nan = True
                        elif isinstance(v, float) and math.isnan(v):
                            is_nan = True
                        
                        if is_nan:
                            if col is not None and isinstance(col.type, String):
                                filtered_ae[k] = "nan"
                            else:
                                filtered_ae[k] = None
                        else:
                            filtered_ae[k] = v
                
                if record.efficiency_audit:
                    for k, v in filtered_ae.items():
                        setattr(record.efficiency_audit, k, v)
                    record.efficiency_audit.updated_at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None)
                else:
                    new_ae = EfficiencyAudit(id=record_id, **filtered_ae)
                    session.add(new_ae)
                    
            if 'bias_a' in append_payload:
                bias_a_val = append_payload['bias_a']
                if record.efficiency_audit:
                    record.efficiency_audit.bias_a = bias_a_val
                    record.efficiency_audit.updated_at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None)
                else:
                    new_ae = EfficiencyAudit(id=record_id, bias_a=bias_a_val)
                    session.add(new_ae)
                    
            if 'audit_tactical' in append_payload:
                at_dict = append_payload['audit_tactical']
                if 'size_btc' in at_dict and 'size' not in at_dict:
                    at_dict['size'] = at_dict['size_btc']
                if 'mae' in at_dict and 'mae_adverse' not in at_dict:
                    at_dict['mae_adverse'] = at_dict['mae']
                if 'mfe' in at_dict and 'mfe_favorable' not in at_dict:
                    at_dict['mfe_favorable'] = at_dict['mfe']
                    
                valid_keys = {c.key for c in TacticalAudit.__table__.columns}
                filtered_at = {}
                import math
                for k, v in at_dict.items():
                    if k in valid_keys:
                        col = TacticalAudit.__table__.columns.get(k)
                        is_nan = False
                        if isinstance(v, str) and v.lower() == "nan":
                            is_nan = True
                        elif isinstance(v, float) and math.isnan(v):
                            is_nan = True
                        
                        if is_nan:
                            if col is not None and isinstance(col.type, String):
                                filtered_at[k] = "nan"
                            else:
                                filtered_at[k] = None
                        else:
                            filtered_at[k] = v
                
                if tactical_audit_id:
                    target_ta = next((ta for ta in record.tactical_audits if ta.id == tactical_audit_id), None)
                    if target_ta is None:
                        raise ValueError(f"tactical_audit_id={tactical_audit_id!r} not found under record {record_id!r}")
                    for k, v in filtered_at.items():
                        setattr(target_ta, k, v)
                    target_ta.updated_at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None)
                else:
                    new_at = TacticalAudit(trade_id=record_id, **filtered_at)
                    session.add(new_at)

            record.updated_at = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-6))).replace(tzinfo=None)
            session.commit()
            return True
        except Exception as e:
            session.rollback()
            console.print(f"[bold red]Database Error in update_record_state: {e}[/bold red]")
            return False

def get_unified_created_at(trade_id: str, engine=None) -> Optional[datetime.datetime]:
    """Devuelve UnifiedDepartment.created_at para trade_id, o None si no existe.

    Usada por el Tactical Audit (cli/main.py) para auto-derivar año/mes/día de
    Entry Time del momento en que se hizo el unified analysis, sin depender de
    que el payload del caller lo haya incluido (hay 3 puntos de entrada al
    flujo táctico y no todos construyen el mismo payload) — consulta directa
    por trade_id para que el mecanismo aplique igual sin importar el camino.
    """
    eng = engine or engine_default
    with Session(eng) as session:
        return session.scalar(
            select(UnifiedDepartment.created_at).where(UnifiedDepartment.id == trade_id)
        )

def get_unified_structural_invalidation(trade_id: str, engine=None) -> Optional[float]:
    """Devuelve UnifiedDepartment.structural_invalidation para trade_id, o None si no
    existe / es NULL -- usada por Stop Deviation Journaling (cli/main.py) para computar
    stop_slippage_r. None se propaga tal cual, nunca se sustituye (Stop Deviation
    Journaling nunca bloquea el guardado).
    """
    eng = engine or engine_default
    with Session(eng) as session:
        value = session.scalar(
            select(UnifiedDepartment.structural_invalidation).where(UnifiedDepartment.id == trade_id)
        )
        return float(value) if value is not None else None

def get_records_by_state(state: LifecycleState | List[LifecycleState], engine=None) -> List[dict]:
    eng = engine or engine_default
    with Session(eng) as session:
        if isinstance(state, list):
            state_vals = [s.value for s in state]
            stmt = select(UnifiedDepartment).where(UnifiedDepartment.state.in_(state_vals))
        else:
            stmt = select(UnifiedDepartment).where(UnifiedDepartment.state == state.value)
        records = session.scalars(stmt).all()
        
        results = []
        for r in records:
            payload = {
                "asset": r.asset,
                "edge_description": r.edge_description,
                "efficiency": {
                    "Market_Bias": r.market_bias,
                    "Calc_edge": r.calc_edge,
                    "Edge_Validation_Price": r.edge_validation_price,
                    "Structural_Invalidation": r.structural_invalidation,
                    "Mark_Price": r.mark_price,
                },
                "tactical": {
                    "tactical_classification": r.tactical_classification,
                    "calc_edge": r.calc_edge,
                },
                "analysis_layers": [
                    {
                        "department": al.department,
                        "layer_name": al.layer_name,
                        "direction": al.direction,
                        "strength": al.strength
                    } for al in r.analysis_layers
                ]
            }
            if r.efficiency_audit:
                payload["audit_efficiency"] = {
                    "bias_a": r.efficiency_audit.bias_a,
                    "resolution_type": r.efficiency_audit.resolution_type,
                    "real_bias_b": r.efficiency_audit.real_bias_b,
                    "structural_resolution": r.efficiency_audit.structural_resolution,
                    "failure_reason": r.efficiency_audit.failure_reason,
                    "specific_bias_compliance": r.efficiency_audit.specific_bias_compliance,
                    "false_regime_rate": r.efficiency_audit.false_regime_rate,
                    "efficiency_timeframe": r.efficiency_audit.efficiency_timeframe,
                    "resolution_time": r.efficiency_audit.resolution_time,
                    "lesson_learned": r.efficiency_audit.lesson_learned
                }
            # NOTE: a UnifiedDepartment can now have multiple tactical_audit rows
            # (1:many). This function intentionally keeps its "one payload per
            # analysis" contract for its existing callers (the PENDING_AUDITS
            # picker in flow_pending_audits(), and cli/ui_manager.py's pending
            # count/table) -- both only ever deal with the single in-flight
            # tactical draft of a still-open analysis. It surfaces only the most
            # recently created row here; it is NOT the place to enumerate every
            # execution of an analysis -- use TacticalAudit / get_tactical_audit_sync_targets()
            # directly for that.
            latest_ta = max(r.tactical_audits, key=lambda ta: ta.created_at) if r.tactical_audits else None
            if latest_ta:
                payload["audit_tactical"] = {
                    "id": latest_ta.id,
                    "order_filled": latest_ta.order_filled,
                    "could_hit_tp": latest_ta.could_hit_tp,
                    "entry_time": latest_ta.entry_time,
                    "exit_time": latest_ta.exit_time,
                    "tier_setup": latest_ta.tier_setup,
                    "market_state": latest_ta.market_state,
                    "session": latest_ta.session,
                    "exit_type": latest_ta.exit_type,
                    "trade_decision": latest_ta.trade_decision,
                    "followed_plan": latest_ta.followed_plan,
                    "primary_emotion": latest_ta.primary_emotion,
                    "setup_type": latest_ta.setup_type,
                    "htf_trend_context": latest_ta.htf_trend_context,
                    "ltf_trend_context": latest_ta.ltf_trend_context,
                    "confirmation_5m_15m": latest_ta.confirmation_5m_15m,
                    "confirmation_status": latest_ta.confirmation_status,
                    "anxiety_level": latest_ta.anxiety_level,
                    "impatience_level": latest_ta.impatience_level,
                    "mental_clarity_level": latest_ta.mental_clarity_level,
                    "emotions": latest_ta.emotions or [],
                    "behavioral_errors": latest_ta.behavioral_errors or [],
                    "cognitive_patterns": latest_ta.cognitive_patterns or [],
                    "risk_usd": latest_ta.risk_usd,
                    "size": latest_ta.size,
                    "r_r": latest_ta.r_r,
                    "entry_price": latest_ta.entry_price,
                    "closing_price": latest_ta.closing_price,
                    "take_profit": latest_ta.take_profit,
                    "stop_loss": latest_ta.stop_loss,
                    "pnl_and_cost": latest_ta.pnl_and_cost,
                    "mae": latest_ta.mae_adverse,
                    "mfe": latest_ta.mfe_favorable,
                    "notional_size": latest_ta.notional_size,
                    "capital_at_risk": latest_ta.capital_at_risk,
                    "lesson_tact": latest_ta.lesson_learned,
                    "visual_lesson_path": latest_ta.visual_lesson_path,
                    "pre_trade_emotions": latest_ta.pre_trade_emotions,
                    "mid_trade_emotions": latest_ta.mid_trade_emotions,
                    "post_trade_emotions": latest_ta.post_trade_emotions,
                    "confirmation_params": latest_ta.confirmation_params or []
                }

            results.append({
                "id": r.id,
                "state": r.state,
                "created_at": r.created_at,
                "updated_at": r.updated_at,
                "payload": payload
            })

        return results

def get_tactical_audit_sync_targets(engine=None) -> List[dict]:
    """One dict per (unified_department, tactical_audit) pairing still missing
    a Notion Tactical page, across analyses in READY_FOR_NOTION, FAILED, or
    already-SYNCED state -- lets tools/notion_sync.py sync each execution of
    an analysis independently, including new ones added after the parent
    analysis was already SYNCED."""
    eng = engine or engine_default
    with Session(eng) as session:
        state_vals = [LifecycleState.READY_FOR_NOTION.value, LifecycleState.FAILED.value, LifecycleState.SYNCED.value]
        stmt = select(UnifiedDepartment).where(UnifiedDepartment.state.in_(state_vals))
        records = session.scalars(stmt).all()

        results = []
        for r in records:
            for ta in r.tactical_audits:
                if ta.notion_page_id:
                    continue
                results.append({
                    "trade_id": r.id,
                    "tactical_audit_id": ta.id,
                    "asset": r.asset,
                    "tactical": {
                        "tactical_classification": r.tactical_classification,
                        "calc_edge": r.calc_edge,
                    },
                    "audit_tactical": {
                        "order_filled": ta.order_filled,
                        "entry_time": ta.entry_time,
                        "exit_time": ta.exit_time,
                        "origin": ta.origin,              # spec 003 (T52, RF-46)
                    },
                    "created_at": ta.created_at,
                    "eff_page_id": r.efficiency_page_id,
                })
        return results
