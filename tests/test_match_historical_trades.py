"""
Track B Paso 1 -- tests del matcher de tools/match_historical_trades.py.

El segmentador de secciones ya esta cubierto por tests/test_pnl_calculator.py
(se reusa el mismo `segment_sections`). Aca se prueba la logica de matching pura
(sin DB): clasificacion SIN_MATCH / CANDIDATO_UNICO / AMBIGUO, ventana de tiempo,
tolerancia de precio y la deteccion (no bloqueante) de discrepancia de direccion.
"""
from datetime import datetime
from decimal import Decimal

import pytest

from tools.match_historical_trades import (
    _es_exacto,
    audit_direction,
    cand_direction,
    designate_candidate,
    match_row,
    validate_reviewed_csv,
)


def _pos(open_time, symbol, typ, volume, open_price):
    return {
        "open_time": datetime.fromisoformat(open_time),
        "position_id": "P" + open_time.replace(":", "").replace("-", "").replace("T", ""),
        "symbol": symbol,
        "type": typ,
        "volume": Decimal(str(volume)),
        "open_price": Decimal(str(open_price)),
        "sl": None,
        "tp": None,
    }


def _audit(entry_time, asset, entry_price, sl, tp):
    return {
        "trade_id": "t-" + entry_time,
        "asset": asset,
        "entry_time": datetime.fromisoformat(entry_time),
        "entry_price": Decimal(str(entry_price)),
        "stop_loss": Decimal(str(sl)),
        "take_profit": Decimal(str(tp)),
        "size": Decimal("1"),
        "r_multiple": Decimal("1.0"),
    }


POSITIONS = [
    _pos("2026-08-24T03:12:50", "XAUUSD", "buy", "0.01", "4640.28"),
    _pos("2026-08-24T21:08:59", "XAUUSD", "buy", "0.01", "4626.88"),
    _pos("2026-08-31T15:48:40", "BTCUSD", "sell", "0.01", "77769.33"),
    _pos("2026-09-01T17:51:58", "USTEC", "sell", "0.03", "29188.91"),
]

TOL_PCT = Decimal("0.001")


def _match(audit, **kw):
    kw.setdefault("win_before", 3.0)
    kw.setdefault("win_after", 10.0)
    kw.setdefault("tol_abs", None)
    kw.setdefault("tol_pct", TOL_PCT)
    return match_row(audit, POSITIONS, kw["win_before"], kw["win_after"], kw["tol_abs"], kw["tol_pct"])


def test_candidato_unico_via_alias():
    # US100 -> USTEC ; entry casi exacto ; una sola Position de ese symbol
    audit = _audit("2026-09-01T08:51:00", "US100", "29188.9", "29320.8", "28902.5")
    symbol, cands, tol, lo, hi = _match(audit)
    assert symbol == "USTEC"
    assert len(cands) == 1
    diff, p = cands[0]
    assert p["volume"] == Decimal("0.03")
    assert diff < Decimal("0.02")
    assert lo < p["open_time"] < hi


def test_sin_match_out_of_price_tolerance():
    # BTCUSDT.P pero a un precio que ninguna Position BTCUSD toca dentro de 0.1%
    audit = _audit("2026-08-31T07:00:00", "BTCUSDT.P", "70000", "69000", "72000")
    symbol, cands, *_ = _match(audit)
    assert symbol == "BTCUSD"
    assert cands == []


def test_sin_match_out_of_time_window():
    audit = _audit("2026-01-01T00:00:00", "XAUUSDT.P", "4640.28", "4600", "4700")
    _, cands, *_ = _match(audit)
    assert cands == []


def test_ambiguo_two_candidates_sorted_by_diff():
    # entry entre las dos Positions XAUUSD (4640.28 y 4626.88); tol ancha -> 2 candidatos
    audit = _audit("2026-08-25T12:00:00", "XAUUSDT.P", "4633.0", "4610", "4680")
    symbol, cands, tol, lo, hi = match_row(audit, POSITIONS, 5.0, 10.0, Decimal("20"), TOL_PCT)
    assert symbol == "XAUUSD"
    assert len(cands) == 2
    # ordenado por |diff| ascendente
    assert cands[0][0] <= cands[1][0]


def test_designate_candidate_rules():
    et = datetime.fromisoformat("2026-08-25T00:00:00")
    audit = {"entry_time": et}

    def cand(diff, dh):
        return (Decimal(str(diff)),
                {"open_time": et + __import__("datetime").timedelta(hours=dh),
                 "open_price": Decimal("1"), "position_id": f"P{diff}_{dh}"})

    assert designate_candidate([], audit)[0] == "sin_match"
    assert designate_candidate([cand(3, 5)], audit)[0] == "unico"
    # dos candidatos, uno exacto -> precio_exacto
    m, c = designate_candidate([cand(0, -15), cand(4, 9)], audit)
    assert m == "precio_exacto" and c[0] == Decimal("0")
    # dos candidatos, ninguno exacto, uno en banda +9h -> recomendado
    m, c = designate_candidate([cand(2.3, 154), cand(2.58, 9.0)], audit)
    assert m == "recomendado"
    # dos candidatos, ninguno exacto ni en banda -> sin_resolver
    assert designate_candidate([cand(2, 40), cand(3, -30)], audit)[0] == "sin_resolver"


def test_es_exacto_absorbs_xlsx_float_noise():
    # el xlsx guarda precios como '4644.2700000000004'; |diff| ~4e-13 debe contar como exacto
    assert _es_exacto(Decimal("0")) is True
    assert _es_exacto(Decimal("4E-13")) is True
    assert _es_exacto(Decimal("0.000004")) is True
    # una diferencia real de fraccion de centavo NO es exacta
    assert _es_exacto(Decimal("0.01")) is False
    assert _es_exacto(Decimal("1.21")) is False


def test_direction_helpers():
    assert audit_direction(Decimal("100"), Decimal("90"), Decimal("120")) == "buy"
    assert audit_direction(Decimal("100"), Decimal("110"), Decimal("80")) == "sell"
    assert audit_direction(Decimal("100"), Decimal("120"), Decimal("130")) == "unknown"
    assert cand_direction("buy limit") == "buy"
    assert cand_direction("sell stop") == "sell"
    assert cand_direction("balance") == "unknown"


def test_direction_discrepancy_is_non_blocking():
    # audit implica buy (tp>entry>sl) pero la unica Position en rango es sell:
    # sigue siendo un candidato (no se descarta), el caller marca la discrepancia.
    audit = _audit("2026-08-31T12:00:00", "BTCUSDT.P", "77769.33", "80000", "75000")
    assert audit_direction(audit["entry_price"], audit["stop_loss"], audit["take_profit"]) == "sell"
    audit_buy = _audit("2026-08-31T12:00:00", "BTCUSDT.P", "77769.33", "75000", "80000")
    _, cands, *_ = _match(audit_buy)
    assert len(cands) == 1
    assert cand_direction(cands[0][1]["type"]) == "sell"
    assert audit_direction(audit_buy["entry_price"], audit_buy["stop_loss"], audit_buy["take_profit"]) == "buy"


# --------------------------------------------------------------------------- #
# validate_reviewed_csv -- rechazos ruidosos antes del Paso 3 (Item 2)
# --------------------------------------------------------------------------- #
_HEADER = ("trade_id,candidato_open_time,candidato_open_price,candidato_volume,"
           "candidato_position_id,tier,approved\n")


def _write(tmp_path, body):
    p = tmp_path / "reviewed.csv"
    p.write_text(_HEADER + body, encoding="utf-8")
    return str(p)


def test_validate_reviewed_ok(tmp_path):
    path = _write(tmp_path,
                  "t1,2026-08-24T03:12:50,4640.28,0.01,P100,AMBIGUO,TRUE\n"
                  "t1,2026-08-24T18:57:55,4644.27,0.01,P101,AMBIGUO,FALSE\n"
                  "t2,2026-09-01T17:51:58,29188.91,0.03,P200,CANDIDATO_UNICO,true\n")
    assert validate_reviewed_csv(path) == {"t1", "t2"}


def test_validate_reviewed_rejects_double_approved(tmp_path):
    path = _write(tmp_path,
                  "t1,a,1,0.01,P1,AMBIGUO,TRUE\n"
                  "t1,b,2,0.02,P2,AMBIGUO,TRUE\n")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(path)
    assert "MAS DE UNA fila" in str(exc.value)
    assert "t1" in str(exc.value)


def test_validate_reviewed_rejects_zero_approved(tmp_path):
    path = _write(tmp_path, "t1,a,1,0.01,P1,AMBIGUO,FALSE\nt2,b,2,0.02,P2,CANDIDATO_UNICO,\n")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(path)
    assert "0 filas approved" in str(exc.value)


def test_validate_reviewed_rejects_missing_column(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("trade_id,tier\nt1,AMBIGUO\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(str(p))
    assert "approved" in str(exc.value)


def test_validate_reviewed_rejects_approved_without_candidate(tmp_path):
    path = _write(tmp_path, "t1,,,,,SIN_MATCH,TRUE\n")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(path)
    assert "sin candidato" in str(exc.value)


def test_validate_reviewed_rejects_shared_mt5_position_4_vs_4(tmp_path):
    # 2 filas tactical_audit distintas aprueban el MISMO candidato_position_id.
    path = _write(tmp_path,
                  "t_a,2026-08-24T03:12:50,4640.28,0.01,POS_X,AMBIGUO,TRUE\n"
                  "t_a,2026-08-24T21:08:59,4626.88,0.01,POS_Y,AMBIGUO,FALSE\n"
                  "t_b,2026-08-24T03:12:50,4640.28,0.01,POS_X,AMBIGUO,TRUE\n"
                  "t_b,2026-08-24T18:57:55,4644.27,0.01,POS_Z,AMBIGUO,FALSE\n")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(path)
    msg = str(exc.value)
    assert "mas de un trade_id" in msg
    assert "POS_X" in msg


def test_validate_reviewed_shared_position_fallback_tuple(tmp_path):
    # sin position_id -> el chequeo cae a (open_time, open_price)
    path = _write(tmp_path,
                  "t_a,2026-08-24T03:12:50,4640.28,0.01,,AMBIGUO,TRUE\n"
                  "t_b,2026-08-24T03:12:50,4640.28,0.01,,AMBIGUO,TRUE\n")
    with pytest.raises(SystemExit) as exc:
        validate_reviewed_csv(path)
    assert "mas de un trade_id" in str(exc.value)
