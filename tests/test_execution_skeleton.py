"""
tests/test_execution_skeleton.py — esqueleto de la spec 003 (T1; plan.md §1).

Los módulos nuevos del plan existen y se importan sin efectos laterales. La guarda de `tests/conftest.py` hace fallar
este test si alguno abre algo bajo `.data/` o `/mnt/c/` al importarse.
"""
import importlib

MODULES = (
    "config.execution",
    "core.order_plan",
    "core.execution_rules",
    "core.execution_status",
    "core.execution_results",
    "tools.execution_channel",
    "tools.execution_store",
    "tools.execution_engine",
)


def test_spec003_modules_import():
    for name in MODULES:
        assert importlib.import_module(name).__name__ == name
