"""
tests/test_execution_schema_guard.py — la guarda del esquema de la spec 003 (revisión A2, R1; NFR-1, T73).

Con el código nuevo, abrir un diario que ya existe no le agrega las tablas de la spec 003: `init_db` falla cerrado y la
DB queda igual, byte por byte. Solo la migración de T73 (`migrate_execution_schema=True`) las agrega. Una DB nueva, una
en memoria y una ya migrada abren como siempre. El CLI sale con el mensaje en vez de migrar, y una Flight Session vieja
no se carga.
"""
import json
import sqlite3
from unittest.mock import patch

import pytest
from click.testing import CliRunner

import cli.main as cli_main
from tests.test_database_spec003_schema import SPEC003_TABLES, _account_db_with_todays_schema
from tools.database import ExecutionSchemaPending, execution_schema_pending, init_db


def _tables(path):
    with sqlite3.connect(path) as con:
        return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def _columns(path, table):
    with sqlite3.connect(path) as con:
        return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def test_an_old_journal_is_left_untouched(tmp_path):
    path = tmp_path / "account.db"
    _account_db_with_todays_schema(path)
    before = path.read_bytes()
    with pytest.raises(ExecutionSchemaPending, match="migrate_execution_schema"):
        init_db(f"sqlite:///{path}")
    assert path.read_bytes() == before
    assert not (tmp_path / "account.db-wal").exists()
    assert not set(SPEC003_TABLES) & _tables(path)
    assert not {"origin", "order_plan_number"} & _columns(path, "tactical_audit")


def test_only_the_migration_adds_the_spec003_schema(tmp_path):
    path = tmp_path / "account.db"
    _account_db_with_todays_schema(path)
    init_db(f"sqlite:///{path}", migrate_execution_schema=True).dispose()
    assert set(SPEC003_TABLES) <= _tables(path)
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT id, origin, order_plan_number FROM tactical_audit").fetchall() == [
            ("x1", "manual", None)]
    init_db(f"sqlite:///{path}").dispose()          # ya migrada: abre como siempre


def test_new_and_in_memory_databases_open(tmp_path):
    path = tmp_path / "new.db"
    init_db(f"sqlite:///{path}").dispose()
    assert set(SPEC003_TABLES) <= _tables(path)
    init_db(f"sqlite:///{path}").dispose()
    init_db("sqlite:///:memory:").dispose()


def test_which_databases_are_pending(tmp_path):
    old = tmp_path / "old.db"
    _account_db_with_todays_schema(old)
    other = tmp_path / "other.db"
    with sqlite3.connect(other) as con:
        con.execute("CREATE TABLE notes (id INTEGER)")              # no es un diario
    migrated = tmp_path / "migrated.db"
    init_db(f"sqlite:///{migrated}").dispose()
    assert execution_schema_pending(f"sqlite:///{old}")
    assert not execution_schema_pending(f"sqlite:///{other}")
    assert not execution_schema_pending(f"sqlite:///{migrated}")
    assert not execution_schema_pending(f"sqlite:///{tmp_path / 'missing.db'}")
    assert not execution_schema_pending("sqlite:///:memory:")
    assert not (tmp_path / "missing.db").exists()


def test_the_cli_stops_with_the_message_instead_of_migrating(monkeypatch):
    def pending():
        raise ExecutionSchemaPending("sqlite:///.data/x.db: ... `python -m tools.migrate_execution_schema` (task T73)")
    monkeypatch.setattr(cli_main, "get_active_engine", pending)
    result = CliRunner().invoke(cli_main.cli, ["orders", "stage"])
    assert result.exit_code == 1
    assert "migrate_execution_schema" in result.output and "Traceback" not in result.output


def test_an_old_flight_session_is_not_loaded(tmp_path, monkeypatch, capsys):
    sessions_file = tmp_path / "flight_sessions.json"
    xau = {"name": "XAUUSDT.P", "db_name": "flight_account_001_xauusd.db", "last_played": "2026-10-31 15:58"}
    sessions_file.write_text(json.dumps({"000": xau}, indent=4))
    monkeypatch.setattr(cli_main, "FLIGHT_SESSIONS_FILE", str(sessions_file))
    monkeypatch.setattr(cli_main, "ACTIVE_SESSION", None)
    monkeypatch.setattr(cli_main, "ACTIVE_ENGINE", None)
    before = sessions_file.read_bytes()
    with patch("cli.main.inquirer.select") as select, patch("builtins.input", return_value=""), \
            patch("tools.database.init_db", side_effect=ExecutionSchemaPending("pending: run T73's migration")):
        select.return_value.execute.side_effect = ["000"]
        cli_main.flow_flight_sessions()
    assert "pending: run T73's migration" in capsys.readouterr().out
    assert cli_main.ACTIVE_SESSION is None and cli_main.ACTIVE_ENGINE is None
    assert sessions_file.read_bytes() == before       # ni siquiera "última vez usada"
