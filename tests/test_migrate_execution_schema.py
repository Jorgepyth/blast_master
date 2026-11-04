"""
tests/test_migrate_execution_schema.py — la migración de T73 (spec 003; NFR-1, revisión A2) sobre diarios de prueba en
`tmp_path`, como los reales de hoy (sin las tablas de la spec 003 ni `origin` ni `order_plan_number`). Nunca el
`.data/` real.
"""
import json
import os
import sqlite3

import pytest

from tests.test_database_spec003_schema import _account_db_with_todays_schema
from tools import migrate_execution_schema as mig

ACCOUNTS = {"000": "flight_account_001_xauusd.db", "001": "flight_account_000_us500.db"}


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Dos cuentas reales y una sesión de prueba, todas sin el esquema de la spec 003."""
    root = tmp_path / "data"
    root.mkdir()
    for name in list(ACCOUNTS.values()) + ["flight_account_009_prueba.db"]:
        _account_db_with_todays_schema(root / name)
    (root / "flight_sessions.json").write_text(json.dumps({
        "000": {"name": "XAUUSDT.P", "db_name": "flight_account_001_xauusd.db"},
        "009": {"name": "prueba", "db_name": "flight_account_009_prueba.db"},
        "010": {"name": "borrada", "db_name": "flight_account_010_borrada.db"}}), encoding="utf-8")
    monkeypatch.setattr(mig.ar_cfg, "REAL_ACCOUNTS", ACCOUNTS)
    return root


def files_bytes(root):
    return {p.name: p.read_bytes() for p in root.glob("*.db")}


def test_the_targets_are_the_real_accounts_and_the_sessions(data):
    assert [os.path.basename(f) for f in mig.journal_files(str(data))] == [
        "flight_account_001_xauusd.db", "flight_account_000_us500.db", "flight_account_009_prueba.db"]


def test_without_options_it_only_lists(data, capsys):
    before = files_bytes(data)
    assert mig.main(["--data-dir", str(data)]) == 0
    assert capsys.readouterr().out.count(": pending") == 3
    assert files_bytes(data) == before


def test_the_rehearsal_migrates_copies_and_leaves_the_originals(data, capsys):
    before = files_bytes(data)
    assert mig.main(["--rehearse", "--data-dir", str(data)]) == 0
    out = capsys.readouterr().out
    assert out.count("rehearsal ") == 3 and out.count(": ok") == 3
    assert files_bytes(data) == before
    assert all(mig.is_pending(f) for f in mig.journal_files(str(data)))


def test_apply_needs_the_confirmation(data, capsys):
    before = files_bytes(data)
    assert mig.main(["--apply", "--data-dir", str(data)], read_input=lambda _: "yes") == 1
    assert "Nothing was changed." in capsys.readouterr().out
    assert files_bytes(data) == before and not (data / "archives").exists()


def test_apply_backs_up_migrates_and_verifies(data, capsys):
    counts = {f: mig.table_counts(f) for f in mig.journal_files(str(data))}
    assert mig.main(["--apply", "--data-dir", str(data)], read_input=lambda _: "APPLY") == 0
    assert capsys.readouterr().out.count("migrated ") == 3
    backups = sorted(p.name for p in (data / "archives").iterdir())
    assert len(backups) == 3 and all(".pre_spec003_" in b for b in backups)
    for path, before in counts.items():
        assert not mig.is_pending(path) and mig.verify(path, before).ok
        origins = sqlite3.connect(path).execute("SELECT origin FROM tactical_audit").fetchall()
        assert origins == [("manual",)]
    backup = data / "archives" / next(b for b in backups if b.startswith("flight_account_001_xauusd.db"))
    assert mig.is_pending(str(backup))                          # el respaldo es la DB de antes
    assert mig.main(["--apply", "--data-dir", str(data)], read_input=lambda _: "APPLY") == 0   # ya migradas
    assert capsys.readouterr().out.count("already migrated") == 3
    assert len(list((data / "archives").iterdir())) == 3


def test_verify_reports_lost_rows(data):
    path = str(data / "flight_account_001_xauusd.db")
    before = mig.table_counts(path)
    mig.migrate(path)
    assert mig.verify(path, before).ok
    sqlite3.connect(path).execute("DELETE FROM tactical_audit").connection.commit()
    assert mig.verify(path, before).problems == ["tactical_audit: 1 rows before, 0 after"]


def test_it_refuses_the_repo_data_inside_the_tests():
    with pytest.raises(mig.MigrationError, match="inside the tests"):
        mig.main(["--data-dir", os.path.join(mig.ROOT_DIR, ".data")])
