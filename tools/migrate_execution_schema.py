"""
tools/migrate_execution_schema.py — agrega el esquema de la spec 003 a las DBs del diario (T73; NFR-1, revisión A2).

Desde R1, `init_db` no toca una DB del diario que ya existe sin las tablas de la spec 003: levanta
`ExecutionSchemaPending`. Este programa es el único camino que las agrega (`init_db(..., migrate_execution_schema=True)`):
las tablas `order_plan`, `order_event` y `shadow_signal` (con los triggers que impiden cambiar o borrar un plan) y las
columnas `tactical_audit.origin` (las filas que ya existen quedan `manual`, INV-7) y `order_plan_number`.

Migra las cuentas de `REAL_ACCOUNTS` y las DBs de las sesiones de `flight_sessions.json` (si no, una sesión de prueba no
se podría cargar con el código nuevo). Tres modos:

- sin opciones: dice qué DB está pendiente, en solo lectura;
- `--rehearse`: copia cada DB pendiente a una carpeta temporal (con la API de copia de SQLite, desde una conexión de
  solo lectura), migra la copia y la verifica; las DBs reales no se tocan;
- `--apply`: por cada DB pendiente, una copia de respaldo (`VACUUM INTO`) en `<data>/archives/`, la migración y la misma
  verificación. Pide escribir `APPLY` antes de empezar. Si una verificación falla, se detiene y dice dónde está el
  respaldo.

La verificación: `PRAGMA integrity_check` da `ok`, `PRAGMA foreign_key_check` no da nada, existen las tres tablas, los
triggers de `order_plan` y las dos columnas, toda fila de `tactical_audit` que ya existía queda `origin = 'manual'`, la
cantidad de filas de cada tabla que ya existía no cambia y la DB ya no está pendiente. Idempotente: una DB ya migrada se
saltea. Dentro de los tests se niega a tocar el `.data/` del repo.
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Mapping, Optional, Sequence

import config.auto_resolution as ar_cfg

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_FILE = "flight_sessions.json"
ARCHIVES = "archives"
NEW_TABLES = ("order_plan", "order_event", "shadow_signal")
NEW_COLUMNS = ("origin", "order_plan_number")
PLAN_TRIGGERS = ("order_plan_no_update", "order_plan_no_delete")
CONFIRMATION = "APPLY"


class MigrationError(RuntimeError):
    pass


def journal_files(data_dir: str, real_accounts: Optional[Mapping[str, str]] = None) -> List[str]:
    """Los archivos de las cuentas reales y de las sesiones de `flight_sessions.json`, sin repetir, que existen."""
    names = list((ar_cfg.REAL_ACCOUNTS if real_accounts is None else real_accounts).values())
    sessions_path = os.path.join(data_dir, SESSIONS_FILE)
    if os.path.exists(sessions_path):
        with open(sessions_path, encoding="utf-8") as f:
            names += [s["db_name"] for s in json.load(f).values() if s.get("db_name")]
    out = []
    for name in names:
        path = os.path.join(data_dir, name)
        if os.path.exists(path) and path not in out:
            out.append(path)
    return out


def _read_only(path: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{os.path.abspath(path)}?mode=ro", uri=True)


def is_pending(path: str) -> bool:
    from tools.database import execution_schema_pending
    return execution_schema_pending(f"sqlite:///{os.path.abspath(path)}")


def table_counts(path: str) -> Dict[str, int]:
    con = _read_only(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE "
                                            "'sqlite_%'")]
        return {t: con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


@dataclass
class Check:
    path: str
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def verify(path: str, before: Mapping[str, int]) -> Check:
    """Lo que tiene que cumplir una DB migrada (docstring del módulo)."""
    check = Check(path)
    con = _read_only(path)
    try:
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            check.problems.append(f"integrity_check: {integrity}")
        broken = con.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            check.problems.append(f"foreign_key_check: {len(broken)} broken references")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        check.problems += [f"missing table {t}" for t in NEW_TABLES if t not in tables]
        triggers = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        check.problems += [f"missing trigger {t}" for t in PLAN_TRIGGERS if t not in triggers]
        if "tactical_audit" in tables:
            columns = {r[1] for r in con.execute("PRAGMA table_info(tactical_audit)")}
            check.problems += [f"missing column tactical_audit.{c}" for c in NEW_COLUMNS if c not in columns]
            if "origin" in columns:
                other = con.execute("SELECT count(*) FROM tactical_audit WHERE origin IS NOT 'manual'").fetchone()[0]
                if other:
                    check.problems.append(f"{other} existing tactical_audit rows are not origin='manual'")
    finally:
        con.close()
    after = table_counts(path)
    for table, rows in before.items():
        if after.get(table) != rows:
            check.problems.append(f"{table}: {rows} rows before, {after.get(table)} after")
    if is_pending(path):
        check.problems.append("still pending")
    return check


def migrate(path: str) -> None:
    from tools.database import init_db
    init_db(f"sqlite:///{os.path.abspath(path)}", migrate_execution_schema=True).dispose()


def copy_consistent(source: str, target: str) -> None:
    """Una copia consistente de la DB, leída en solo lectura (incluye lo que esté en el WAL)."""
    src = _read_only(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def backup(path: str, archives_dir: str, stamp: str) -> str:
    os.makedirs(archives_dir, exist_ok=True)
    target = os.path.join(archives_dir, f"{os.path.basename(path)}.pre_spec003_{stamp}")
    con = _read_only(path)
    try:
        con.execute("VACUUM INTO ?", (target,))
    finally:
        con.close()
    return target


def _guard(data_dir: str) -> None:
    repo_data = os.path.realpath(os.path.join(ROOT_DIR, ".data"))
    real_data = os.path.realpath(ar_cfg.ACCOUNTS_DATA_DIR)
    if os.environ.get("PYTEST_CURRENT_TEST") and os.path.realpath(data_dir) in (repo_data, real_data):
        raise MigrationError(f"refusing to touch {data_dir} inside the tests")


def rehearse(files: Sequence[str], work_dir: str) -> List[Check]:
    """Migra copias de las DBs pendientes en `work_dir` y las verifica. Las originales no se tocan."""
    checks = []
    for path in files:
        if not is_pending(path):
            continue
        copy = os.path.join(work_dir, os.path.basename(path))
        copy_consistent(path, copy)
        before = table_counts(copy)
        migrate(copy)
        checks.append(verify(copy, before))
    return checks


def apply(files: Sequence[str], archives_dir: str, *, stamp: str) -> List[Check]:
    """Respaldo, migración y verificación de cada DB pendiente. Se detiene en la primera que no verifica."""
    checks = []
    for path in files:
        if not is_pending(path):
            continue
        before = table_counts(path)
        saved = backup(path, archives_dir, stamp)
        migrate(path)
        check = verify(path, before)
        checks.append(check)
        if not check.ok:
            raise MigrationError(f"{path} did not verify: {'; '.join(check.problems)}. Backup: {saved}")
    return checks


def main(argv: Optional[Sequence[str]] = None, *, read_input=input) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.migrate_execution_schema")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rehearse", action="store_true", help="migrate copies in a temporary folder and verify them")
    mode.add_argument("--apply", action="store_true", help="back up, migrate and verify the journal databases")
    parser.add_argument("--data-dir", default=ar_cfg.ACCOUNTS_DATA_DIR)
    args = parser.parse_args(argv)
    data_dir = os.path.abspath(args.data_dir)
    _guard(data_dir)
    files = journal_files(data_dir)
    pending = [f for f in files if is_pending(f)]
    for f in files:
        print(f"{os.path.basename(f)}: {'pending' if f in pending else 'already migrated'}")
    if not (args.rehearse or args.apply) or not pending:
        return 0
    if args.rehearse:
        work = tempfile.mkdtemp(prefix="spec003_rehearsal_")
        try:
            checks = rehearse(pending, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        for c in checks:
            print(f"rehearsal {os.path.basename(c.path)}: {'ok' if c.ok else '; '.join(c.problems)}")
        return 0 if all(c.ok for c in checks) else 2
    answer = read_input(f"Migrate {len(pending)} databases in {data_dir} (backup first)? Type {CONFIRMATION}: ")
    if answer.strip() != CONFIRMATION:
        print("Nothing was changed.")
        return 1
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        checks = apply(pending, os.path.join(data_dir, ARCHIVES), stamp=stamp)
    except MigrationError as e:
        print(str(e), file=sys.stderr)
        return 2
    for c in checks:
        print(f"migrated {os.path.basename(c.path)}: ok (backup {os.path.basename(c.path)}.pre_spec003_{stamp})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
