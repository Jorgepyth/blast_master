"""
tests/test_backup_execution.py — `.data/execution/` en el backup 3-2-1 (spec 003, T57; NFR-1), en el estilo de
`tests/test_backup_candle_bank.py`: un artefacto `execution.tar.gz` con el registro de control y el log del proceso de
fondo, en los tres medios, y un restore que lo descomprime en `<destino>/execution/`. Todo en `tmp_path`.
"""
import io
import json
import os
import tarfile

import pytest

import tools.backup as backup
from tests.test_backup import b2_bucket, fake_usb_dir  # noqa: F401 -- fixtures


@pytest.fixture
def execution_dir(tmp_path, monkeypatch):
    folder = tmp_path / "execution"
    folder.mkdir()
    (folder / "control_log.jsonl").write_text('{"at": "2026-11-05T09:20:00", "kind": "kill_switch"}\n')
    (folder / "worker.log").write_text("4998a838: plan 1000001 sent\n")
    (folder / "worker_4998a838.lock").write_text("")                     # candado de un proceso de fondo
    (folder / ".control_log.jsonl.tmp").write_text("partial")
    (folder / "old").mkdir()
    os.symlink(folder / "worker.log", folder / "link.log")
    monkeypatch.setattr(backup, "EXECUTION_DIR", str(folder))
    monkeypatch.setattr(backup, "DATA_DIR", str(tmp_path / "real_data"))
    return folder


def _members(archive):
    with tarfile.open(archive, "r:gz") as tar:
        return sorted(member.name for member in tar.getmembers())


def test_the_archive_holds_the_control_log_and_the_worker_log(execution_dir, tmp_path):
    archive = tmp_path / "out" / backup.EXECUTION_ARCHIVE
    archive.parent.mkdir()
    assert backup.archive_execution_dir(str(execution_dir), str(archive)) == 2
    assert _members(archive) == ["execution/control_log.jsonl", "execution/worker.log"]


def test_backup_goes_to_local_usb_and_b2_with_the_same_sha(execution_dir, tmp_path, fake_usb_dir, b2_bucket,
                                                         monkeypatch):
    monkeypatch.setattr(backup, "USB_BACKUP_PATH", str(fake_usb_dir))
    staging = tmp_path / "staging"
    staging.mkdir()
    result = backup.backup_execution(str(staging), "2026-11-05", b2_bucket)
    assert result.label == "execution" and result.any_failure is False and result.b2_verified_ok is True
    local, usb = staging / "execution.tar.gz", fake_usb_dir / "2026-11-05" / "execution.tar.gz"
    assert backup.sha256_of_file(str(usb)) == backup.sha256_of_file(str(local)) == result.local_sha256
    names = [version.file_name for version, _ in b2_bucket.ls(latest_only=True, recursive=True)]
    assert names == ["execution/2026-11-05.tar.gz"]


def test_without_the_folder_there_is_no_artifact(tmp_path, monkeypatch, b2_bucket):
    monkeypatch.setattr(backup, "EXECUTION_DIR", str(tmp_path / "missing"))
    assert backup.backup_execution(str(tmp_path), "2026-11-05", b2_bucket) is None


def test_main_backup_lists_the_new_artifact(execution_dir, tmp_path, fake_usb_dir, b2_bucket, monkeypatch):
    sessions = tmp_path / "flight_sessions.json"
    sessions.write_text(json.dumps({}))
    for name, value in (("FLIGHT_SESSIONS_FILE", sessions), ("BACKUP_STAGING_ROOT", tmp_path / "bk"),
                        ("LOG_DIR", tmp_path / "logs"), ("USB_BACKUP_PATH", fake_usb_dir),
                        ("CANDLE_BANK_DIR", tmp_path / "no_bank")):
        monkeypatch.setattr(backup, name, str(value))
    monkeypatch.setattr(backup, "load_active_accounts", lambda: [])
    monkeypatch.setattr(backup, "acquire_backup_lock", lambda: None)
    monkeypatch.setattr(backup, "release_backup_lock", lambda: None)
    monkeypatch.setattr(backup, "get_b2_bucket", lambda: b2_bucket)
    labels = []
    monkeypatch.setattr(backup, "print_summary", lambda results, log_path: labels.extend(r.label for r in results))
    backup.main_backup()
    assert labels == ["flight_sessions.json", "execution"]


def test_restore_from_local_extracts_into_the_target(execution_dir, tmp_path, monkeypatch):
    run = tmp_path / "staging" / "20261105_080000"
    run.mkdir(parents=True)
    backup.archive_execution_dir(str(execution_dir), str(run / backup.EXECUTION_ARCHIVE))
    monkeypatch.setattr(backup, "BACKUP_STAGING_ROOT", str(tmp_path / "staging"))
    target = tmp_path / "restored"
    (result,) = backup.restore_from_local("20261105_080000", str(target))
    assert result.ok is True and result.row_counts == {"files": 2}
    assert (target / "execution" / "control_log.jsonl").read_text().startswith('{"at": "2026-11-05T09:20:00"')


@pytest.mark.parametrize("evil_name", ["../escaped.jsonl", "execution/../../escaped.log", "/tmp/escaped.log",
                                       "execution/evil.sh", "other/control_log.jsonl", "execution/sub/x.log"])
def test_a_tampered_archive_is_rejected_and_nothing_is_written(tmp_path, evil_name):
    archive = tmp_path / backup.EXECUTION_ARCHIVE
    with tarfile.open(archive, "w:gz") as tar:
        for name in ("execution/control_log.jsonl", evil_name):
            data = b"x\n"
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    target = tmp_path / "restored"
    result = backup.RestoreResult(label=backup.EXECUTION_ARCHIVE, source="local", restored_path=str(archive))
    backup.restore_execution_archive(str(archive), str(target), result)
    assert result.errors and not target.exists()
