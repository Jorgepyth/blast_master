#!/usr/bin/env python
"""Fase 2f -- backfill puntual de 2 filas de tactical_audit (cuenta 001).

Contexto: el validator de `cli/schemas/audit_tactical.py` persistía
`notional_size` / `capital_at_risk` / `pnl_and_cost` SIN contract_size. En la
cuenta 001 (XAUUSD, contract_size 100) eso dejó exactamente 2 filas del wizard
(`size_source IS NULL`, lote real 0.01) 100x mal:

    894cd7c9-612a-429b-8564-871e6a278ff6  (Long, cerró en el stop)
    bd5723b7-40b7-40b5-a760-d83f8f1d58ba  (Short, sin closing_price)

Este script NO es genérico: aplica los 2 UPDATE exactos autorizados por George y
verifica -- vía snapshot completo de la tabla antes/despues -- que ninguna otra
fila de `tactical_audit` cambió. Las 26 filas `size=1` y las 10 NO VERIFICADO
pre-Fase-2a quedan explicitamente FUERA de alcance (necesitan su propia decisión
sobre `size`, no una corrección de fórmula).

Uso:
    python tools/backfill_fase2f_notional_capital_pnl.py             # dry-run
    python tools/backfill_fase2f_notional_capital_pnl.py --confirm   # escribe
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

# id -> {campo: valor_correcto}. Valores autorizados por George (Fase 2f).
#   notional_size    = entry_price * size * 100
#   capital_at_risk  = size * |entry_price - stop_loss| * 100
#   pnl_and_cost     = pnl * 100  (cost 0); NULL si no hay closing_price -> no se toca
BACKFILL = {
    "894cd7c9-612a-429b-8564-871e6a278ff6": {
        "notional_size": 4433.919,
        "capital_at_risk": 32.807,
        "pnl_and_cost": -32.807,
    },
    "bd5723b7-40b7-40b5-a760-d83f8f1d58ba": {
        "notional_size": 4363.142,
        "capital_at_risk": 14.648,
        # pnl_and_cost queda NULL (sin closing_price) -- no se incluye
    },
}

WATCH_COLS = ("notional_size", "capital_at_risk", "pnl_and_cost", "risk_usd",
              "size", "size_source", "entry_price", "stop_loss", "closing_price")


def _connect(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def _snapshot(con):
    """Todas las filas de tactical_audit -> {id: {col: val, ...}} sobre WATCH_COLS."""
    rows = con.execute("SELECT * FROM tactical_audit").fetchall()
    snap = {}
    for r in rows:
        keys = r.keys()
        snap[r["id"]] = {c: (r[c] if c in keys else None) for c in WATCH_COLS}
    return snap


def _print_rows(con, label):
    print(f"\n--- {label} ---")
    for tid in BACKFILL:
        r = con.execute(
            "SELECT id, size, size_source, entry_price, stop_loss, closing_price, "
            "notional_size, capital_at_risk, risk_usd, pnl_and_cost, trade_decision, "
            "updated_at FROM tactical_audit WHERE id = ?", (tid,)).fetchone()
        if r is None:
            print(f"  {tid}  -> NOT FOUND")
            continue
        print(f"  {tid}")
        for k in r.keys():
            if k == "id":
                continue
            print(f"      {k:16} = {r[k]!r}")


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
    print(f"filas objetivo: {len(BACKFILL)}  ({', '.join(BACKFILL)})")

    con = _connect(db_path)

    # id existencia + size_source IS NULL (blindaje: nunca tocar filas migradas)
    for tid, fields in BACKFILL.items():
        r = con.execute("SELECT id, size_source FROM tactical_audit WHERE id = ?",
                        (tid,)).fetchone()
        if r is None:
            sys.exit(f"[ERROR] fila no encontrada: {tid}")
        if r["size_source"] is not None:
            sys.exit(f"[ERROR] {tid} tiene size_source={r['size_source']!r} "
                     f"(fila migrada por Track B) -- ABORT, fuera de alcance de Fase 2f")

    snap_before = _snapshot(con)
    _print_rows(con, "ANTES")

    if not args.confirm:
        print("\n[DRY-RUN] UPDATE que se ejecutarían:")
        for tid, fields in BACKFILL.items():
            sets = ", ".join(f"{k} = {v}" for k, v in fields.items())
            print(f"  UPDATE tactical_audit SET {sets} WHERE id = '{tid}';")
        print("\n[DRY-RUN] nada escrito. Re-ejecutar con --confirm para aplicar.")
        con.close()
        return

    # backup a .data/archives/ -- solo cuando se va a escribir.
    # VACUUM INTO (patrón Track B / migrate_tactical_audit_1n): snapshot consistente
    # de un solo archivo que INCLUYE el contenido del WAL (la DB está en journal_mode
    # WAL; un `cp` del solo .db perdería filas no-checkpointeadas).
    archives_dir = (os.path.join(args.data_dir, "archives")
                    if args.data_dir else ARCHIVES_DIR)
    os.makedirs(archives_dir, exist_ok=True)
    backup_path = os.path.join(archives_dir,
                               f"flight_account_001_xauusd.db.pre_fase2f_{ts}")
    con.execute("VACUUM INTO ?", (backup_path,))
    if not os.path.isfile(backup_path):
        sys.exit(f"[ERROR] backup no se creó: {backup_path}")
    _bk = _connect(backup_path)
    _bk_rows = _bk.execute("SELECT COUNT(*) c FROM tactical_audit").fetchone()["c"]
    _bk_has = _bk.execute(
        "SELECT COUNT(*) c FROM tactical_audit WHERE id IN (%s)" %
        ",".join("?" * len(BACKFILL)), tuple(BACKFILL)).fetchone()["c"]
    _bk.close()
    if _bk_rows != len(snap_before) or _bk_has != len(BACKFILL):
        sys.exit(f"[ERROR] backup inconsistente: {_bk_rows} filas / {_bk_has} objetivo")
    print(f"\nbackup       : {backup_path}  ({os.path.getsize(backup_path)} bytes, "
          f"{_bk_rows} filas, {_bk_has}/{len(BACKFILL)} objetivo presentes) OK")

    for tid, fields in BACKFILL.items():
        sets = ", ".join(f"{k} = ?" for k in fields)
        params = list(fields.values()) + [tid]
        cur = con.execute(f"UPDATE tactical_audit SET {sets} WHERE id = ?", params)
        if cur.rowcount != 1:
            con.rollback()
            sys.exit(f"[ERROR] UPDATE de {tid} afectó {cur.rowcount} filas -- rollback")
    con.commit()

    snap_after = _snapshot(con)
    _print_rows(con, "DESPUÉS")

    # verificación: SOLO las 2 filas objetivo cambiaron, y exactamente en los campos previstos
    print("\n--- verificación de aislamiento ---")
    changed = {tid: {c: (snap_before[tid][c], snap_after[tid][c])
                     for c in WATCH_COLS if snap_before[tid][c] != snap_after[tid][c]}
               for tid in snap_before
               if snap_before[tid] != snap_after.get(tid)}
    unexpected = set(changed) - set(BACKFILL)
    if unexpected:
        con.close()
        sys.exit(f"[ERROR] cambiaron filas inesperadas: {unexpected}")
    if not changed:
        print("  (sin cambios -- las 2 filas ya tenían los valores objetivo; re-run no-op)")
    for tid, diff in changed.items():
        print(f"  {tid}: {diff}")
    total_before, total_after = len(snap_before), len(snap_after)
    print(f"  filas totales: {total_before} -> {total_after} "
          f"({'OK' if total_before == total_after else 'MISMATCH'})")
    print(f"  filas cambiadas: {len(changed)} (esperado {len(BACKFILL)}) "
          f"-> {'OK' if len(changed) == len(BACKFILL) else 'MISMATCH'}")
    con.close()
    print("\n[OK] backfill aplicado.")


if __name__ == "__main__":
    main()
