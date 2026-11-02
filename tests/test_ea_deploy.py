"""
tests/test_ea_deploy.py — copia y compilación del programa automático (spec 003, T58; plan T19).

Todo pasa en `tmp_path`: una carpeta de datos de terminal falsa y un compilador falso que escribe el log en UTF-16 como
MetaEditor. Las rutas de Windows se simulan con `W:` delante de la ruta del test, así nada toca `/mnt/c`.
"""
import os
import subprocess

import pytest

from tools import ea_deploy
from tools.ea_deploy import DeployError, deploy, find_terminal_dir, parse_compile_log, win_path, wsl_path

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
METAEDITOR = r"C:\Program Files\MetaTrader 5\MetaEditor64.exe"
OK_LOG = ("C:\\T\\MQL5\\Experts\\BlastMaster\\BlastMasterExecutor.mq5 : information: compiling 'BlastMasterExecutor.mq5'\r\n"
          "Result: 0 errors, 0 warnings, 312 msec elapsed, cpu='X64 Regular'\r\n")
BAD_LOG = ("C:\\T\\MQL5\\Experts\\BlastMaster\\BlastMasterExecutor.mq5(31,4) : error 256: 'Foo' - undeclared identifier\r\n"
           "C:\\T\\MQL5\\Experts\\BlastMaster\\BlastMasterExecutor.mq5(12,9) : warning 43: possible loss of data\r\n"
           "Result: 1 errors, 1 warnings, 140 msec elapsed\r\n")


def to_windows(path):
    return "W:" + path


def to_wsl(path):
    return path[2:] if path.startswith("W:") else wsl_path(path)


def repo(tmp_path, includes=("Channel.mqh",)):
    root = tmp_path / "repo"
    (root / "mt5" / "include" / "BlastMaster").mkdir(parents=True, exist_ok=True)
    (root / "mt5" / "BlastMasterExecutor.mq5").write_text("int OnInit() { return(INIT_SUCCEEDED); }\n")
    for name in includes:
        (root / "mt5" / "include" / "BlastMaster" / name).write_text("// include\n")
    return str(root)


def terminal(tmp_path):
    folder = tmp_path / "Terminal" / "D0E8209F77C8CF37AD8BF550E51FF075"
    (folder / "MQL5" / "Experts").mkdir(parents=True, exist_ok=True)
    return str(folder)


class FakeMetaEditor:
    """Hace de MetaEditor: escribe el log (UTF-16 con marca) y, si no hay errores, el `.ex5`."""

    def __init__(self, log=OK_LOG, ex5=True, fail=None):
        self.log, self.ex5, self.fail, self.calls = log, ex5, fail, []

    def __call__(self, command, **kw):
        self.calls.append((command, kw))
        if self.fail:
            raise self.fail
        source = to_wsl(command[1][len("/compile:"):])
        with open(to_wsl(command[2][len("/log:"):]), "wb") as f:
            f.write(self.log.encode("utf-16"))
        if self.ex5:
            with open(source[:-4] + ".ex5", "wb") as f:
                f.write(b"EX5" * 100)
        return subprocess.CompletedProcess(command, 1)    # MetaEditor no informa bien su código: no se usa


def run_deploy(tmp_path, editor, **kw):
    lines = []
    code = deploy(terminal_dir=terminal(tmp_path), metaeditor_path=METAEDITOR, repo_root=repo(tmp_path), run=editor,
                  to_windows=to_windows, to_wsl=to_wsl, out=lines.append, **kw)
    return code, lines


def test_windows_and_wsl_paths():
    assert win_path("/mnt/c/Users/jcifu/AppData") == r"C:\Users\jcifu\AppData"
    assert wsl_path(METAEDITOR) == "/mnt/c/Program Files/MetaTrader 5/MetaEditor64.exe"
    with pytest.raises(DeployError):
        win_path("/home/jorgecg/x")
    with pytest.raises(DeployError):
        wsl_path("/mnt/c/x")


def test_finds_the_terminal_of_this_metaeditor(tmp_path):
    common = tmp_path / "Terminal" / "Common" / "Files"
    common.mkdir(parents=True)
    for name, origin in (("AAA", r"C:\Program Files\Other MT5"), ("D0E8", "C:\\Program Files\\MetaTrader 5\\")):
        (tmp_path / "Terminal" / name).mkdir()
        (tmp_path / "Terminal" / name / "origin.txt").write_bytes(origin.encode("utf-16"))
    assert find_terminal_dir(str(common), METAEDITOR) == str(tmp_path / "Terminal" / "D0E8")
    with pytest.raises(DeployError, match="0 terminal data folders"):
        find_terminal_dir(str(common), r"D:\MT5\MetaEditor64.exe")


def test_copies_and_compiles_with_zero_errors(tmp_path):
    editor = FakeMetaEditor()
    code, lines = run_deploy(tmp_path, editor)
    data = terminal(tmp_path)
    assert code == 0
    assert os.path.isfile(os.path.join(data, "MQL5", "Experts", "BlastMaster", "BlastMasterExecutor.mq5"))
    assert os.path.isfile(os.path.join(data, "MQL5", "Include", "BlastMaster", "Channel.mqh"))
    ((command, kw),) = editor.calls
    program = os.path.join(data, "MQL5", "Experts", "BlastMaster", "BlastMasterExecutor")
    assert command == ["/mnt/c/Program Files/MetaTrader 5/MetaEditor64.exe", f"/compile:W:{program}.mq5",
                       f"/log:W:{program}.compile.log"]
    assert kw["timeout"] == ea_deploy.COMPILE_TIMEOUT_S
    assert "Result: 0 errors, 0 warnings, 312 msec elapsed, cpu='X64 Regular'" in lines
    assert lines[-2] == "compiled: MQL5/Experts/BlastMaster/BlastMasterExecutor.ex5 (300 bytes)"
    assert "attach it again" in lines[-1]


def test_errors_and_warnings_are_shown_and_fail(tmp_path):
    code, lines = run_deploy(tmp_path, FakeMetaEditor(log=BAD_LOG, ex5=False))
    assert code == 1
    assert any("error 256: 'Foo' - undeclared identifier" in line for line in lines)
    assert any("warning 43: possible loss of data" in line for line in lines)
    assert "Result: 1 errors, 1 warnings, 140 msec elapsed" in lines


def test_an_old_ex5_is_not_a_success(tmp_path):
    data = terminal(tmp_path)
    experts = os.path.join(data, "MQL5", "Experts", "BlastMaster")
    os.makedirs(experts)
    with open(os.path.join(experts, "BlastMasterExecutor.ex5"), "wb") as f:
        f.write(b"old")
    code, lines = run_deploy(tmp_path, FakeMetaEditor(ex5=False))
    assert code == 1 and lines[-1] == "no new BlastMasterExecutor.ex5 after compiling"


@pytest.mark.parametrize("fail", [OSError("exec format error"), subprocess.TimeoutExpired("MetaEditor64.exe", 180)])
def test_a_compiler_that_does_not_run_fails(tmp_path, fail):
    code, lines = run_deploy(tmp_path, FakeMetaEditor(fail=fail))
    assert code == 1 and lines[-1].startswith("the compiler did not run")


def test_dry_run_changes_nothing(tmp_path):
    editor = FakeMetaEditor()
    code, lines = run_deploy(tmp_path, editor, dry_run=True)
    assert code == 0 and editor.calls == []
    assert not os.path.exists(os.path.join(terminal(tmp_path), "MQL5", "Experts", "BlastMaster"))
    assert lines[1] == "would copy mt5/BlastMasterExecutor.mq5 -> MQL5/Experts/BlastMaster/BlastMasterExecutor.mq5"


def test_old_log_format_is_read():
    result = parse_compile_log("foo.mq5 : information: compiling\n0 error(s), 2 warning(s)\n")
    assert (result.errors, result.warnings) == (0, 2)


def test_not_a_terminal_folder(tmp_path):
    with pytest.raises(DeployError, match="no MQL5"):
        deploy(terminal_dir=str(tmp_path), metaeditor_path=METAEDITOR, repo_root=repo(tmp_path))


def test_the_mql5_sources_are_ascii():
    """MetaEditor lee un archivo sin marca de codificación como ANSI: los fuentes van sin tildes."""
    paths = [os.path.join(ROOT, "mt5", "BlastMasterExecutor.mq5")]
    include = os.path.join(ROOT, "mt5", "include", "BlastMaster")
    paths += [os.path.join(include, n) for n in sorted(os.listdir(include))] if os.path.isdir(include) else []
    for path in paths:
        with open(path, "rb") as f:
            data = f.read()
        assert data.isascii(), f"{os.path.relpath(path, ROOT)} has non-ASCII characters"
