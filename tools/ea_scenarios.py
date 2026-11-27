"""
tools/ea_scenarios.py — órdenes de prueba para el programa automático en el probador de estrategias (spec 003, T62 en
adelante; plan.md §2.6, §6).

Escribe solo en `Common/Files/BlastMaster/tester/`, la carpeta que usa el programa dentro del probador: nunca en la de
una cuenta (`BlastMaster/<número>/`), así una orden de prueba no puede llegar a la demo. Antes de escribir vacía las
órdenes, las marcas de procesadas, los eventos y la bandera de esa carpeta, para leer después solo lo de esta corrida.

En el probador el tiempo es el del servidor simulado (`TimeGMT()` es igual a la hora del servidor), así que las horas
de estas órdenes van en hora del servidor, escritas como si fueran UTC. Las ventanas son anchas (un día) para que la
prueba no dependa del segundo exacto en que el programa las lee.

`python -m tools.ea_scenarios t62 --start 2026-10-28T01:00 --price 4043 --login <cuenta> [--kill-switch]`:
- sin `--kill-switch`, cuatro órdenes de compra de XAUUSD: una válida (999000001), una vencida (999000002), una ya
  procesada (999000003) y una de otra cuenta (999000004);
- con `--kill-switch`, la bandera del apagado de emergencia y una orden válida (999000005).
`python -m tools.ea_scenarios t63 --start ... --price ... --login <cuenta>`: una sola orden válida (999000011), la que el
programa coloca. Con la entrada `InpTesterNoProtection` del programa apagada, las dos mitades quedan con stop y
objetivo; encendida, quedan sin ellos y el programa las cierra a los 10 s con `protection_failed`.
`python -m tools.ea_scenarios t64 --start ... --price ... --login <cuenta>`: una orden válida (999000021) con el primer
objetivo a 0.10 del precio, para que la mitad A se cierre enseguida. Con la entrada `InpTesterBreakevenDelayS` del
programa en 0, el stop de la mitad B pasa a la entrada (`sl_to_entry`); con una espera, el precio ya volvió debajo de la
entrada y la mitad B se cierra (`breakeven_missed`).
`python -m tools.ea_scenarios t65 --start ... --price ... --login <cuenta>`: una orden válida (999000031) con el stop a
6.25 del precio, para la mitad B sola (entrada `InpTesterOnlyHalfB` encendida): el stop pasa a la entrada cuando el
precio llega a una unidad de ganancia, también si eso pasa con el programa caído (`InpTesterDownFrom`,
`InpTesterDownMinutes`).
`python -m tools.ea_scenarios t66 --start ... --price ... --login <cuenta> [--breakeven-missed]`: sin la opción, cuatro
órdenes para los eventos de T66 (con la entrada `InpTesterRejectPlan` del programa en 999000041): 999000041 rechazada
por el broker (volumen de más), 999000042 compra con el primer objetivo a 0.10 (primer objetivo, stop de B a la
entrada y stop), 999000043 venta con los dos objetivos junto al precio (primer objetivo y objetivo final) y 999000044
venta con el stop a 0.70 (stop de las dos). El rechazo va primero: después, tres análisis con posiciones llegarían al
máximo de exposición. Con `--breakeven-missed`, solo la compra 999000042, para correrla con la espera de T64.
`python -m tools.ea_scenarios t76d --start ... --price ... --login <cuenta>`: dos planes del mismo análisis (999000051 y
999000052): el programa coloca el primero y deja el segundo `already_processed` (T76d). Para T76c, la orden de `t64` con
la entrada `InpKillSwitch` del programa encendida y sin bandera: queda `kill_switch`.
`python -m tools.ea_scenarios results` muestra los eventos que dejó el programa en esa carpeta.
"""
import argparse
import os
import shutil
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional, Sequence

from config.execution import CHANNEL_ROOT
from tools.execution_channel import EVENTS, FileChannel, Instruction, instruction_fields

TESTER_FOLDER = "tester"
TEST_ACCOUNT_KEY = 999                 # números de plan de prueba: 999000001, ... (ninguna cuenta del diario)
OTHER_ACCOUNT = "12345678"
_CLEARED = ("instructions", "processing", EVENTS, "requests", "responses")


def tester_channel(common_files_dir: str) -> FileChannel:
    """El canal de la carpeta del probador. Nunca otra."""
    root = os.path.join(common_files_dir, CHANNEL_ROOT, TESTER_FOLDER)
    if os.path.basename(os.path.normpath(root)) != TESTER_FOLDER:
        raise ValueError(f"{root} is not the tester folder")
    return FileChannel(root)


def clear(channel: FileChannel) -> None:
    for name in _CLEARED:
        shutil.rmtree(os.path.join(channel.root, name), ignore_errors=True)
    channel.set_kill_switch(False, at_utc=datetime.now(timezone.utc), by="ea_scenarios")


def _order(plan: int, start: datetime, price: Decimal, login: str) -> Instruction:
    """Una compra de XAUUSD de 0.01 por mitad, con niveles lejos del precio: stop 40 abajo (riesgo 80 USD con un
    depósito de prueba de 10 000), validación 100 arriba."""
    return Instruction(
        plan_number=TEST_ACCOUNT_KEY * 1_000_000 + plan, trade_id=f"tester-t62-{plan}", account_login=login,
        symbol="XAUUSD", side="buy", volume_half=Decimal("0.01"), stop=price - 40, tp_a=price + 40,
        tp_b=price + 100, level_validation=price + 100, level_invalidation=price - 40,
        anchor_utc=start - timedelta(minutes=1), saved_utc=start - timedelta(minutes=1), risk_pct=Decimal("1.0"),
        balance_used=Decimal("10000.00"), caps_checked_utc=start - timedelta(minutes=1),
        spread_max_price=Decimal("1.0"), spread_max_pct_of_risk=Decimal("10"), max_exposed_analyses=3,
        risk_cap_tolerance=Decimal("0.05"), commission_per_lot=Decimal("0"), contract_size=Decimal("100"),
        volume_min=Decimal("0.01"), volume_step=Decimal("0.01"), protection_timeout_s=10)


def _write(channel: FileChannel, order: Instruction, *, written: datetime, expires: datetime,
           folder: str = "instructions") -> None:
    channel.write_message(f"{folder}/{order.plan_number}",
                          instruction_fields(order, written_utc=written, expires_utc=expires))


def write_t62(common_files_dir: str, *, start: datetime, price: Decimal, login: str,
              kill_switch: bool = False) -> List[str]:
    """Las órdenes de la prueba de T62. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    day = timedelta(days=1)
    written: List[str] = []
    if kill_switch:
        channel.set_kill_switch(True, at_utc=start, by="ea_scenarios")
        _write(channel, _order(5, start, price, login), written=start, expires=start + day)
        return ["kill_switch.flag", "999000005 valid, with the kill switch on"]
    _write(channel, _order(1, start, price, login), written=start, expires=start + day)
    _write(channel, _order(2, start, price, login), written=start - day, expires=start - day + timedelta(seconds=60))
    processed = _order(3, start, price, login)
    _write(channel, processed, written=start, expires=start + day)
    _write(channel, processed, written=start, expires=start + day, folder="processing")
    _write(channel, replace(_order(4, start, price, login), account_login=OTHER_ACCOUNT), written=start,
           expires=start + day)
    written += ["999000001 valid", "999000002 expired", "999000003 already processed", "999000004 other account"]
    return written


def write_t63(common_files_dir: str, *, start: datetime, price: Decimal, login: str) -> List[str]:
    """La orden de la prueba de T63: válida, para que el programa la coloque. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    order = _order(11, start, price, login)
    _write(channel, order, written=start, expires=start + timedelta(days=1))
    return [f"{order.plan_number} valid: {order.side} {order.volume_half} + {order.volume_half}, stop {order.stop}, "
            f"targets {order.tp_a} / {order.tp_b}"]


def write_t64(common_files_dir: str, *, start: datetime, price: Decimal, login: str) -> List[str]:
    """La orden de la prueba de T64: válida, con el objetivo de la mitad A a 0.10 del precio. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    order = replace(_order(21, start, price, login), tp_a=price + Decimal("0.10"))
    _write(channel, order, written=start, expires=start + timedelta(days=1))
    return [f"{order.plan_number} valid: {order.side} {order.volume_half} + {order.volume_half}, stop {order.stop}, "
            f"targets {order.tp_a} / {order.tp_b}"]


def write_t65(common_files_dir: str, *, start: datetime, price: Decimal, login: str) -> List[str]:
    """La orden de la prueba de T65: válida, con el stop a 6.25 del precio. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    order = replace(_order(31, start, price, login), stop=price - Decimal("6.25"))
    _write(channel, order, written=start, expires=start + timedelta(days=1))
    return [f"{order.plan_number} valid: {order.side} {order.volume_half} + {order.volume_half}, stop {order.stop}, "
            f"targets {order.tp_a} / {order.tp_b}"]


def _sell(plan: int, start: datetime, price: Decimal, login: str, *, stop: Decimal, tp_a: Decimal,
          tp_b: Decimal) -> Instruction:
    """Una venta de XAUUSD de 0.01 por mitad: en una venta la validación está abajo y la invalidación arriba."""
    return replace(_order(plan, start, price, login), side="sell", stop=stop, tp_a=tp_a, tp_b=tp_b,
                   level_validation=tp_b, level_invalidation=stop)


def write_t66(common_files_dir: str, *, start: datetime, price: Decimal, login: str,
              breakeven_missed: bool = False) -> List[str]:
    """Las órdenes de la prueba de T66. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    first = replace(_order(42, start, price, login), tp_a=price + Decimal("0.10"))
    orders = [first] if breakeven_missed else [
        _order(41, start, price, login), first,
        _sell(43, start, price, login, stop=price + 40, tp_a=price - Decimal("0.70"), tp_b=price - 1),
        _sell(44, start, price, login, stop=price + Decimal("0.70"), tp_a=price - 4, tp_b=price - 12)]
    for order in orders:
        _write(channel, order, written=start, expires=start + timedelta(days=1))
    return [f"{o.plan_number} valid: {o.side} {o.volume_half} + {o.volume_half}, stop {o.stop}, "
            f"targets {o.tp_a} / {o.tp_b}" for o in orders]


def write_t76d(common_files_dir: str, *, start: datetime, price: Decimal, login: str) -> List[str]:
    """La prueba de T76d: dos planes del mismo análisis (un reintento), los dos válidos. El primero se coloca; el
    segundo, que es el mismo caso, queda `already_processed` aunque su número de plan sea otro. Devuelve qué escribió."""
    channel = tester_channel(common_files_dir)
    clear(channel)
    orders = [replace(_order(plan, start, price, login), trade_id="tester-t76d-same-analysis") for plan in (51, 52)]
    for order in orders:
        _write(channel, order, written=start, expires=start + timedelta(days=1))
    return [f"{o.plan_number} valid: {o.side} {o.volume_half} + {o.volume_half}, same analysis ({o.trade_id})"
            for o in orders]


def results(common_files_dir: str) -> List[str]:
    events = tester_channel(common_files_dir).read_events()
    lines = [f"{e.plan_number} {e.kind} {e.fields.get('reason', '')} {e.fields.get('detail', '')}".rstrip()
             for e in sorted(events.events, key=lambda e: (e.plan_number or 0, e.at_utc))]
    return lines + [f"problem: {p.source}: {p.reason}" for p in events.problems]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.ea_scenarios")
    sub = parser.add_subparsers(dest="command", required=True)
    t62 = sub.add_parser("t62", help="orders for the T62 checks in the strategy tester")
    t62.add_argument("--start", required=True, help="tester server time when the market is open, 2026-10-28T01:00")
    t62.add_argument("--price", required=True, type=Decimal,
                     help="XAUUSD price at that time; the candle bank is in Guatemala time (UTC-6), so server "
                          "01:00 is 16:00 of the day before in the bank while the server runs at UTC+3")
    t62.add_argument("--login", required=True, help="the account number the tester runs with")
    t62.add_argument("--kill-switch", action="store_true")
    for command, text in (("t63", "the order for the T63 placement checks in the strategy tester"),
                          ("t64", "the order for the T64 half B checks in the strategy tester"),
                          ("t65", "the order for the T65 single half and restart checks in the strategy tester"),
                          ("t76d", "two plans of the same analysis for the T76d duplicate check in the strategy tester")):
        one = sub.add_parser(command, help=text)
        for name in ("--start", "--price", "--login"):
            one.add_argument(name, required=True, type=Decimal if name == "--price" else str)
    t66 = sub.add_parser("t66", help="the orders for the T66 event checks in the strategy tester")
    for name in ("--start", "--price", "--login"):
        t66.add_argument(name, required=True, type=Decimal if name == "--price" else str)
    t66.add_argument("--breakeven-missed", action="store_true")
    sub.add_parser("results", help="the events the program left in the tester folder")
    args = parser.parse_args(argv)
    from config.execution import CONFIG
    if not CONFIG.mt5_common_files_dir:
        print("MT5_COMMON_FILES_DIR is not set", file=sys.stderr)
        return 1
    if args.command == "results":
        print("\n".join(results(CONFIG.mt5_common_files_dir)) or "no events yet")
        return 0
    start = datetime.strptime(args.start, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
    if args.command == "t66":
        lines = write_t66(CONFIG.mt5_common_files_dir, start=start, price=args.price, login=args.login,
                          breakeven_missed=args.breakeven_missed)
    elif args.command in ("t63", "t64", "t65", "t76d"):
        write = {"t63": write_t63, "t64": write_t64, "t65": write_t65, "t76d": write_t76d}[args.command]
        lines = write(CONFIG.mt5_common_files_dir, start=start, price=args.price, login=args.login)
    else:
        lines = write_t62(CONFIG.mt5_common_files_dir, start=start, price=args.price, login=args.login,
                          kill_switch=args.kill_switch)
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
