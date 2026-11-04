# Golden master del programa automático (2026-11-04)

Spec 003, T67 (RF-61). Generado por `python -m tools.golden_master --compare`. Sin ids de análisis: el detalle está en `Common/Files/BlastMaster/tester/golden_comparison.csv`, fuera del repo.

| Activo | match | touch_within_spread | candle_without_direction | not_placed | rejected | after_the_test | difference | no_tester_result |
|---|---|---|---|---|---|---|---|---|
| BTCUSD | 18 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| US500 | 16 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| USTEC | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| XAUUSD | 41 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |

**Veredicto:** pasa (0 casos sin explicar o sin resultado del probador).

Casos que no son `match`, por activo y motivo (sin ids, fechas ni dirección: son datos del diario):

- BTCUSD: 1 after_the_test (saved after the end of the test)
- US500: 1 after_the_test (saved after the end of the test)
- XAUUSD: 1 not_placed (level_already_touched)
