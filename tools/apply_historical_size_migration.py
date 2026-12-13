#!/usr/bin/env python3
"""
apply_historical_size_migration.py -- Track B, Paso 3. ESCRIBE en las DBs de cuenta.

Backfillea tactical_audit.size (volumen real en lotes) desde
tools/migration_data/candidatos_size_reviewed.csv (revisado a mano por George en
el Paso 2), y condicionalmente recalcula risk_usd via tools/pnl_calculator.

Reglas (fijadas con George):
  1. Backup obligatorio de las 3 DBs a .data/archives/*.pre_migration_<ts> ANTES
     de escribir nada; se verifica que los 3 archivos existan.
  2. ALTER TABLE aditivo e idempotente (patron tools/database.py:273-353):
     size_source TEXT, size_match_confidence TEXT, size_migrated_at TEXT (nullable).
  3. Filas approved=TRUE del CSV:
       UPDATE tactical_audit SET size = candidato_volume,
         size_source = 'migrated_mt5_report_v1',
         size_match_confidence = tier,
         size_migrated_at = <now>
       WHERE id = <trade_id>.
  4. Las 9 filas SIN_MATCH (lista fija de trade_id -- son trades reales cerrados
     cuya posicion MT5 no esta en este export, ver Investigacion B):
       UPDATE tactical_audit SET size_source = 'not_in_export',
         size_migrated_at = <now>
       WHERE id = <trade_id>.
     size NO se toca (queda en 1).
  5. risk_usd (columna persistida): recomputar con pnl_calculator.quantify() y el
     size ya migrado SOLO cuando el asset resuelve a un symbol VERIFICADO
     (hoy: XAUUSDT.P -> XAUUSD, contract_size=100). Para BTCUSDT.P / US100
     (contract_size NO VERIFICADO) risk_usd se pone NULL. notional_size /
     notional_size_usd NO se tocan (fuera de alcance de este paso).
  6. NUNCA se escribe una fila approved != TRUE.

Dry-run por defecto (no toca nada, no hace backup). Para aplicar de verdad:
    python tools/apply_historical_size_migration.py --confirm --i-understand-this-is-production

Validacion previa: se corre validate_reviewed_csv() del match; si rechaza, aborta.
"""
import argparse
import csv
import logging
import os
import shutil
import sys
from datetime import datetime
from decimal import Decimal

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from dotenv import load_dotenv
load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from tools.database import TacticalAudit, UnifiedDepartment
from tools.match_historical_trades import validate_reviewed_csv
from tools import pnl_calculator

DEFAULT_REVIEWED = os.path.join(ROOT_DIR, "tools", "migration_data", "candidatos_size_reviewed.csv")
DEFAULT_DATA_DIR = os.path.join(ROOT_DIR, ".data")
DB_NAMES = [
    "flight_account_001_xauusd.db",
    "flight_account_002_btcusdtp.db",
    "flight_account_003_us100.db",
]
TRACEABILITY_COLS = {
    "size_source": "TEXT",
    "size_match_confidence": "TEXT",
    "size_migrated_at": "TEXT",
}

# Trades EXECUTED reales cuya posicion MT5 no aparece en ReportHistory-87050257.xlsx
# (todas con r_multiple / pnl_and_cost / exit_time poblados -- Investigacion B, 2026-09-03).
# NO dependen de la columna approved: no tienen candidato que aprobar.
SIN_MATCH_TRADE_IDS = [
    "22acd14d-4e98-48e5-b6e5-41628f214d3d",
    "9fb17739-cb19-4771-836a-d3b6b28591bb",
    "7b6e9c10-50a6-4503-9044-04223b7a658b",
    "42a48654-51d8-467a-81e1-1e5a230380df",
    "695b2b4b-fbc0-461e-a108-01576bad312e",
    "2834cbeb-b65f-4cad-97ca-1807e3193b23",
    "0a68d499-0175-4048-acc4-8412edbb51c4",
    "67b3f403-64d5-458c-832d-c00f77b1c09a",
    "45c7ffc0-4523-48e5-a542-b6dce424532f",
]

_TRUTHY = {"true", "1", "yes", "si", "x", "y"}


def _now_iso():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _archives_dir(data_dir):
    return os.path.join(data_dir, "archives")


def setup_logging(ts, data_dir):
    arch = _archives_dir(data_dir)
    os.makedirs(arch, exist_ok=True)
    logfile = os.path.join(arch, f"apply_historical_size_migration_{ts}.log")
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(logfile), logging.StreamHandler(sys.stdout)],
        force=True,
    )
    return logfile


def backup_dbs(data_dir, ts):
    arch = _archives_dir(data_dir)
    os.makedirs(arch, exist_ok=True)
    made = []
    for name in DB_NAMES:
        src = os.path.join(data_dir, name)
        if not os.path.exists(src):
            raise SystemExit(f"[ABORT] no existe la DB a respaldar: {src}")
        dst = os.path.join(arch, f"{name}.pre_migration_{ts}")
        shutil.copy2(src, dst)
        made.append(dst)
    for dst in made:
        if not (os.path.exists(dst) and os.path.getsize(dst) > 0):
            raise SystemExit(f"[ABORT] backup no verificable: {dst}")
        logging.info("backup OK: %s (%d bytes)", dst, os.path.getsize(dst))
    return made


def add_traceability_columns(engine, apply):
    with engine.begin() as conn:
        cols = {c["name"] for c in inspect(engine).get_columns("tactical_audit")}
        for col, sqltype in TRACEABILITY_COLS.items():
            if col in cols:
                logging.info("columna ya existe, se omite: %s", col)
                continue
            if apply:
                conn.execute(text(f"ALTER TABLE tactical_audit ADD COLUMN {col} {sqltype}"))
                logging.info("ADD COLUMN %s %s", col, sqltype)
            else:
                logging.info("[dry-run] ADD COLUMN %s %s", col, sqltype)


def load_approved(reviewed_csv):
    with open(reviewed_csv, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    approved = [r for r in rows if (r.get("approved") or "").strip().lower() in _TRUTHY]
    return rows, approved


def migrate(engine, apply, approved_rows, now):
    """UPDATE (raw SQL) de size + trazabilidad + risk_usd para las filas approved de
    UNA db. Devuelve la lista de acciones (para log). Nunca toca una fila que no este
    en `approved_rows`."""
    actions = []
    with Session(engine) as s:
        for r in approved_rows:
            tid = r["trade_id"]
            ta = s.get(TacticalAudit, tid)
            if ta is None:
                logging.warning("trade_id no encontrado en esta DB, se omite: %s", tid)
                continue
            u = s.get(UnifiedDepartment, ta.trade_id)
            new_size = Decimal(str(r["candidato_volume"]))

            # risk_usd condicional (Paso 0.2: risk_usd SI esta persistida)
            new_risk = "unchanged"
            try:
                q = pnl_calculator.quantify(
                    u.asset, ta.entry_price, new_size, ta.stop_loss, ta.take_profit)
                new_risk = q["loss_usd"].quantize(Decimal("0.00000001"))  # VERIFICADO, col NUMERIC(18,8)
            except (pnl_calculator.UnverifiedSymbolError, pnl_calculator.UnknownSymbolError):
                new_risk = None                              # NO VERIFICADO -> NULL

            actions.append({
                "trade_id": tid, "asset": u.asset, "old_size": ta.size,
                "new_size": new_size, "old_risk_usd": ta.risk_usd, "new_risk_usd": new_risk,
                "tier": r["tier"],
            })
            if not apply:
                continue
            if new_risk == "unchanged":
                s.execute(text(
                    "UPDATE tactical_audit SET size=:sz, size_source='migrated_mt5_report_v1', "
                    "size_match_confidence=:tier, size_migrated_at=:now WHERE id=:tid"
                ), {"sz": str(new_size), "tier": r["tier"], "now": now, "tid": tid})
            else:
                s.execute(text(
                    "UPDATE tactical_audit SET size=:sz, risk_usd=:risk, "
                    "size_source='migrated_mt5_report_v1', size_match_confidence=:tier, "
                    "size_migrated_at=:now WHERE id=:tid"
                ), {"sz": str(new_size), "risk": (None if new_risk is None else str(new_risk)),
                    "tier": r["tier"], "now": now, "tid": tid})
        if apply:
            s.commit()
    return actions


def stamp_sin_match(engine, apply, now):
    """UPDATE size_source='not_in_export' (raw SQL) para las 9 filas SIN_MATCH
    presentes en esta DB. `size` NO se toca."""
    stamped = []
    with Session(engine) as s:
        for tid in SIN_MATCH_TRADE_IDS:
            ta = s.get(TacticalAudit, tid)
            if ta is None:
                continue
            stamped.append({"trade_id": tid, "size": ta.size})
            if apply:
                s.execute(text(
                    "UPDATE tactical_audit SET size_source='not_in_export', "
                    "size_migrated_at=:now WHERE id=:tid"
                ), {"now": now, "tid": tid})
        if apply:
            s.commit()
    return stamped


def group_by_report(engine):
    cols = {c["name"] for c in inspect(engine).get_columns("tactical_audit")}
    if not {"size_source", "size_match_confidence"} <= cols:
        return None
    with engine.connect() as conn:
        return conn.execute(text(
            "SELECT COUNT(*) AS n, size_source, size_match_confidence "
            "FROM tactical_audit GROUP BY size_source, size_match_confidence "
            "ORDER BY size_source, size_match_confidence"
        )).all()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reviewed", default=DEFAULT_REVIEWED)
    p.add_argument("--data-dir", default=DEFAULT_DATA_DIR,
                   help="dir con las 3 flight_account_*.db (default .data/; usar copias para probar)")
    p.add_argument("--confirm", action="store_true", help="aplica de verdad (default: dry-run)")
    p.add_argument("--i-understand-this-is-production", dest="prod_ok", action="store_true",
                   help="requerido junto con --confirm para escribir")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    setup_logging(ts, args.data_dir)
    apply = bool(args.confirm)
    if apply and not args.prod_ok:
        raise SystemExit("[ABORT] --confirm requiere tambien --i-understand-this-is-production")

    if not os.path.exists(args.reviewed):
        raise SystemExit(f"[ABORT] no existe el CSV revisado: {args.reviewed}")

    # 0. validacion dura del CSV revisado
    logging.info("validando %s ...", args.reviewed)
    validate_reviewed_csv(args.reviewed)
    all_rows, approved = load_approved(args.reviewed)
    by_tier = {}
    for r in approved:
        by_tier[r["tier"]] = by_tier.get(r["tier"], 0) + 1
    logging.info("approved=TRUE: %d filas  (%s)", len(approved), by_tier)

    mode = "APLICAR" if apply else "DRY-RUN"
    logging.info("=== %s ===  data-dir=%s", mode, args.data_dir)

    # 1. backup (solo al aplicar)
    if apply:
        backup_dbs(args.data_dir, ts)
    else:
        logging.info("[dry-run] se respaldarian: %s", ", ".join(DB_NAMES))

    now = _now_iso()
    approved_by_db = {}
    for r in approved:
        approved_by_db.setdefault(r["db_file"], []).append(r)

    for name in DB_NAMES:
        db_path = os.path.join(args.data_dir, name)
        if not os.path.exists(db_path):
            logging.warning("no existe, se omite: %s", db_path)
            continue
        engine = create_engine(f"sqlite:///{db_path}")
        logging.info("--- %s ---", name)

        # 2. columnas de trazabilidad
        add_traceability_columns(engine, apply)

        # 3. + 5. UPDATE size + risk_usd para approved de esta DB
        acts = migrate(engine, apply, approved_by_db.get(name, []), now)
        for a in acts:
            logging.info(
                "  size %s -> %s | risk_usd %s -> %s | %s | %s (%s)",
                a["old_size"], a["new_size"], a["old_risk_usd"], a["new_risk_usd"],
                a["tier"], a["trade_id"][:8], a["asset"],
            )

        # 4. sello SIN_MATCH
        stamped = stamp_sin_match(engine, apply, now)
        if stamped:
            logging.info("  not_in_export: %d filas (size intacto): %s",
                         len(stamped), ", ".join(s["trade_id"][:8] for s in stamped))

        # 6. reporte GROUP BY
        gb = group_by_report(engine)
        if gb is None:
            logging.info("  GROUP BY: columnas de trazabilidad aun no existen (dry-run).")
        else:
            logging.info("  GROUP BY size_source, size_match_confidence:")
            for row in gb:
                logging.info("    %4d | size_source=%r | size_match_confidence=%r",
                             row.n, row.size_source, row.size_match_confidence)

    if not apply:
        logging.info("DRY-RUN: no se escribio nada. Re-correr con --confirm --i-understand-this-is-production.")
    else:
        logging.info("HECHO. Backups en %s con sufijo .pre_migration_%s",
                     _archives_dir(args.data_dir), ts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
