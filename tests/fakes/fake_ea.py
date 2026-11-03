"""
tests/fakes/fake_ea.py — programa automático falso para los tests (spec 003, T19; NFR-2).

Hace del lado de MetaTrader del canal (plan.md §2.4), con el mismo formato y los mismos nombres que el programa real:
escribe `status.txt`, lee las órdenes de `instructions/`, las mueve a `processing/` (la marca de procesada, §3.5),
agrega eventos a `events/<yyyymmdd>.log` y responde los pedidos de `requests/`. Nunca coloca nada: no hay MetaTrader.
Lo que pasa con cada orden lo decide un guion por número de plan (`Script`); sin guion, se llena entera.

Nombres de los eventos de una orden (los mismos que usará el programa real, T62 a T66):
- antes de colocar, `not_placed` con `reason`: `unsupported_version`, `bad_checksum` o `malformed` (orden ilegible),
  `already_processed`, `instruction_expired`, `kill_switch`, `not_demo_account`;
- colocada: `placed` una vez y `filled` por mitad (`half`, `ticket`, `price`, `volume`, `deal_reason=expert`; con un
  llenado parcial, también `requested_volume`, como el programa real desde T66);
- rechazada por el broker: `rejected` por mitad, con `reason`.
"""
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from tools.execution_channel import (
    INSTRUCTIONS,
    KILL_SWITCH_FILE,
    REQUEST_CANDLES,
    REQUEST_DEALS,
    REQUESTS,
    RESPONSES,
    ChannelFileError,
    Deal,
    FileChannel,
    MinuteCandle,
    decode,
    parse_utc,
    utc_text,
)

PROCESSING = "processing"
FILL = "fill"
REJECT = "reject"
IGNORE = "ignore"

US500_STATUS = {
    "US500.bid": "7686.00", "US500.ask": "7686.50", "US500.last_tick_server": "2026-11-02T14:45:19",
    "US500.contract_size": "1", "US500.tick_value": "0.01", "US500.tick_size": "0.01", "US500.volume_min": "0.1",
    "US500.volume_step": "0.1", "US500.volume_max": "250", "US500.stops_level": "0", "US500.trade_open": "1",
    "US500.sessions": "MON 01:05-23:15;TUE 01:05-23:15;WED 01:05-23:15;THU 01:05-23:15;FRI 01:05-22:00",
}


@dataclass(frozen=True)
class Script:
    """Qué hace el programa con la orden de un plan."""
    outcome: str = FILL                      # fill, reject o ignore (la deja sin tocar, como un programa caído)
    fill_price: Optional[Decimal] = None     # sin precio: el de compra o venta del estado (deslizamiento 0)
    fill_volume: Optional[Decimal] = None    # sin volumen: el de la orden; menos, un llenado parcial (RF-32)
    reject_reason: str = "TRADE_RETCODE_REJECT"


class FakeEA:
    def __init__(self, root: str, *, clock: Callable[[], datetime], login: str = "1234544",
                 scripts: Optional[Mapping[int, Script]] = None):
        self.root = root
        self.clock = clock
        self.login = login
        self.scripts: Dict[int, Script] = dict(scripts or {})
        self.channel = FileChannel(root)
        self.candles: Dict[str, List[MinuteCandle]] = {}
        self.deals: List[Deal] = []
        self._uid = 0
        self._ticket = 9876543
        self._status: Dict[str, str] = {}

    # --- estado -------------------------------------------------------------------------------------------------------

    def write_status(self, **overrides: str) -> Dict[str, str]:
        """El estado de plan.md §2.4 (US500), con `written_utc` = ahora y lo que se pase encima. Un valor `None` borra
        la clave."""
        fields = {"written_utc": utc_text(self.clock()), "account_login": self.login,
                  "account_server": "ICMarketsSC-Demo", "account_trade_mode": "demo", "margin_mode": "hedging",
                  "currency": "USD", "balance": "10000.00", "terminal_trade_allowed": "1", "ea_trade_allowed": "1",
                  "server_utc_offset_s": "7200", **US500_STATUS}
        fields.update({key.replace("__", "."): value for key, value in overrides.items()})
        fields = {key: value for key, value in fields.items() if value is not None}
        self.channel.write_message("status", fields)
        self._status = fields
        return fields

    # --- eventos ------------------------------------------------------------------------------------------------------

    def emit(self, kind: str, *, plan: Optional[int] = None, half: Optional[str] = None, complete: bool = True,
             **fields: object) -> str:
        """Agrega un evento; con `complete=False` deja la línea sin salto, como una escritura a medias."""
        now = self.clock().astimezone(timezone.utc)
        self._uid += 1
        uid = f"ea-{now:%Y%m%dT%H%M%S}{now.microsecond // 1000:03d}Z-{self._uid:06d}"
        parts = [f"at={now:%Y-%m-%dT%H:%M:%S}.{now.microsecond // 1000:03d}Z", f"uid={uid}"]
        if plan is not None:
            parts.append(f"plan={plan}")
        if half is not None:
            parts.append(f"half={half}")
        parts.append(f"kind={kind}")
        parts += [f"{key}={value}" for key, value in fields.items()]
        folder = os.path.join(self.root, "events")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{now:%Y%m%d}.log"), "a", encoding="ascii") as f:
            f.write("|".join(parts) + ("\n" if complete else ""))
        return uid

    # --- órdenes ------------------------------------------------------------------------------------------------------

    def _path(self, folder: str, plan: str) -> str:
        return os.path.join(self.root, folder, f"{plan}.txt")

    def process_instructions(self) -> List[int]:
        """Atiende las órdenes pendientes, en orden de número de plan. Devuelve los planes que colocó."""
        folder = os.path.join(self.root, INSTRUCTIONS)
        names = sorted(n for n in os.listdir(folder) if n.endswith(".txt")) if os.path.isdir(folder) else []
        placed = []
        for name in names:
            plan = name[:-4]
            if self.scripts.get(int(plan), Script()).outcome == IGNORE:
                continue
            if self._handle(plan):
                placed.append(int(plan))
        return placed

    def _refuse(self, plan: str, reason: str) -> bool:
        self.emit("not_placed", plan=int(plan), reason=reason)
        os.remove(self._path(INSTRUCTIONS, plan))
        return False

    def _handle(self, plan: str) -> bool:
        source = self._path(INSTRUCTIONS, plan)
        if os.path.exists(self._path(PROCESSING, plan)):
            return self._refuse(plan, "already_processed")
        try:
            with open(source, "rb") as f:
                order = decode(f.read())
        except ChannelFileError as e:
            return self._refuse(plan, e.code)
        if self.clock() >= parse_utc(order["expires_utc"]):
            return self._refuse(plan, "instruction_expired")
        if os.path.exists(os.path.join(self.root, KILL_SWITCH_FILE)):
            return self._refuse(plan, "kill_switch")
        if order["account_login"] != self.login or self._status.get("account_trade_mode") != "demo":
            return self._refuse(plan, "not_demo_account")
        os.makedirs(os.path.join(self.root, PROCESSING), exist_ok=True)
        os.replace(source, self._path(PROCESSING, plan))          # marca de procesada antes de colocar (§3.5)
        script = self.scripts.get(int(plan), Script())
        if script.outcome == REJECT:
            for half in ("A", "B"):
                self.emit("rejected", plan=int(plan), half=half, reason=script.reject_reason)
            return False
        price = script.fill_price
        if price is None:
            price = Decimal(self._status[f"{order['symbol']}.{'ask' if order['side'] == 'buy' else 'bid'}"])
        self.emit("placed", plan=int(plan))
        for half in ("A", "B"):
            self._ticket += 1
            partial = {} if script.fill_volume is None else {"requested_volume": order["volume_half"]}
            self.emit("filled", plan=int(plan), half=half, ticket=self._ticket, price=price,
                      volume=script.fill_volume or order["volume_half"], deal_reason="expert", **partial)
        return True

    # --- pedidos ------------------------------------------------------------------------------------------------------

    def answer_requests(self, *, error: Optional[str] = None) -> int:
        """Responde los pedidos sin respuesta con las velas de `self.candles` y las transacciones de `self.deals`."""
        folder = os.path.join(self.root, REQUESTS)
        names = sorted(n for n in os.listdir(folder) if n.endswith(".txt")) if os.path.isdir(folder) else []
        answered = 0
        for name in names:
            request_id = name[:-4]
            if os.path.exists(self._path(RESPONSES, request_id)):
                continue
            request = self.channel.read_message(f"{REQUESTS}/{request_id}")
            fields: Dict[str, object] = {"request_id": request_id, "kind": request["kind"]}
            if error is not None:
                fields.update(status="error", error=error)
            elif request["kind"] == REQUEST_CANDLES:
                start, end = parse_utc(request["from_utc"]), parse_utc(request["to_utc"])
                candles = [c for c in self.candles.get(request["symbol"], []) if start <= c.time <= end]
                fields.update(status="ok", count=len(candles))
                for n, c in enumerate(candles, start=1):
                    fields[f"candle.{n}"] = ",".join([utc_text(c.time), str(c.open), str(c.high), str(c.low),
                                                      str(c.close)])
            elif request["kind"] == REQUEST_DEALS:
                since = parse_utc(request["since_utc"])
                deals = [d for d in self.deals if d.time >= since]
                fields.update(status="ok", count=len(deals))
                for n, d in enumerate(deals, start=1):
                    for key, value in vars(d).items():
                        if value is not None:
                            fields[f"deal.{n}.{key}"] = utc_text(value) if key == "time" else value
            else:
                fields.update(status="error", error=f"unknown request kind {request['kind']}")
            self.channel.write_message(f"{RESPONSES}/{request_id}", fields)
            answered += 1
        return answered

    def step(self) -> None:
        """Una vuelta del programa: responde pedidos y atiende órdenes."""
        self.answer_requests()
        self.process_instructions()

    def as_sleep(self, advance: Callable[[float], None]) -> Callable[[float], None]:
        """Una función de espera para `Channel.request`: avanza el reloj y da una vuelta del programa."""
        def sleep(seconds: float) -> None:
            advance(seconds)
            self.step()
        return sleep


def candles_from(rows: Sequence[Sequence[str]]) -> List[MinuteCandle]:
    """Velas desde filas de texto (hora UTC, apertura, máximo, mínimo, cierre)."""
    return [MinuteCandle(parse_utc(r[0]), *(Decimal(x) for x in r[1:])) for r in rows]
