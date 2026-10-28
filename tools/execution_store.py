"""
tools/execution_store.py — planes y eventos en las DBs de cuenta (spec 003, RF-1, RF-23 a RF-25, RF-49, NFR-1; plan.md
§2.1 a §2.3).

Guarda y lee `order_plan` y `order_event` de cada cuenta, suma entre las cuentas de `REAL_ACCOUNTS` y lleva el registro
de control global. Se completa en T34.
"""
