"""
tools/ea_deploy.py — copia el programa automático a MetaTrader y lo compila (spec 003, T58; RF-61 preparación;
plan.md §1, §4.1, T19).

`python -m tools.ea_deploy` copia `mt5/BlastMasterExecutor.mq5` a `MQL5/Experts/BlastMaster/` de la carpeta de datos de
la terminal, y los `mt5/include/BlastMaster/*.mqh` a `MQL5/Include/BlastMaster/`; compila con `MetaEditor64.exe
/compile`, lanzado directo desde WSL (sin `powershell.exe`: así no hay que escapar las rutas dos veces), y muestra los
errores y las advertencias del log del compilador. Sale con 0 si compiló con 0 errores y el `.ex5` es nuevo, 1 si no.
`--dry-run` muestra qué copiaría y qué comando correría, sin tocar nada.

No abre blast_master, no lee ni crea `.data/` y no coloca órdenes: solo copia archivos y compila. Un programa que ya
está en un gráfico **no** se recarga solo con esta compilación (verificado el 2026-11-02: MetaTrader recarga cuando
compila el MetaEditor de la terminal, no con `/compile` desde la línea de comandos): hay que sacarlo del gráfico y
volver a ponerlo, y el script lo recuerda al terminar.

La carpeta de datos de la terminal (`…/MetaQuotes/Terminal/<id>/`, la que tiene `MQL5/`) sale de `--terminal-dir` o de
`MT5_TERMINAL_DATA_DIR`; si no, se busca al lado de `MT5_COMMON_FILES_DIR` la única cuyo `origin.txt` dice la carpeta de
`MetaEditor64.exe`. El log de MetaEditor viene en UTF-16 con marca de codificación; el resultado es la línea
`Result: N errors, M warnings` (o `N error(s), M warning(s)` en versiones viejas). El código del compilador no se usa:
MetaEditor no lo informa de forma confiable.
"""
import argparse
import ntpath
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SOURCE_DIR = "mt5"
PROGRAM = "BlastMasterExecutor"
EXPERTS_SUBDIR = ("MQL5", "Experts", "BlastMaster")
INCLUDE_SUBDIR = ("MQL5", "Include", "BlastMaster")
COMPILE_TIMEOUT_S = 180

_RESULT = re.compile(r"(\d+)\s+errors?(?:\(s\))?\s*,\s*(\d+)\s+warnings?(?:\(s\))?", re.IGNORECASE)
_PROBLEM = re.compile(r":\s*(error|warning)\b", re.IGNORECASE)


class DeployError(RuntimeError):
    """Algo impide copiar o compilar: la carpeta de la terminal, el compilador o los fuentes."""


@dataclass
class CompileResult:
    errors: Optional[int]                   # None: el log no trae la línea del resultado
    warnings: Optional[int]
    problems: List[str] = field(default_factory=list)   # las líneas de errores y advertencias
    summary: Optional[str] = None           # la línea del resultado, tal cual


def win_path(path: str) -> str:
    """`/mnt/c/Users/x` → `C:\\Users\\x`. Solo rutas de una unidad de Windows montada en WSL."""
    match = re.fullmatch(r"/mnt/([a-zA-Z])(/.*)?", path.rstrip("/") or "/")
    if not match:
        raise DeployError(f"{path} is not on a Windows drive (/mnt/<letter>/...)")
    return f"{match.group(1).upper()}:" + (match.group(2) or "/").replace("/", "\\")


def wsl_path(path: str) -> str:
    """`C:\\Program Files\\x.exe` → `/mnt/c/Program Files/x.exe`."""
    match = re.fullmatch(r"([a-zA-Z]):[\\/](.*)", path)
    if not match:
        raise DeployError(f"{path} is not a Windows path (C:\\...)")
    return f"/mnt/{match.group(1).lower()}/" + match.group(2).replace("\\", "/")


def read_text_any(path: str) -> str:
    """Texto de un archivo de MetaTrader: UTF-16 con marca de codificación, o UTF-8 (con marca o sin ella)."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig", errors="replace")


def _same_folder(a: str, b: str) -> bool:
    return ntpath.normcase(ntpath.normpath(a.strip())) == ntpath.normcase(ntpath.normpath(b.strip()))


def find_terminal_dir(common_files_dir: str, metaeditor_path: str) -> str:
    """La carpeta de datos de la terminal instalada donde está `MetaEditor64.exe`, al lado de `Common/Files`."""
    terminals = os.path.dirname(os.path.dirname(common_files_dir.rstrip("/")))
    install = ntpath.dirname(metaeditor_path)
    found, seen = [], []
    for name in sorted(os.listdir(terminals)) if os.path.isdir(terminals) else []:
        origin = os.path.join(terminals, name, "origin.txt")
        if not os.path.isfile(origin):
            continue
        text = read_text_any(origin)
        seen.append(f"{name} ({text.strip()})")
        if _same_folder(text, install):
            found.append(os.path.join(terminals, name))
    if len(found) != 1:
        raise DeployError(f"{len(found)} terminal data folders in {terminals} belong to {install}"
                          f"{': ' + ', '.join(seen) if seen else ''}. Set MT5_TERMINAL_DATA_DIR or --terminal-dir.")
    return found[0]


def sources(repo_root: str = ROOT_DIR) -> List[tuple]:
    """Los fuentes del programa y su destino relativo a la carpeta de datos: `(origen, partes del destino)`."""
    program = os.path.join(repo_root, SOURCE_DIR, f"{PROGRAM}.mq5")
    if not os.path.isfile(program):
        raise DeployError(f"{program} does not exist")
    pairs = [(program, EXPERTS_SUBDIR + (f"{PROGRAM}.mq5",))]
    include = os.path.join(repo_root, SOURCE_DIR, "include", "BlastMaster")
    for name in sorted(os.listdir(include)) if os.path.isdir(include) else []:
        if name.endswith(".mqh"):
            pairs.append((os.path.join(include, name), INCLUDE_SUBDIR + (name,)))
    return pairs


def parse_compile_log(text: str) -> CompileResult:
    result = CompileResult(errors=None, warnings=None)
    for line in text.splitlines():
        line = line.strip()
        match = _RESULT.search(line)
        if match and ("result" in line.lower() or result.summary is None):
            result.errors, result.warnings, result.summary = int(match.group(1)), int(match.group(2)), line
        elif _PROBLEM.search(line):
            result.problems.append(line)
    return result


def deploy(*, terminal_dir: str, metaeditor_path: str, repo_root: str = ROOT_DIR, dry_run: bool = False,
           run: Callable[..., object] = subprocess.run, to_windows: Callable[[str], str] = win_path,
           to_wsl: Callable[[str], str] = wsl_path, out: Callable[[str], None] = print,
           timeout_s: float = COMPILE_TIMEOUT_S) -> int:
    """Copia y compila. Devuelve el código de salida (0 compiló con 0 errores)."""
    if not os.path.isdir(os.path.join(terminal_dir, "MQL5")):
        raise DeployError(f"{terminal_dir} is not a terminal data folder (no MQL5/ inside)")
    pairs = sources(repo_root)
    experts = os.path.join(terminal_dir, *EXPERTS_SUBDIR)
    program = os.path.join(experts, f"{PROGRAM}.mq5")
    log = os.path.join(experts, f"{PROGRAM}.compile.log")
    ex5 = os.path.join(experts, f"{PROGRAM}.ex5")
    command = [to_wsl(metaeditor_path), f"/compile:{to_windows(program)}", f"/log:{to_windows(log)}"]
    out(f"terminal data folder: {terminal_dir}")
    for source, parts in pairs:
        target = os.path.join(terminal_dir, *parts)
        out(f"{'would copy' if dry_run else 'copy'} {os.path.relpath(source, repo_root)} -> {'/'.join(parts)}")
        if not dry_run:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(source, target)          # sin copystat: /mnt/c no acepta los permisos POSIX
    out(f"{'would run' if dry_run else 'compiling with'} {metaeditor_path}")
    if dry_run:
        out("  " + " ".join(command[1:]))
        return 0
    if os.path.exists(log):
        os.remove(log)
    before = os.path.getmtime(ex5) if os.path.exists(ex5) else None   # por la hora del archivo, no por relojes:
    try:                                                              # Windows y WSL pueden estar desfasados
        run(command, timeout=timeout_s, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        out(f"the compiler did not run: {e}")
        return 1
    if not os.path.exists(log):
        out(f"the compiler wrote no log ({log})")
        return 1
    result = parse_compile_log(read_text_any(log))
    for line in result.problems:
        out(f"  {line}")
    out(result.summary or "the compiler log has no result line")
    fresh = os.path.exists(ex5) and (before is None or os.path.getmtime(ex5) != before)
    if result.errors == 0 and fresh:
        out(f"compiled: {'/'.join(EXPERTS_SUBDIR)}/{PROGRAM}.ex5 ({os.path.getsize(ex5)} bytes)")
        out("a copy already on a chart keeps the old version: remove it from the chart and attach it again")
        return 0
    if result.errors == 0:
        out(f"no new {PROGRAM}.ex5 after compiling")
    return 1


def main(argv: Optional[Sequence[str]] = None, *, environ=os.environ) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.ea_deploy",
                                     description="Copy the automatic program to MetaTrader and compile it.")
    parser.add_argument("--terminal-dir", help="terminal data folder (WSL path), the one with MQL5/ inside")
    parser.add_argument("--metaeditor", help="MetaEditor64.exe (Windows path)")
    parser.add_argument("--dry-run", action="store_true", help="show what would be copied and run, change nothing")
    args = parser.parse_args(argv)
    from config.execution import CONFIG
    metaeditor = args.metaeditor or CONFIG.mt5_metaeditor_path
    try:
        terminal_dir = args.terminal_dir or environ.get("MT5_TERMINAL_DATA_DIR")
        if not terminal_dir:
            if not CONFIG.mt5_common_files_dir:
                raise DeployError("set MT5_TERMINAL_DATA_DIR (or --terminal-dir), or MT5_COMMON_FILES_DIR to find it")
            terminal_dir = find_terminal_dir(CONFIG.mt5_common_files_dir, metaeditor)
        return deploy(terminal_dir=terminal_dir, metaeditor_path=metaeditor, dry_run=args.dry_run)
    except DeployError as e:
        print(f"deploy failed: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
