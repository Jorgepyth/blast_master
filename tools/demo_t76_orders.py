"""
tools/demo_t76_orders.py — órdenes a mano, en la cuenta demo, para las 4 pruebas de la Etapa 2 (T76) que no se pueden
provocar con el flujo normal ni con las entradas del probador (spec 003; ver `specs/003-ordenes-mt5/diseno-ordenes-t76.md`,
aprobado por el usuario el 2026-12-01).

Escribe **solo** en la carpeta del canal de la cuenta configurada en `DEMO_ACCOUNT_LOGIN` (nunca en la del probador, que
es de `tools/ea_scenarios.py`), y solo si el estado en vivo del programa confirma que esa cuenta es una demo. No abre
blast_master, no toca ninguna DB y no importa nada de `cli/`.

Cuatro escenarios, cada uno con su número de plan reservado (998000001 a 998000004, fuera del rango de cualquier
cuenta real [000-003] o del probador [999]):
- `duplicate_order` (998000001): mismo `trade_id` que un plan ya colocado; el programa tiene que rechazarlo con
  `already_processed` (RF-27).
- `broker_rejection` (998000002): XAUUSD 0.01 por mitad con el stop del lado que no corresponde a la dirección (en una
  compra, por encima del precio); el broker rechaza las dos mitades (RF-33). No es una orden que blast_master pudiera
  calcular: existe solo para ver cómo se registra un rechazo del broker.
- `single_half` (998000003): XAUUSD 0.01 por mitad, con el stop y `tp_a` correctos y `tp_b` del lado que no
  corresponde; la mitad A entra, la B la rechaza el broker (RF-34). Mismo límite que la anterior.
- `breakeven_missed` (998000004): XAUUSD 0.01 por mitad con el primer objetivo cerca (0.30) y el stop lejos (6); no
  fuerza nada más — depende de que el precio vuelva a pasar la entrada de B mientras el programa está fuera del
  gráfico (ver el aviso que imprime el comando).

Cada comando, sin `--apply`, solo muestra la orden y lo que se espera, sin escribir nada. Con `--apply`, pide escribir
la palabra `APPLY` para confirmar antes de escribir (mismo patrón que `python cli/main.py backfill --apply`).

`python -m tools.demo_t76_orders status`: la cuenta configurada, el estado en vivo y qué posiciones o archivos
sintéticos (998……) hay ahora.
`python -m tools.demo_t76_orders cleanup [--date AAAAMMDD ...]`: archiva las líneas de eventos de los planes 998…… del
archivo de eventos de hoy (o de cada día pedido con `--date`, U8) a `.data/archives/`, con backup previo, para que
`ingest_events` no vuelva a avisar de ellas en cada apertura de blast_master (ver §5 del diseño). No toca ninguna otra
línea. Se niega a correr con el programa de MetaTrader en marcha (su estado de hace menos de `STOPPED_MIN_AGE_S`):
el programa escribe en ese archivo mientras corre, y reescribirlo a la vez podría perder un evento nuevo.
"""
import argparse
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional, Sequence

from config.contract_specs import CONTRACT_SPECS, SYMBOL_ALIASES
from config.execution import (
    BROKER_ACCOUNT, CONFIG, MAGIC_BASE, RESERVED_TEST_PLAN_FIRST, RESERVED_TEST_PLAN_LAST, BrokerAccount,
    ExecutionConfig, magic_for,
)
from tools.execution_channel import (
    EVENTS, FileChannel, Instruction, check_write_allowed, checked_expiry, instruction_fields,
)

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ARCHIVE_DIR = os.path.join(ROOT_DIR, ".data", "archives")
RESERVED_FIRST = RESERVED_TEST_PLAN_FIRST
RESERVED_LAST = RESERVED_TEST_PLAN_LAST
SCENARIOS = ("duplicate_order", "broker_rejection", "single_half", "breakeven_missed")
PLAN_OF = {"duplicate_order": 998_000_001, "broker_rejection": 998_000_002, "single_half": 998_000_003,
          "breakeven_missed": 998_000_004}
APPLY_WORD = "APPLY"
STATUS_MAX_AGE_S = 60
STOPPED_MIN_AGE_S = 60   # el programa escribe su estado cada 10 s: 60 s sin estado es que está detenido


class GuardRefused(RuntimeError):
    """Una de las guardas del §6 del diseño impide escribir esta orden."""


def _spec_for(symbol: str) -> dict:
    return CONTRACT_SPECS.get(SYMBOL_ALIASES.get(symbol, symbol), {})


def channel_for(account: Optional[BrokerAccount] = None) -> FileChannel:
    account = BROKER_ACCOUNT if account is None else account
    if not account.channel_enabled:
        raise GuardRefused("the channel is not configured (MT5_COMMON_FILES_DIR or DEMO_ACCOUNT_LOGIN missing)")
    return FileChannel.for_account(account)


def live_status(channel: FileChannel, *, now: datetime, account: Optional[BrokerAccount] = None):
    """El estado en vivo del programa, con las guardas de cuenta demo y frescura (§6.1, §6.2 del diseño)."""
    account = BROKER_ACCOUNT if account is None else account
    status = channel.read_status()
    if status is None:
        raise GuardRefused("the program has not written any status yet: nothing to check")
    if status.account_login != account.login:
        raise GuardRefused(f"the live account is {status.account_login!r}, not the configured demo "
                           f"{account.login!r}: wrong account open in MetaTrader")
    if status.account_trade_mode != "demo":
        raise GuardRefused(f"the live account's trade mode is {status.account_trade_mode!r}, not demo: refusing to "
                           f"write an order (D24, D26)")
    age = status.age_seconds(now)
    if age is None or age > STATUS_MAX_AGE_S:
        raise GuardRefused(f"the program's status is {age if age is not None else '?'} s old (> {STATUS_MAX_AGE_S}): "
                           f"MetaTrader may not be reporting")
    return status


def symbol_status(status, symbol: str):
    """El estado de un activo, con la guarda de mercado abierto (§6.6 del diseño)."""
    found = status.symbols.get(symbol)
    if found is None:
        raise GuardRefused(f"{symbol} is not in the program's symbol list")
    if not found.trade_open:
        raise GuardRefused(f"{symbol} market is closed right now (trade_open is false)")
    if found.bid is None or found.ask is None:
        raise GuardRefused(f"{symbol} has no live bid/ask yet")
    return found


def no_synthetic_position_open(status, plan_number: int) -> None:
    """Guarda §6.7: no hay ya una posición abierta de este plan reservado."""
    magic_a, magic_b = magic_for(plan_number, "A"), magic_for(plan_number, "B")
    for position in status.positions:
        if position.magic in (magic_a, magic_b):
            raise GuardRefused(f"plan {plan_number} already has an open position (ticket {position.ticket}): "
                               f"close it, or pick a different reserved plan, before writing another one")


def next_free_plan(channel: FileChannel, preferred: int) -> int:
    """El número de plan reservado a usar: `preferred` si ningún archivo lo usó todavía (en `instructions/` o
    `processing/`, los dos nunca se borran), o el siguiente libre. Un plan ya usado una vez queda `already_processed`
    para siempre (`Orders.mqh:67`) — un reintento de la misma prueba necesita un número nuevo."""
    used = set()
    for folder in ("instructions", "processing"):
        path = os.path.join(channel.root, folder)
        if not os.path.isdir(path):
            continue
        for name in os.listdir(path):
            stem = name[:-4] if name.endswith(".txt") else None
            if stem and stem.isdigit() and RESERVED_FIRST <= int(stem) <= RESERVED_LAST:
                used.add(int(stem))
    plan = preferred
    while plan in used:
        plan += 1
    if plan > RESERVED_LAST:
        raise GuardRefused(f"no free reserved plan number left ({RESERVED_FIRST}-{RESERVED_LAST})")
    return plan


def _base_instruction(*, plan_number: int, trade_id: str, symbol: str, side: str, stop: Decimal, tp_a: Decimal,
                      tp_b: Decimal, level_validation: Decimal, level_invalidation: Decimal, anchor_utc: datetime,
                      status, account: BrokerAccount, cfg: ExecutionConfig) -> Instruction:
    spec = _spec_for(symbol)
    tick = symbol_status(status, symbol)
    volume_min = spec.get("min_volume") or Decimal(str(tick.volume_min))
    return Instruction(
        plan_number=plan_number, trade_id=trade_id, account_login=account.login, symbol=symbol, side=side,
        volume_half=volume_min, stop=stop, tp_a=tp_a, tp_b=tp_b, level_validation=level_validation,
        level_invalidation=level_invalidation, anchor_utc=anchor_utc, saved_utc=anchor_utc,
        risk_pct=cfg.risk_pct, balance_used=status.balance or Decimal("0"), caps_checked_utc=anchor_utc,
        spread_max_price=cfg.spread_max_price.get(symbol, Decimal("1000000")),
        spread_max_pct_of_risk=cfg.spread_max_pct_of_risk, max_exposed_analyses=cfg.max_exposed_analyses,
        risk_cap_tolerance=cfg.risk_cap_tolerance, commission_per_lot=cfg.commission_per_lot.get(symbol, Decimal("0")),
        contract_size=spec.get("contract_size", Decimal("1")), volume_step=spec.get("volume_step", volume_min),
        volume_min=volume_min, protection_timeout_s=cfg.protection_timeout_s)


# --- Los cuatro escenarios --------------------------------------------------------------------------------------------

def plan_duplicate_order(status, *, plan_number: int, trade_id: str, symbol: str, side: str, now: datetime,
                         account: BrokerAccount, cfg: ExecutionConfig) -> Instruction:
    """998000001: mismo `trade_id` que un plan real ya colocado; niveles lejos del precio, así solo se juzga la
    duplicación (RF-27), nunca el toque de un nivel."""
    tick = symbol_status(status, symbol)
    entry = tick.ask if side == "buy" else tick.bid
    far = entry * Decimal("0.2")
    stop, target = (entry - far, entry + far) if side == "buy" else (entry + far, entry - far)
    return _base_instruction(plan_number=plan_number, trade_id=trade_id, symbol=symbol, side=side,
                             stop=stop, tp_a=target, tp_b=target, level_validation=target, level_invalidation=stop,
                             anchor_utc=now - timedelta(minutes=1), status=status, account=account, cfg=cfg)


def plan_broker_rejection(status, *, plan_number: int, now: datetime, account: BrokerAccount,
                          cfg: ExecutionConfig) -> Instruction:
    """998000002: XAUUSD, compra, con el stop por encima del precio (el lado que no corresponde a una compra): el
    programa no revisa de qué lado queda el stop, así que la envía, y el broker la rechaza (INVALID_STOPS, RF-33).
    Los niveles de validación/invalidación van lejos, para no disparar `level_already_touched` antes."""
    tick = symbol_status(status, "XAUUSD")
    wrong_stop = tick.ask + 5
    return _base_instruction(plan_number=plan_number, trade_id="demo-t76-broker-rejection",
                             symbol="XAUUSD", side="buy", stop=wrong_stop, tp_a=wrong_stop + 1, tp_b=wrong_stop + 2,
                             level_validation=tick.ask + 200, level_invalidation=tick.ask - 200,
                             anchor_utc=now - timedelta(minutes=1), status=status, account=account, cfg=cfg)


def plan_single_half(status, *, plan_number: int, now: datetime, account: BrokerAccount,
                     cfg: ExecutionConfig) -> Instruction:
    """998000003: XAUUSD, compra, con el stop y el primer objetivo (A) del lado correcto, y el objetivo de B por
    debajo del precio (el lado que no corresponde): la A entra, la B la rechaza el broker (RF-34)."""
    tick = symbol_status(status, "XAUUSD")
    stop, tp_a = tick.ask - 5, tick.ask + 2
    wrong_tp_b = tick.ask - 1
    return _base_instruction(plan_number=plan_number, trade_id="demo-t76-single-half", symbol="XAUUSD",
                             side="buy", stop=stop, tp_a=tp_a, tp_b=wrong_tp_b, level_validation=tick.ask + 200,
                             level_invalidation=tick.ask - 200, anchor_utc=now - timedelta(minutes=1), status=status,
                             account=account, cfg=cfg)


def plan_breakeven_missed(status, *, plan_number: int, side: str = "buy", now: datetime, account: BrokerAccount,
                          cfg: ExecutionConfig) -> Instruction:
    """998000004+: XAUUSD. `tp_a` consistente con el stop (RF-9/RF-31: el programa siempre recalcula el primer
    objetivo a una unidad de ganancia — `|entry-stop|` — sin pasar `tp_b`; un `tp_a` que no respete eso se
    sobrescribe en el primer llenado con deslizamiento, por mínimo que sea, casi inevitable en una cuenta real).
    Unidad de 3: bastante cerca para cerrar en minutos con el oro moviéndose como hoy. `tp_b` lejos (20), para que la
    B no alcance su propio objetivo al mismo tiempo que la A — eso fue lo que pasó en el primer intento de esta
    prueba (2026-12-01, ~16:28 UTC). `side` (2026-12-04, tras 3 intentos consecutivos donde el oro bajaba y una
    compra nunca llegó a su objetivo antes del stop): elegirlo a favor del movimiento del momento no cambia la
    prueba (RF-30 no distingue compra de venta), solo mejora la chance de que la A llegue primero. No fuerza el
    resultado final: depende de que el precio vuelva a cruzar la entrada mientras el programa está fuera del
    gráfico (ver el aviso que imprime `main`)."""
    tick = symbol_status(status, "XAUUSD")
    entry, unit = (tick.ask, Decimal("3")) if side == "buy" else (tick.bid, Decimal("3"))
    if side == "buy":
        stop, tp_a, tp_b = entry - unit, entry + unit, entry + 20
    else:
        stop, tp_a, tp_b = entry + unit, entry - unit, entry - 20
    return _base_instruction(plan_number=plan_number, trade_id="demo-t76-breakeven-missed",
                             symbol="XAUUSD", side=side, stop=stop, tp_a=tp_a, tp_b=tp_b,
                             level_validation=entry + (200 if side == "buy" else -200),
                             level_invalidation=entry - (200 if side == "buy" else -200),
                             anchor_utc=now - timedelta(minutes=1), status=status, account=account, cfg=cfg)


BUILDERS = {"broker_rejection": plan_broker_rejection, "single_half": plan_single_half,
           "breakeven_missed": plan_breakeven_missed}


def describe(instruction: Instruction) -> str:
    return (f"plan {instruction.plan_number} | {instruction.symbol} {instruction.side} {instruction.volume_half} + "
           f"{instruction.volume_half} | stop {instruction.stop} | tp_a {instruction.tp_a} | tp_b {instruction.tp_b} "
           f"| trade_id {instruction.trade_id}")


def write_instruction(channel: FileChannel, instruction: Instruction, *, now: datetime,
                      cfg: Optional[ExecutionConfig] = None) -> None:
    cfg = CONFIG if cfg is None else cfg
    expires = checked_expiry(instruction, now, cfg)
    channel.write_message(f"instructions/{instruction.plan_number}",
                          instruction_fields(instruction, written_utc=now, expires_utc=expires))


def confirm_and_write(channel: FileChannel, instruction: Instruction, *, apply: bool, now: datetime,
                      cfg: Optional[ExecutionConfig] = None, read_confirmation=input,
                      out=print) -> bool:
    out(describe(instruction))
    if not apply:
        out("(dry run: nothing written; pass --apply to write it for real, after typing APPLY)")
        return False
    typed = read_confirmation(f"Type {APPLY_WORD} to write this order to the demo channel: ")
    if typed != APPLY_WORD:
        out("not confirmed: nothing written")
        return False
    write_instruction(channel, instruction, now=now, cfg=cfg)
    out(f"written: instructions/{instruction.plan_number}.txt")
    return True


# --- status / cleanup -------------------------------------------------------------------------------------------------

def cmd_status(args) -> int:
    channel = channel_for()
    now = datetime.now(timezone.utc)
    status = channel.read_status()
    print(f"account: {BROKER_ACCOUNT.login} ({BROKER_ACCOUNT.server})")
    if status is None:
        print("no status from the program yet")
        return 1
    print(f"live account: {status.account_login} mode={status.account_trade_mode} age={status.age_seconds(now):.0f}s")
    synthetic = [p for p in status.positions if MAGIC_BASE + RESERVED_FIRST * 10 <= p.magic
                < MAGIC_BASE + (RESERVED_LAST + 1) * 10]
    if synthetic:
        print(f"{len(synthetic)} synthetic (998……) position(s) open:")
        for p in synthetic:
            print(f"  ticket {p.ticket} magic {p.magic} {p.symbol} {p.side} {p.volume}")
    else:
        print("no synthetic (998……) position open")
    return 0


def program_stopped(channel: FileChannel, *, now: datetime) -> None:
    """El candado del `cleanup` (U8): el programa de MetaTrader tiene que estar detenido, porque mientras corre agrega
    líneas al archivo de eventos del día. Detenido = sin estado, o con un estado de hace `STOPPED_MIN_AGE_S` o más."""
    status = channel.read_status()
    if status is None:
        return
    age = status.age_seconds(now)
    if age is None or age < STOPPED_MIN_AGE_S:
        raise GuardRefused(f"the program is still running (its status is {age if age is not None else '?'} s old, "
                           f"< {STOPPED_MIN_AGE_S}): remove it from the chart in MetaTrader, wait a minute and "
                           f"try again")


def cleanup_events(channel: FileChannel, *, day: str, archive_dir: str) -> int:
    """Archiva, del archivo de eventos de ese día, solo las líneas de los planes reservados. Backup primero, después
    reescribe el archivo sin esas líneas (RF-37 exige solo agregar; esta es la misma excepción acotada que la
    corrección de las 8 velas de BTCUSD del 2026-10-13: con backup y a propósito). Devuelve cuántas líneas archivó."""
    folder = os.path.join(channel.root, EVENTS)
    path = os.path.join(folder, f"{day}.log")
    check_write_allowed(path)
    if not os.path.exists(path):
        print(f"no events file for {day} ({path})")
        return 0
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    kept, archived = [], []
    for line in lines:
        fields = dict(part.split("=", 1) for part in line.rstrip("\n").split("|") if "=" in part)
        plan = fields.get("plan")
        is_synthetic = plan is not None and plan.isdigit() and RESERVED_FIRST <= int(plan) <= RESERVED_LAST
        (archived if is_synthetic else kept).append(line)
    if not archived:
        print(f"no synthetic (998……) lines in the events file of {day}: nothing to do")
        return 0
    os.makedirs(archive_dir, exist_ok=True)
    login = os.path.basename(channel.root)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(archive_dir, f"events_{login}_{day}_pre_cleanup_{stamp}.log")
    shutil.copy2(path, backup_path)
    archive_path = os.path.join(archive_dir, f"events_{login}_{day}_synthetic_{stamp}.log")
    with open(archive_path, "w", encoding="utf-8") as f:
        f.writelines(archived)
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(kept)
    os.replace(tmp, path)
    print(f"archived {len(archived)} synthetic line(s) to {archive_path}")
    print(f"backup of the untouched file at {backup_path}")
    print(f"{len(kept)} line(s) kept in {path}")
    return len(archived)


def event_day(text: str) -> str:
    """`--date`: un día AAAAMMDD válido (el nombre del archivo de eventos)."""
    try:
        datetime.strptime(text, "%Y%m%d")
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date AAAAMMDD")
    return text


def cmd_cleanup(args) -> int:
    channel = channel_for()
    days = args.date or [datetime.now(timezone.utc).strftime("%Y%m%d")]
    archive_dir = ARCHIVE_DIR
    for day in days:
        try:
            program_stopped(channel, now=datetime.now(timezone.utc))
        except GuardRefused as e:
            print(f"refused: {e}", file=sys.stderr)
            return 1
        cleanup_events(channel, day=day, archive_dir=archive_dir)
    return 0


# --- CLI ----------------------------------------------------------------------------------------------------------

def _run_scenario(name: str, args) -> int:
    channel = channel_for()
    now = datetime.now(timezone.utc)
    try:
        status = live_status(channel, now=now)
        plan_number = next_free_plan(channel, PLAN_OF[name])
        no_synthetic_position_open(status, plan_number)
        if name == "duplicate_order":
            instruction = plan_duplicate_order(status, plan_number=plan_number, trade_id=args.trade_id,
                                               symbol=args.symbol, side=args.side, now=now, account=BROKER_ACCOUNT,
                                               cfg=CONFIG)
        elif name == "breakeven_missed":
            instruction = plan_breakeven_missed(status, plan_number=plan_number, side=args.side, now=now,
                                                account=BROKER_ACCOUNT, cfg=CONFIG)
        else:
            instruction = BUILDERS[name](status, plan_number=plan_number, now=now, account=BROKER_ACCOUNT, cfg=CONFIG)
    except GuardRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    confirm_and_write(channel, instruction, apply=args.apply, now=now)
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.demo_t76_orders")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in SCENARIOS:
        p = sub.add_parser(name)
        p.add_argument("--apply", action="store_true", help="write the order for real, after typing APPLY")
        if name == "duplicate_order":
            p.add_argument("--trade-id", required=True, help="trade_id of the real, already-placed plan to duplicate")
            p.add_argument("--symbol", required=True)
            p.add_argument("--side", required=True, choices=("buy", "sell"))
        if name == "breakeven_missed":
            p.add_argument("--side", default="buy", choices=("buy", "sell"),
                           help="pick the side that favors the current move, for a better chance at the target")

    sub.add_parser("status")
    p = sub.add_parser("cleanup")
    p.add_argument("--date", action="append", type=event_day, metavar="AAAAMMDD",
                   help="the events file of that UTC day (repeat for several); default: today")

    args = parser.parse_args(argv)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "cleanup":
        return cmd_cleanup(args)
    return _run_scenario(args.command, args)


if __name__ == "__main__":
    raise SystemExit(main())
