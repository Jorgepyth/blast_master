"""
tests/test_broker_write_guard.py — la regla de acceso al broker (spec 003, T56; RF-62, INV-6).

Recorre el código Python del repo (todo menos `tests/` y las carpetas ocultas) y falla si:
1. un archivo fuera de `WRITERS` escribe órdenes para el programa automático (`write_instruction`, o la carpeta
   `instructions` del canal);
2. un archivo fuera de `SENDERS` llama a una función de envío del motor (`plan_on_save`, `confirm_plan`, `send_plan`,
   `send_with_retries`, `retry_rejected`);
3. cualquier archivo usa la API de órdenes de MetaTrader (`order_send`, `order_check`, `OrderSend`, `TRADE_ACTION_*`):
   en este repo, Python solo lee de MetaTrader; las órdenes las coloca el programa en MQL5 (`mt5/`);
4. `MetaTrader5` aparece en `requirements.txt` (INV-6: va en `requirements-windows.txt` o en el script de Windows).
Para cambiar quién puede escribir o enviar hay que cambiar estas listas, a propósito y a la vista en el diff.
"""
import re
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
# tools/ea_scenarios.py escribe órdenes de prueba solo en la carpeta del probador (BlastMaster/tester), nunca en la de
# una cuenta (T62; lo comprueba tests/test_ea_scenarios.py). tools/demo_t76_orders.py escribe solo en la carpeta de la
# cuenta configurada en DEMO_ACCOUNT_LOGIN, solo si el estado en vivo confirma que es una demo, para las 4 pruebas de
# la Etapa 2 (T76) que no se pueden provocar de otro modo (diseño aprobado el 2026-12-01, lo comprueba
# tests/test_demo_t76_orders.py).
WRITERS = {"tools/execution_channel.py", "tools/execution_engine.py", "tools/ea_scenarios.py",
          "tools/demo_t76_orders.py"}
SENDERS = {"tools/execution_engine.py", "tools/execution_worker.py", "cli/main.py"}
WRITES_ORDERS = re.compile(r"\bwrite_instruction\s*\(|['\"]instructions['\"/]|\bINSTRUCTIONS\b")
SENDS_ORDERS = re.compile(r"\b(plan_on_save|confirm_plan|send_plan|send_with_retries|retry_rejected)\s*\(")
MT5_ORDER_API = re.compile(r"\b(order_send|order_check|OrderSend)\s*\(|\bTRADE_ACTION_[A-Z]+")


def violations(root: Path) -> List[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if relative.parts[0] == "tests" or any(part.startswith(".") for part in relative.parts):
            continue
        name = relative.as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        if name not in WRITERS and WRITES_ORDERS.search(text):
            found.append(f"{name}: writes orders for the automatic program")
        if name not in SENDERS and SENDS_ORDERS.search(text):
            found.append(f"{name}: calls an order-sending function")
        if MT5_ORDER_API.search(text):
            found.append(f"{name}: uses the MetaTrader order API")
    requirements = root / "requirements.txt"
    if requirements.exists() and re.search(r"(?im)^\s*metatrader5\b", requirements.read_text(encoding="utf-8")):
        found.append("requirements.txt: MetaTrader5 must not be a dependency of this environment (INV-6)")
    return found


def test_the_repo_follows_the_broker_access_rule():
    assert violations(ROOT) == []


def fake_repo(tmp_path, files):
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_writing_orders_outside_the_channel_and_engine_fails(tmp_path):
    root = fake_repo(tmp_path, {
        "tools/report.py": "channel.write_instruction(plan, written_utc=now, cfg=cfg)\n",
        "tools/sneaky.py": "open(os.path.join(channel_dir, 'instructions', '1.txt'), 'w')\n",
        "tools/execution_engine.py": "ctx.channel.write_instruction(instruction, written_utc=now, cfg=ctx.cfg)\n",
    })
    assert violations(root) == ["tools/report.py: writes orders for the automatic program",
                                "tools/sneaky.py: writes orders for the automatic program"]


def test_sending_outside_the_allowed_modules_fails(tmp_path):
    root = fake_repo(tmp_path, {
        "tools/notion_sync.py": "engine.send_plan(outcome, analysis, ctx)\n",
        "core/analytics_engine.py": "plan_on_save(analysis, ctx)\n",
        "cli/main.py": "engine.confirm_plan(analysis, ctx, anxiety_level=1)\n",
    })
    assert violations(root) == ["core/analytics_engine.py: calls an order-sending function",
                                "tools/notion_sync.py: calls an order-sending function"]


def test_the_metatrader_order_api_fails_anywhere(tmp_path):
    root = fake_repo(tmp_path, {
        "windows_export/export_p2_ohlc.py": "mt5.copy_rates_range(symbol, tf, start, end)\n",     # leer está bien
        "windows_export/buy.py": "mt5.order_send({'action': mt5.TRADE_ACTION_DEAL})\n",
        "tools/execution_engine.py": "request = {'action': TRADE_ACTION_DEAL}\n",
    })
    assert violations(root) == ["tools/execution_engine.py: uses the MetaTrader order API",
                                "windows_export/buy.py: uses the MetaTrader order API"]


def test_metatrader5_in_requirements_fails(tmp_path):
    root = fake_repo(tmp_path, {"requirements.txt": "pandas==2.2.2\nMetaTrader5==5.0.45\n",
                                "requirements-windows.txt": "MetaTrader5==5.0.45\n"})
    assert violations(root) == ["requirements.txt: MetaTrader5 must not be a dependency of this environment (INV-6)"]


def test_tests_and_hidden_folders_are_not_scanned(tmp_path):
    root = fake_repo(tmp_path, {"tests/fakes/fake_ea.py": "os.path.join(root, INSTRUCTIONS)\n",
                                ".claude/worktrees/x/tools/a.py": "send_plan(o, a, c)\n"})
    assert violations(root) == []
