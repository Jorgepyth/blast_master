#!/usr/bin/env python3
"""
match_historical_trades.py -- DRY-RUN, SOLO LECTURA (Track B, Paso 1).

Cruza cada fila EXECUTED de tactical_audit contra la seccion "Positions" del
reporte de historial MT5 real, para proponer el `size` (volumen real en lotes)
con el que backfillear. NO escribe en ninguna DB. Emite un unico CSV que George
revisa a mano (Paso 2) antes de que el Paso 3 aplique nada.

"EXECUTED" -- mapeo explicito
----------------------------
No existe un LifecycleState "EXECUTED" en este repo. La definicion canonica de
"trade ejecutado" es la de core/analytics_engine.py:filter_executed_trades:
    order_filled == 1   (senal unica de "se lleno la orden", ver CLAUDE.md)
Por defecto este script usa esa. `--universe order_filled_and_r_multiple` agrega
`AND r_multiple IS NOT NULL` (el gate exacto de los KPIs). El reporte del stop
imprime el conteo por asset para AMBAS definiciones.

Algoritmo por fila
------------------
1. asset -> symbol MT5 via config.contract_specs.SYMBOL_ALIASES.
2. Filtrar Positions a ese symbol (segmentador reusado de
   tools/derive_contract_multiplier.py -- las 4 secciones NO se parsean como
   tabla unica).
3. Ventana de tiempo: open_time del candidato en
   [entry_time - Xd, entry_time + Yd]  (--window-days-before / --window-days-after).
   Ancha a proposito: tactical_audit.entry_time se auto-deriva de la fecha del
   analisis + HH:MM tipeado, y puede desviarse dias del fill real.
4. Tolerancia de precio: |entry_price - open_price| <= tol, donde tol =
   --price-tolerance-abs si se pasa, si no entry_price * --price-tolerance-pct.
   El script imprime la distribucion de |diff| entre las filas con 1 solo
   candidato para elegir el valor con evidencia.
5. Direccion implicita (NO bloqueante): buy si tp > entry > sl; sell si
   tp < entry < sl; en otro caso unknown. Se compara con el `type` del candidato
   y se marca discrepancia_direccion -- no descarta el match.
6. Clasificacion: SIN_MATCH (0) / CANDIDATO_UNICO (1) / AMBIGUO (2+).
7. CSV: una fila por candidato (AMBIGUO -> varias); SIN_MATCH -> una fila con
   las columnas de candidato vacias.

Uso:
    python tools/match_historical_trades.py            # las 3 DBs reales, dry-run
    python tools/match_historical_trades.py --price-tolerance-abs 1.0
"""
import argparse
import csv
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from dotenv import load_dotenv
load_dotenv(dotenv_path=os.path.join(ROOT_DIR, ".env"))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from tools.database import TacticalAudit, UnifiedDepartment
from tools.derive_contract_multiplier import read_rows, segment_sections
from config.contract_specs import SYMBOL_ALIASES

PROD_DBS = [
    os.path.join(ROOT_DIR, ".data", "flight_account_001_xauusd.db"),
    os.path.join(ROOT_DIR, ".data", "flight_account_002_btcusdtp.db"),
    os.path.join(ROOT_DIR, ".data", "flight_account_003_us100.db"),
]
DEFAULT_REPORT = os.path.join(ROOT_DIR, "tools", "migration_data", "ReportHistory-87050257.xlsx")
DEFAULT_OUT = os.path.join(ROOT_DIR, "tools", "migration_data", "candidatos_size.csv")

CSV_FIELDS = [
    "trade_id", "asset", "audit_timestamp", "audit_entry_price",
    "candidato_open_time", "candidato_open_price", "candidato_volume",
    "diff_precio", "delta_horas", "riesgo_borde_ventana", "recomendado", "extra_confianza",
    "tier", "discrepancia_direccion",
    # extras utiles para la revision manual y el Paso 3
    "candidato_position_id", "candidato_type", "audit_direction", "db_file", "approved",
]

# Un candidato cuyo open_time cae a menos de esto de cualquiera de los dos bordes
# de la ventana temporal es sospechoso de ser coincidencia de precio, no el fill real.
BORDE_RIESGO_HORAS = 6.0

# Banda del offset sistematico de timezone (ver Paso 1: los CANDIDATO_UNICO reales
# caen en ~+9h). Un candidato AMBIGUO dentro de esta banda se marca recomendado=True
# -- AYUDA VISUAL para la revision de George; NO autoaprueba nada.
RECOMENDADO_DELTA_MIN = 8.5
RECOMENDADO_DELTA_MAX = 9.3

# Segunda senal visible: diff_precio == 0 (match de precio exacto tras redondear a
# la misma precision que la columna diff_precio -- absorbe el ruido de float de las
# celdas de precio del xlsx, ej '4644.2700000000004', NO una diferencia real).
# Verificado en Paso 1: entre las 7 AMBIGUO, 6 tienen exactamente 1 candidato con
# diff==0 y ninguno con discrepancia_direccion; los 6 candidato_position_id son
# distintos entre si. La 7a (9b0f4eef) no tiene ninguno -> se resuelve por
# discrepancia_direccion + recomendado, no por esta regla.
def _es_exacto(diff):
    return _q(diff) == "0"


def _dec(x):
    try:
        return Decimal(str(x).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None


def _q(d, places=5):
    """Decimal legible para el CSV: quita ruido de float, sin notacion cientifica."""
    if d is None:
        return ""
    q = d.quantize(Decimal(10) ** -places)
    s = format(q, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _parse_mt5_dt(s):
    for fmt in ("%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M"):
        try:
            return datetime.strptime(s.strip(), fmt)
        except (ValueError, AttributeError):
            continue
    return None


def load_positions(report_path):
    """-> list[dict] con open_time/close_time(datetime), symbol, type, volume,
    open_price, close_price, sl, tp, position_id, profit (seccion Positions).

    OJO: la seccion Positions repite 'Time' y 'Price' (apertura, cierre). El 1er
    'Time'/'Price' es apertura; el 2do, cierre."""
    sections = segment_sections(read_rows(report_path))
    if "Positions" not in sections:
        raise SystemExit("ERROR: el reporte no tiene seccion 'Positions'.")
    sec = sections["Positions"]
    inv = {}
    for col, name in sorted(sec["header"].items()):
        inv.setdefault((name or "").strip(), []).append(col)
    cTime, cPos = inv["Time"][0], inv["Position"][0]
    cSym, cTyp, cVol = inv["Symbol"][0], inv["Type"][0], inv["Volume"][0]
    cOpen = inv["Price"][0]
    cCloseTime = inv["Time"][1] if len(inv.get("Time", [])) > 1 else None
    cClose = inv["Price"][1] if len(inv.get("Price", [])) > 1 else None
    cSL = inv["S / L"][0] if "S / L" in inv else None
    cTP = inv["T / P"][0] if "T / P" in inv else None
    cProfit = inv["Profit"][0] if "Profit" in inv else None

    out = []
    for r in sec["rows"]:
        out.append({
            "open_time": _parse_mt5_dt(r.get(cTime)),
            "close_time": _parse_mt5_dt(r.get(cCloseTime)) if cCloseTime else None,
            "position_id": (r.get(cPos) or "").strip(),
            "symbol": (r.get(cSym) or "").strip(),
            "type": (r.get(cTyp) or "").strip().lower(),
            "volume": _dec(r.get(cVol)),
            "open_price": _dec(r.get(cOpen)),
            "close_price": _dec(r.get(cClose)) if cClose else None,
            "sl": _dec(r.get(cSL)) if cSL else None,
            "tp": _dec(r.get(cTP)) if cTP else None,
            "profit": _dec(r.get(cProfit)) if cProfit else None,
        })
    return out


def audit_direction(entry, sl, tp):
    if None in (entry, sl, tp):
        return "unknown"
    if tp > entry > sl:
        return "buy"
    if tp < entry < sl:
        return "sell"
    return "unknown"


def cand_direction(mt5_type):
    if mt5_type.startswith("buy"):
        return "buy"
    if mt5_type.startswith("sell"):
        return "sell"
    return "unknown"


def load_audit_rows(db_path, universe):
    """-> list[dict] de filas tactical_audit EXECUTED con su asset."""
    engine = create_engine(f"sqlite:///{db_path}")
    rows = []
    with Session(engine) as s:
        q = (
            select(TacticalAudit, UnifiedDepartment.asset)
            .join(UnifiedDepartment, TacticalAudit.trade_id == UnifiedDepartment.id)
            .where(TacticalAudit.order_filled == True)  # noqa: E712
        )
        for ta, asset in s.execute(q):
            if universe == "order_filled_and_r_multiple" and ta.r_multiple is None:
                continue
            rows.append({
                "trade_id": ta.id,
                "asset": asset,
                "entry_time": ta.entry_time,
                "entry_price": _dec(ta.entry_price),
                "closing_price": _dec(ta.closing_price),
                "stop_loss": _dec(ta.stop_loss),
                "take_profit": _dec(ta.take_profit),
                "size": _dec(ta.size),
                "r_multiple": ta.r_multiple,
                "db_file": os.path.basename(db_path),
            })
    return rows


def universe_counts(db_path):
    """(order_filled, order_filled AND r_multiple not null) por asset."""
    engine = create_engine(f"sqlite:///{db_path}")
    per = {}
    with Session(engine) as s:
        q = (
            select(UnifiedDepartment.asset, TacticalAudit.r_multiple)
            .join(UnifiedDepartment, TacticalAudit.trade_id == UnifiedDepartment.id)
            .where(TacticalAudit.order_filled == True)  # noqa: E712
        )
        for asset, rm in s.execute(q):
            a, b = per.get(asset, (0, 0))
            per[asset] = (a + 1, b + (1 if rm is not None else 0))
    return per


def match_row(audit, positions, win_before, win_after, tol_abs, tol_pct):
    """-> (symbol, cands, tol, lo, hi). cands ordenados por |diff| ascendente."""
    symbol = SYMBOL_ALIASES.get(audit["asset"], audit["asset"])
    et = audit["entry_time"]
    ep = audit["entry_price"]
    if et is None or ep is None:
        return symbol, [], None, None, None
    tol = tol_abs if tol_abs is not None else (ep * tol_pct)
    lo, hi = et - timedelta(days=win_before), et + timedelta(days=win_after)
    cands = []
    for p in positions:
        if p["symbol"] != symbol or p["open_time"] is None or p["open_price"] is None:
            continue
        if not (lo <= p["open_time"] <= hi):
            continue
        diff = abs(ep - p["open_price"])
        if diff <= tol:
            cands.append((diff, p))
    cands.sort(key=lambda t: t[0])
    return symbol, cands, tol, lo, hi


def designate_candidate(cands, audit):
    """Cual candidato considera 'el resuelto' para una fila (misma logica que las
    columnas del CSV): -> (motivo, (diff, p)) o (motivo, None).
      - 1 candidato           -> ('unico', c)
      - varios, uno exacto    -> ('precio_exacto', c)   (diff_precio == 0)
      - varios, uno en banda  -> ('recomendado', c)     (delta_horas en [8.5, 9.3])
      - varios, ninguno claro -> ('sin_resolver', None)
      - 0 candidatos          -> ('sin_match', None)
    """
    if not cands:
        return "sin_match", None
    if len(cands) == 1:
        return "unico", cands[0]
    exact = [c for c in cands if _es_exacto(c[0])]
    if len(exact) == 1:
        return "precio_exacto", exact[0]
    et = audit["entry_time"]
    band = [
        c for c in cands
        if et is not None and c[1]["open_time"] is not None
        and RECOMENDADO_DELTA_MIN <= (c[1]["open_time"] - et).total_seconds() / 3600.0 <= RECOMENDADO_DELTA_MAX
    ]
    if len(band) == 1:
        return "recomendado", band[0]
    return "sin_resolver", None


def verify_closing_prices(report, dbs, universe, win_before, win_after, tol_abs, tol_pct, closing_tol_pct):
    """Cross-check de solo lectura: para cada fila con candidato resuelto, compara
    tactical_audit.closing_price contra el close_price real de la posicion MT5
    matcheada. -> (filas_ok, filas_flag, filas_sin_resolver) como listas de dicts.
    NO escribe nada."""
    positions = load_positions(report)
    ok, flag, unresolved = [], [], []
    for db in dbs:
        if not os.path.exists(db):
            continue
        for audit in load_audit_rows(db, universe):
            _sym, cands, _tol, _lo, _hi = match_row(
                audit, positions, win_before, win_after, tol_abs, tol_pct)
            motivo, chosen = designate_candidate(cands, audit)
            if chosen is None:
                if motivo == "sin_resolver":
                    unresolved.append({"trade_id": audit["trade_id"], "motivo": motivo,
                                       "n_cands": len(cands)})
                continue
            _diff, p = chosen
            ta_close = audit["closing_price"]
            mt5_close = p["close_price"]
            rec = {
                "trade_id": audit["trade_id"], "asset": audit["asset"],
                "db_file": audit["db_file"], "motivo": motivo,
                "candidato_position_id": p["position_id"],
                "ta_closing_price": ta_close, "mt5_close_price": mt5_close,
            }
            if ta_close in (None, 0) or mt5_close in (None, 0):
                rec["rel_diff"] = None
                flag.append({**rec, "razon": "closing_price ausente/cero en un lado"})
                continue
            rel = abs(ta_close - mt5_close) / abs(ta_close)
            rec["rel_diff"] = rel
            (ok if rel <= closing_tol_pct else flag).append(rec)
    return ok, flag, unresolved


def validate_reviewed_csv(path):
    """Valida candidatos_size_reviewed.csv ANTES de que el Paso 3 escriba nada.

    RECHAZA ruidosamente (SystemExit) si:
      - falta la columna 'approved' o el CSV esta vacio,
      - un trade_id tiene mas de una fila approved=TRUE ("el ultimo que gane" prohibido),
      - una fila approved=TRUE no tiene candidato (sin position_id ni open_time/price),
      - un MISMO candidato_position_id (o, si falta, la tupla open_time+open_price)
        aparece approved=TRUE en mas de un trade_id  <- caso 4-vs-4.

    Devuelve el set de trade_ids aprobados si todo esta OK.
    """
    truthy = {"true", "1", "yes", "si", "x", "y"}
    if not os.path.exists(path):
        raise SystemExit(f"[RECHAZADO] no existe: {path}")
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise SystemExit(f"[RECHAZADO] {path}: CSV vacio.")
    if "approved" not in rows[0]:
        raise SystemExit(f"[RECHAZADO] {path}: falta la columna 'approved'.")

    approved = []
    approved_by_id = {}
    for i, r in enumerate(rows, start=2):  # +2: header + 1-indexado
        if (r.get("approved") or "").strip().lower() in truthy:
            approved.append((i, r))
            approved_by_id.setdefault(r["trade_id"], []).append(i)

    dupes = {tid: lns for tid, lns in approved_by_id.items() if len(lns) > 1}
    if dupes:
        detail = "; ".join(f"{tid} (lineas {lns})" for tid, lns in dupes.items())
        raise SystemExit(
            f"[RECHAZADO] {path}: {len(dupes)} trade_id(s) con MAS DE UNA fila "
            f"approved=TRUE -> ambiguedad sin resolver. El Paso 3 NO corre. {detail}"
        )
    if not approved_by_id:
        raise SystemExit(f"[RECHAZADO] {path}: 0 filas approved=TRUE, nada que migrar.")

    # -- fila approved sin candidato --
    sin_cand = [
        i for i, r in approved
        if not (r.get("candidato_position_id") or "").strip()
        and not ((r.get("candidato_open_time") or "").strip() and (r.get("candidato_open_price") or "").strip())
    ]
    if sin_cand:
        raise SystemExit(
            f"[RECHAZADO] {path}: {len(sin_cand)} fila(s) approved=TRUE sin candidato "
            f"(ni position_id ni open_time/price) -> nada que migrar en esa fila. "
            f"Lineas {sin_cand}."
        )

    # -- un mismo candidato reclamado por 2+ trade_id (caso 4-vs-4) --
    cand_to_trades = {}
    for i, r in approved:
        pid = (r.get("candidato_position_id") or "").strip()
        key = pid if pid else ((r.get("candidato_open_time") or "").strip(),
                               (r.get("candidato_open_price") or "").strip())
        cand_to_trades.setdefault(key, {}).setdefault(r["trade_id"], []).append(i)
    cand_dupes = {k: v for k, v in cand_to_trades.items() if len(v) > 1}
    if cand_dupes:
        detail = "; ".join(
            f"candidato {k!r} reclamado por {list(v)} (lineas "
            f"{[ln for lns in v.values() for ln in lns]})"
            for k, v in cand_dupes.items()
        )
        raise SystemExit(
            f"[RECHAZADO] {path}: {len(cand_dupes)} candidato(s) MT5 reclamados por "
            f"mas de un trade_id -> un mismo fill no puede migrar dos filas. "
            f"El Paso 3 NO corre. {detail}"
        )

    print(f"[OK] {path}: {len(approved_by_id)} trade_id(s) aprobados, "
          f"0 duplicados de trade_id, 0 candidatos MT5 compartidos.")
    return set(approved_by_id)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", default=DEFAULT_REPORT)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--db", action="append", help="DB(s) a leer (default: las 3 reales)")
    ap.add_argument("--universe", choices=["order_filled", "order_filled_and_r_multiple"],
                    default="order_filled")
    ap.add_argument("--window-days-before", type=float, default=3.0)
    ap.add_argument("--window-days-after", type=float, default=10.0)
    ap.add_argument("--price-tolerance-abs", type=Decimal, default=None)
    ap.add_argument("--price-tolerance-pct", type=Decimal, default=Decimal("0.001"),
                    help="fraccion de entry_price si no se pasa --price-tolerance-abs (default 0.001 = 0.1%%)")
    ap.add_argument("--validate-reviewed", metavar="CSV",
                    help="Solo valida un candidatos_size_reviewed.csv (rechaza duplicados approved=TRUE) y sale.")
    ap.add_argument("--verify-closing", action="store_true",
                    help="Solo lectura: para cada fila con candidato resuelto, compara "
                         "tactical_audit.closing_price vs el close_price real del candidato MT5.")
    ap.add_argument("--closing-tolerance-pct", type=Decimal, default=Decimal("0.005"),
                    help="tolerancia relativa para --verify-closing (default 0.005 = 0.5%%)")
    args = ap.parse_args(argv)

    if args.validate_reviewed:
        validate_reviewed_csv(args.validate_reviewed)
        return 0

    if args.verify_closing:
        dbs = args.db or PROD_DBS
        ok, flag, unresolved = verify_closing_prices(
            args.report, dbs, args.universe,
            args.window_days_before, args.window_days_after,
            args.price_tolerance_abs, args.price_tolerance_pct, args.closing_tolerance_pct,
        )
        print(f"VERIFY-CLOSING (solo lectura) -- tolerancia relativa {args.closing_tolerance_pct}\n")
        print(f"{'trade_id':10s} {'asset':10s} {'motivo':14s} {'pos_id':12s} "
              f"{'ta_close':>12s} {'mt5_close':>12s} {'rel_diff':>10s}")
        for r in sorted(ok + flag, key=lambda x: (x["asset"], str(x["trade_id"]))):
            rd = "n/a" if r["rel_diff"] is None else f"{float(r['rel_diff']):.2e}"
            mark = "" if r in ok else "   <-- FLAG"
            print(f"{r['trade_id'][:8]:10s} {r['asset']:10s} {r['motivo']:14s} "
                  f"{r['candidato_position_id']:12s} {_q(r['ta_closing_price']):>12s} "
                  f"{_q(r['mt5_close_price']):>12s} {rd:>10s}{mark}")
        print(f"\nOK: {len(ok)}   FLAG: {len(flag)}   sin_resolver: {len(unresolved)}")
        for u in unresolved:
            print(f"  sin_resolver: {u['trade_id'][:8]} ({u['n_cands']} candidatos)")
        if flag:
            print("\n[DETENERSE] Hay filas FLAG -> no proceder a Paso 3 con esas hasta resolver.")
            return 1
        print("\n[OK] Las filas con candidato resuelto coinciden en closing_price dentro de tolerancia.")
        return 0

    dbs = args.db or PROD_DBS
    positions = load_positions(args.report)
    print(f"Reporte: {os.path.relpath(args.report, ROOT_DIR)}  ({len(positions)} filas Positions)")
    print(f"Universo EXECUTED: {args.universe}")
    print(f"Ventana: [entry_time - {args.window_days_before}d, entry_time + {args.window_days_after}d]")
    tol_desc = (f"abs {args.price_tolerance_abs}" if args.price_tolerance_abs is not None
                else f"{args.price_tolerance_pct} * entry_price")
    print(f"Tolerancia de precio: {tol_desc}\n")

    # -- conteos de universo por asset (ambas definiciones) --
    print("Universo por asset (order_filled  |  order_filled AND r_multiple):")
    grand_of, grand_ofrm = 0, 0
    for db in dbs:
        if not os.path.exists(db):
            print(f"  [aviso] no existe: {db}")
            continue
        for asset, (of, ofrm) in sorted(universe_counts(db).items()):
            print(f"  {os.path.basename(db):32s} {asset:12s} {of:3d}  |  {ofrm:3d}")
            grand_of += of
            grand_ofrm += ofrm
    print(f"  {'TOTAL':32s} {'':12s} {grand_of:3d}  |  {grand_ofrm:3d}\n")

    # -- matching --
    all_out = []
    tiers = {"SIN_MATCH": 0, "CANDIDATO_UNICO": 0, "AMBIGUO": 0}
    per_asset_tier = {}
    unique_diffs = []
    unique_deltas = []
    dir_discrepancias = 0
    borde_riesgo_n = 0

    for db in dbs:
        if not os.path.exists(db):
            continue
        for audit in load_audit_rows(db, args.universe):
            symbol, cands, tol, lo, hi = match_row(
                audit, positions, args.window_days_before, args.window_days_after,
                args.price_tolerance_abs, args.price_tolerance_pct,
            )
            adir = audit_direction(audit["entry_price"], audit["stop_loss"], audit["take_profit"])
            if not cands:
                tier = "SIN_MATCH"
            elif len(cands) == 1:
                tier = "CANDIDATO_UNICO"
                unique_diffs.append(cands[0][0])
                _dh = (cands[0][1]["open_time"] - audit["entry_time"]).total_seconds() / 3600.0
                unique_deltas.append(_dh)
            else:
                tier = "AMBIGUO"
            tiers[tier] += 1
            per_asset_tier.setdefault(audit["asset"], {"SIN_MATCH": 0, "CANDIDATO_UNICO": 0, "AMBIGUO": 0})
            per_asset_tier[audit["asset"]][tier] += 1

            base = {
                "trade_id": audit["trade_id"],
                "asset": audit["asset"],
                "audit_timestamp": audit["entry_time"].isoformat() if audit["entry_time"] else "",
                "audit_entry_price": _q(audit["entry_price"]),
                "tier": tier,
                "audit_direction": adir,
                "db_file": os.path.basename(db),
                "approved": "",
            }
            if not cands:
                all_out.append({**base, "candidato_open_time": "", "candidato_open_price": "",
                                "candidato_volume": "", "diff_precio": "", "delta_horas": "",
                                "riesgo_borde_ventana": "", "recomendado": "", "extra_confianza": "",
                                "discrepancia_direccion": "", "candidato_position_id": "",
                                "candidato_type": ""})
            else:
                for diff, p in cands:
                    cdir = cand_direction(p["type"])
                    disc = (adir != "unknown" and cdir != "unknown" and adir != cdir)
                    if disc:
                        dir_discrepancias += 1
                    delta_h = (p["open_time"] - audit["entry_time"]).total_seconds() / 3600.0
                    h_to_lo = (p["open_time"] - lo).total_seconds() / 3600.0
                    h_to_hi = (hi - p["open_time"]).total_seconds() / 3600.0
                    borde = min(h_to_lo, h_to_hi) < BORDE_RIESGO_HORAS
                    if borde:
                        borde_riesgo_n += 1
                    # ayuda visual: solo para AMBIGUO, no autoaprueba
                    if tier == "AMBIGUO":
                        recomendado = RECOMENDADO_DELTA_MIN <= delta_h <= RECOMENDADO_DELTA_MAX
                    else:
                        recomendado = ""
                    all_out.append({**base,
                                    "candidato_open_time": p["open_time"].isoformat() if p["open_time"] else "",
                                    "candidato_open_price": _q(p["open_price"]),
                                    "candidato_volume": _q(p["volume"], 2),
                                    "diff_precio": _q(diff),
                                    "delta_horas": f"{delta_h:.1f}",
                                    "riesgo_borde_ventana": borde,
                                    "recomendado": recomendado,
                                    "extra_confianza": _es_exacto(diff),
                                    "discrepancia_direccion": disc,
                                    "candidato_position_id": p["position_id"],
                                    "candidato_type": p["type"]})

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        w.writeheader()
        w.writerows(all_out)

    # -- reporte --
    print("Clasificacion (por fila tactical_audit):")
    for t in ("SIN_MATCH", "CANDIDATO_UNICO", "AMBIGUO"):
        print(f"  {t:16s} {tiers[t]}")
    print("\nPor asset:")
    for asset, d in sorted(per_asset_tier.items()):
        print(f"  {asset:12s} SIN_MATCH={d['SIN_MATCH']}  CANDIDATO_UNICO={d['CANDIDATO_UNICO']}  AMBIGUO={d['AMBIGUO']}")
    print(f"\nFilas de CSV con discrepancia_direccion=True: {dir_discrepancias}")
    print(f"Filas de CSV con riesgo_borde_ventana=True (candidato a < {BORDE_RIESGO_HORAS}h "
          f"de un borde de la ventana): {borde_riesgo_n}")

    if unique_diffs:
        ud = sorted(unique_diffs)
        n = len(ud)
        print("\n|diff_precio| entre los CANDIDATO_UNICO (ayuda para elegir tolerancia):")
        print(f"  n={n}  min={_q(ud[0])}  mediana={_q(ud[n // 2])}  max={_q(ud[-1])}")
        print("  todos:", ", ".join(_q(d) for d in ud))

    if unique_deltas:
        vd = sorted(unique_deltas)
        n = len(vd)
        print("\ndelta_horas (candidato_open_time - audit.entry_time) entre los CANDIDATO_UNICO:")
        print(f"  n={n}  min={vd[0]:.1f}  p25={vd[n // 4]:.1f}  mediana={vd[n // 2]:.1f}  "
              f"p75={vd[3 * n // 4]:.1f}  max={vd[-1]:.1f}")
        print("  Un cluster estrecho lejos de 0 = offset sistematico (timezone), "
              "senal fuerte de que son los trades reales y no coincidencia de precio.")

    print(f"\nCSV -> {os.path.relpath(args.out, ROOT_DIR)}  ({len(all_out)} filas)")
    print("DRY-RUN: no se escribio ninguna DB. George revisa el CSV (Paso 2).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
