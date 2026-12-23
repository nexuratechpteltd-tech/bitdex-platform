from __future__ import annotations
import enum
from dataclasses import dataclass, field


class BrokerError(Exception):
    """Any API error. Its message is never logged unredacted."""


class BrokerTimeout(BrokerError):
    pass


class OrderRefused(Exception):
    """The order was rejected locally BEFORE anything was written or sent. It is not a broker error: no state is unknown."""


class MismatchClass(str, enum.Enum):
    MISSING_FILL = "MISSING_FILL"
    DUPLICATE_FILL = "DUPLICATE_FILL"
    WRONG_SIZE = "WRONG_SIZE"
    WRONG_SIDE = "WRONG_SIDE"
    ORPHAN_POSITION = "ORPHAN_POSITION"
    PHANTOM_POSITION = "PHANTOM_POSITION"
    PRICE_DEVIATION = "PRICE_DEVIATION"
    UNKNOWN_STATE = "UNKNOWN_STATE"


@dataclass(frozen=True)
class BrokerOrder:
    client_order_id: str
    broker_order_id: str
    instrument: str
    side: str            # BUY | SELL
    size: str            # decimal string
    status: str          # ACCEPTED | REJECTED | CANCELLED


@dataclass(frozen=True)
class BrokerTrade:
    trade_id: str
    client_order_id: str
    instrument: str
    side: str
    size: str
    price: str
    commission: str = "0"
    swap: str = "0"
    time: float = 0.0


@dataclass(frozen=True)
class BrokerPosition:
    instrument: str
    side: str
    size: str


@dataclass(frozen=True)
class Snapshot:
    ok: bool
    taken_at: float
    server_time: float = 0.0
    complete: bool = False
    orders: tuple = field(default_factory=tuple)
    trades: tuple = field(default_factory=tuple)
    positions: tuple = field(default_factory=tuple)
    error: str = ""      # exception class name only


@dataclass(frozen=True)
class Mismatch:
    kind: MismatchClass
    key: str             # client order id or instrument
    detail: str = ""

    def to_dict(self):
        return {"kind": self.kind.value, "key": self.key, "detail": self.detail}
