"""
tools/execution_worker.py — proceso de fondo del modo `auto` (spec 003, T38; RF-19, RF-21, RF-33; plan.md §1).

En `auto`, si el plan al guardar no se pudo enviar por un motivo que se reintenta (`stale_data`, `spread_too_wide`), el
wizard lanza este proceso y sigue: el operador no espera. Se lanza como el export automático (`tools/auto_export.py`):
`Popen` con `start_new_session`, la salida a `<ACCOUNTS_DATA_DIR>/execution/worker.log` y `PYTHONPATH` en el repo.

`python -m tools.execution_worker --account 001 --trade-id <id>`: abre la cuenta, lee el análisis, toma un candado por
análisis (`execution/worker_<id>.lock`: nunca corren dos a la vez; el segundo sale sin hacer nada) y corre
`send_with_retries` hasta enviar o hasta que se cierre la ventana. Sale con 0 si envió, 1 si no, 2 si el análisis no
existe y 3 si el modo no es `auto`.

T40: después de enviar, `follow_sent_plan` sigue la orden dentro de la ventana: cada `ACCOUNT_STATUS_INTERVAL_S` ingiere
los eventos del programa (`tools/execution_reconcile.ingest_events`); termina cuando el programa la coloca, la rechaza
(`not_placed`) o se vence la orden, y si el broker rechazó las dos mitades vuelve a enviar (`retry_rejected`, RF-33).
"""
import argparse
import fcntl
import os
import subprocess
import sys
from datetime import timedelta
from subprocess import Popen
from typing import Callable, List, Optional, Sequence

from config import auto_resolution as ar_cfg

from tools.database import OrderEvent
from tools.execution_engine import (
    EngineContext,
    PlanOutcome,
    SavedAnalysis,
    allowed_mode,
    build_context,
    confirmation_deadline,
    load_saved_analysis,
    retry_rejected,
    send_with_retries,
)
from tools.execution_reconcile import ingest_events

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WORKER_LOG_NAME = "worker.log"


def worker_dir(data_dir: Optional[str] = None) -> str:
    return os.path.join(ar_cfg.ACCOUNTS_DATA_DIR if data_dir is None else data_dir, "execution")


def worker_command(account_key: str, trade_id: str) -> List[str]:
    return [sys.executable, "-m", "tools.execution_worker", "--account", account_key, "--trade-id", trade_id]


def start_worker(account_key: str, trade_id: str, *, data_dir: Optional[str] = None,
                 popen: Callable[..., Popen] = Popen) -> Optional[Popen]:
    """Lanza el proceso y vuelve enseguida. `None` si no se pudo lanzar."""
    folder = worker_dir(data_dir)
    os.makedirs(folder, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["ACCOUNTS_DATA_DIR"] = ar_cfg.ACCOUNTS_DATA_DIR if data_dir is None else data_dir
    with open(os.path.join(folder, WORKER_LOG_NAME), "ab") as log:
        try:
            return popen(worker_command(account_key, trade_id), cwd=ROOT_DIR, env=env, stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True)
        except (OSError, ValueError) as e:
            log.write(f"worker not launched for {trade_id}: {e}\n".encode())
            return None


_DONE_KINDS = {"placed", "filled", "not_placed"}


def follow_sent_plan(analysis: SavedAnalysis, ctx: EngineContext, outcome: PlanOutcome) -> PlanOutcome:
    """Sigue una orden enviada hasta que el programa responde; reintenta si el broker rechazó las dos mitades."""
    accounts = dict(ctx.real_accounts)
    accounts.setdefault(ctx.account_key, ctx.db_filename)
    interval = ctx.cfg.account_status_interval_s
    deadline = confirmation_deadline(analysis, ctx.cfg)
    late = timedelta(seconds=ctx.cfg.instruction_max_age_s + interval)
    sent_at = ctx.clock()
    while True:
        ingest_events(ctx.channel, accounts, data_dir=ctx.data_dir, sessions={ctx.account_key: ctx.session})
        kinds = {e.kind for e in ctx.session.query(OrderEvent).filter(OrderEvent.plan_number == outcome.plan_number)}
        if kinds & _DONE_KINDS:
            return outcome
        retried = retry_rejected(analysis, ctx)
        if retried is not None:
            if retried.reason is not None:
                return retried
            outcome, sent_at = retried, ctx.clock()
            continue
        if ctx.clock() - sent_at > late or ctx.clock() >= deadline + late:
            return outcome
        ctx.sleep(interval)


def main(argv: Optional[Sequence[str]] = None, *,
         context_factory: Optional[Callable[[str, str], EngineContext]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.execution_worker")
    parser.add_argument("--account", required=True)
    parser.add_argument("--trade-id", required=True)
    args = parser.parse_args(argv)
    if context_factory is None:
        db_filename = ar_cfg.REAL_ACCOUNTS[args.account]
        context_factory = lambda key, _trade: build_context(key, db_filename)  # noqa: E731
    ctx = context_factory(args.account, args.trade_id)
    mode, warning = allowed_mode(ctx)                 # RF-60: sin la Etapa 2, `auto` no envía (revisión M2)
    if mode != "auto":
        print(warning or f"mode is {ctx.cfg.mode}, not auto: nothing to do")
        return 3
    analysis = load_saved_analysis(ctx.session, args.trade_id)
    if analysis is None:
        print(f"analysis {args.trade_id} not found in account {args.account}")
        return 2
    folder = worker_dir(ctx.data_dir)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, f"worker_{args.trade_id}.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"another worker is already sending {args.trade_id}")
            return 0
        outcome = send_with_retries(analysis, ctx)
        if outcome.reason is None:
            outcome = follow_sent_plan(analysis, ctx, outcome)
    print(f"{args.trade_id}: plan {outcome.plan_number} {'sent' if outcome.reason is None else outcome.reason}")
    return 0 if outcome.reason is None else 1


if __name__ == "__main__":
    sys.exit(main())
