#!/usr/bin/env python
"""Backfill puntual -- corrige `size` de las 9 filas SIN_MATCH de tactical_audit
(cuenta 001, XAUUSD) confirmadas manualmente por George como 0.01 lotes.

Contexto: `tools/apply_historical_size_migration.py` (2026-09-03) dejo estas 9
filas con `size=1` a proposito porque su posicion real no aparecia en el export
MT5 usado como fuente (`size_source='not_in_export'`, ver SIN_MATCH_TRADE_IDS en
ese script). George confirmo que las 9 fueron 0.01 lotes (tamano estandar de la
cuenta), sin necesidad de otra fuente.

Los campos monetarios (`risk_usd`, `notional_size`, `capital_at_risk`,
`pnl_and_cost`) NO se recalculan: se verifico con
`core/math_engine.calculate_algebraic_metrics` que ya coinciden exactamente con
lo que darian `size=0.01` + `contract_size=100` (XAUUSD VERIFICADO), porque se
calcularon originalmente con la formula pre-Fase-2 (`size=1`, contract_size
implicito en 1) y 1x1 == 0.01x100. Este script SOLO toca `size` +
trazabilidad (`size_source`, `size_migrated_at`); `size_match_confidence` queda
NULL, igual que las 16 filas existentes con `size_source='manual_correction'`.

Uso:
    python tools/backfill_sin_match_size_manual.py             # dry-run
    python tools/backfill_sin_match_size_manual.py --confirm   # escribe
"""
import argparse
import datetime as _dt
import os
import sqlite3
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

DB_REL = os.path.join(".data", "flight_account_001_xauusd.db")
ARCHIVES_DIR = os.path.join(ROOT_DIR, ".data", "archives")

# Mismos 9 trade_id que SIN_MATCH_TRADE_IDS en apply_historical_size_migration.py.
TARGET_IDS = [
    "2834cbeb-b65f-4cad-97ca-1807e3193b23",
    "0a68d499-0175-4048-acc4-8412edbb51c4",
    "22acd14d-4e98-48e5-b6e5-41628f214d3d",
    "67b3f403-64d5-458c-832d-c00f77b1c09a",
    "9fb17739-cb19-4771-836a-d3b6b28591bb",
    "7b6e9c10-50a6-4503-9044-04223b7a658b",
    "42a48654-51d8-467a-81e1-1e5a230380df",
    "695b2b4b-fbc0-461e-a108-01576bad312e",
    "45c7ffc0-4523-48e5-a542-b6dce424532f",
]

NEW_SIZE = 0.01
NEW_SIZE_SOURCE = "manual_correction"

WATCH_COLS = ("size", "size_source", "size_match_confidence", "size_migrated_at",
              "risk_usd", "notional_size", "capital_at_risk", "pnl_and_cost", "r_multiple")


def _connect(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def _snapshot(con):
    rows = con.execute("SELECT * FROM tactical_audit").fetchall()
    snap = {}
    for r in rows:
        keys = r.keys()
        snap[r["id"]] = {c: (r[c] if c in keys else None) for c in WATCH_COLS}
    return snap


def _print_rows(con, label):
    print(f"\n--- {label} ---")
    for tid in TARGET_IDS:
        r = con.execute(
            "SELECT id, size, size_source, size_match_confidence, size_migrated_at, "
            "risk_usd, notional_size, capital_at_risk, pnl_and_cost "
            "FROM tactical_audit WHERE id = ?", (tid,)).fetchone()
        if r is None:
            print(f"  {tid}  -> NOT FOUND")
            continue
        print(f"  {tid}")
        for k in r.keys():
            if k == "id":
                continue
            print(f"      {k:20} = {r[k]!r}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm", action="store_true",
                    help="aplica los UPDATE (sin esto es dry-run, no escribe nada)")
    ap.add_argument("--data-dir", default=None,
                    help="dir alterno con una copia de la DB (para pruebas)")
    args = ap.parse_args()

    db_path = (os.path.join(args.data_dir, "flight_account_001_xauusd.db")
               if args.data_dir else os.path.join(ROOT_DIR, DB_REL))
    if not os.path.isfile(db_path):
        sys.exit(f"[ERROR] no existe la DB: {db_path}")

    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    print(f"DB           : {db_path}")
    print(f"modo         : {'APLICAR (--confirm)' if args.confirm else 'DRY-RUN'}")
    print(f"filas objetivo: {len(TARGET_IDS)}  ({', '.join(t[:8] for t in TARGET_IDS)})")

    con = _connect(db_path)

    # id presente + size_source == 'not_in_export' (blindaje: solo tocar filas SIN_MATCH).
    # Una fila objetivo ausente en esta DB se omite (permite probar con un subconjunto);
    # una fila presente pero ya reclasificada aborta todo -- no se toca nada.
    found_ids = []
    for tid in TARGET_IDS:
        r = con.execute("SELECT id, size_source FROM tactical_audit WHERE id = ?",
                        (tid,)).fetchone()
        if r is None:
            print(f"  (omitido, no existe en esta DB: {tid})")
            continue
        if r["size_source"] != "not_in_export":
            sys.exit(f"[ERROR] {tid} tiene size_source={r['size_source']!r} "
                     f"(esperado 'not_in_export') -- ABORT, fuera de alcance de este backfill")
        found_ids.append(tid)

    snap_before = _snapshot(con)
    _print_rows(con, "ANTES")

    if not args.confirm:
        print("\n[DRY-RUN] UPDATE que se ejecutarian:")
        for tid in found_ids:
            print(f"  UPDATE tactical_audit SET size = {NEW_SIZE}, "
                  f"size_source = '{NEW_SIZE_SOURCE}', size_migrated_at = <now> "
                  f"WHERE id = '{tid}';")
        print("\n[DRY-RUN] nada escrito. Re-ejecutar con --confirm para aplicar.")
        con.close()
        return

    # backup a .data/archives/ -- solo cuando se va a escribir.
    archives_dir = (os.path.join(args.data_dir, "archives")
                    if args.data_dir else ARCHIVES_DIR)
    os.makedirs(archives_dir, exist_ok=True)
    backup_path = os.path.join(archives_dir,
                               f"flight_account_001_xauusd.db.pre_sin_match_size_{ts}")
    con.execute("VACUUM INTO ?", (backup_path,))
    if not os.path.isfile(backup_path):
        sys.exit(f"[ERROR] backup no se creo: {backup_path}")
    _bk = _connect(backup_path)
    _bk_rows = _bk.execute("SELECT COUNT(*) c FROM tactical_audit").fetchone()["c"]
    _bk_has = _bk.execute(
        "SELECT COUNT(*) c FROM tactical_audit WHERE id IN (%s)" %
        ",".join("?" * len(found_ids)), tuple(found_ids)).fetchone()["c"]
    _bk.close()
    if _bk_rows != len(snap_before) or _bk_has != len(found_ids):
        sys.exit(f"[ERROR] backup inconsistente: {_bk_rows} filas / {_bk_has} objetivo")
    print(f"\nbackup       : {backup_path}  ({os.path.getsize(backup_path)} bytes, "
          f"{_bk_rows} filas, {_bk_has}/{len(found_ids)} objetivo presentes) OK")

    now = _dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")
    for tid in found_ids:
        cur = con.execute(
            "UPDATE tactical_audit SET size = ?, size_source = ?, size_migrated_at = ? "
            "WHERE id = ?",
            (NEW_SIZE, NEW_SIZE_SOURCE, now, tid))
        if cur.rowcount != 1:
            con.rollback()
            sys.exit(f"[ERROR] UPDATE de {tid} afecto {cur.rowcount} filas -- rollback")
    con.commit()

    snap_after = _snapshot(con)
    _print_rows(con, "DESPUES")

    # verificacion: SOLO las 9 filas objetivo cambiaron, y solo en size/size_source/size_migrated_at
    print("\n--- verificacion de aislamiento ---")
    changed = {tid: {c: (snap_before[tid][c], snap_after[tid][c])
                     for c in WATCH_COLS if snap_before[tid][c] != snap_after[tid][c]}
               for tid in snap_before
               if snap_before[tid] != snap_after.get(tid)}
    unexpected_rows = set(changed) - set(found_ids)
    if unexpected_rows:
        con.close()
        sys.exit(f"[ERROR] cambiaron filas inesperadas: {unexpected_rows}")
    allowed_cols = {"size", "size_source", "size_migrated_at"}
    for tid, diff in changed.items():
        unexpected_cols = set(diff) - allowed_cols
        if unexpected_cols:
            con.close()
            sys.exit(f"[ERROR] {tid} cambio columnas inesperadas: {unexpected_cols} -> {diff}")
    for tid, diff in changed.items():
        print(f"  {tid}: {diff}")
    total_before, total_after = len(snap_before), len(snap_after)
    print(f"  filas totales: {total_before} -> {total_after} "
          f"({'OK' if total_before == total_after else 'MISMATCH'})")
    print(f"  filas cambiadas: {len(changed)} (esperado {len(found_ids)}) "
          f"-> {'OK' if len(changed) == len(found_ids) else 'MISMATCH'}")
    con.close()
    print("\n[OK] backfill aplicado.")


if __name__ == "__main__":
    main()
