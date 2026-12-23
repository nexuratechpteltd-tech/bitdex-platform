"""Plain data types. All JSON round-trippable so decisions can be replayed (RM-10)."""
from __future__ import annotations
import enum
from dataclasses import dataclass, field


class Reason(str, enum.Enum):
    APPROVED = "APPROVED"
    KILL_SWITCH_TRIPPED = "KILL_SWITCH_TRIPPED"
    KILL_SWITCH_ERROR = "KILL_SWITCH_ERROR"
    CONFIG_HASH_MISMATCH = "CONFIG_HASH_MISMATCH"
    CONFIG_INVALID = "CONFIG_INVALID"
    INTENT_INVALID = "INTENT_INVALID"
    UNKNOWN_STRATEGY = "UNKNOWN_STRATEGY"
    UNKNOWN_INSTRUMENT = "UNKNOWN_INSTRUMENT"
    ACCOUNT_STATE_UNKNOWN = "ACCOUNT_STATE_UNKNOWN"
    STATE_DAY_MISMATCH = "STATE_DAY_MISMATCH"
    POSITION_STATE_DISAGREES = "POSITION_STATE_DISAGREES"
    PRICE_STALE = "PRICE_STALE"
    PRICE_FROM_FUTURE = "PRICE_FROM_FUTURE"
    DRAWDOWN_HALT = "DRAWDOWN_HALT"
    DAILY_LOSS_STOP = "DAILY_LOSS_STOP"
    POSITION_EXISTS = "POSITION_EXISTS"
    BELOW_MIN_LOT = "BELOW_MIN_LOT"
    PORTFOLIO_CAP = "PORTFOLIO_CAP"
    GROUP_CAP = "GROUP_CAP"
    INTERNAL_ERROR = "INTERNAL_ERROR"


@dataclass(frozen=True)
class Intent:
    strategy_id: str
    instrument: str
    direction: str            # LONG | SHORT
    signal_time: float        # epoch seconds
    reference_price: float
    price_time: float         # epoch seconds of the reference price
    stop_distance: float      # price units, > 0

    def to_dict(self):
        return {"strategy_id": self.strategy_id, "instrument": self.instrument, "direction": self.direction,
                "signal_time": self.signal_time, "reference_price": self.reference_price,
                "price_time": self.price_time, "stop_distance": self.stop_distance}

    @staticmethod
    def from_dict(d):
        return Intent(d["strategy_id"], d["instrument"], d["direction"], d["signal_time"],
                      d["reference_price"], d["price_time"], d["stop_distance"])


@dataclass(frozen=True)
class Position:
    instrument: str
    group: str
    initial_risk_usd: str     # decimal string

    def to_dict(self):
        return {"instrument": self.instrument, "group": self.group, "initial_risk_usd": self.initial_risk_usd}

    @staticmethod
    def from_dict(d):
        return Position(d["instrument"], d["group"], d["initial_risk_usd"])


@dataclass(frozen=True)
class AccountState:
    known: bool
    day_utc: str                      # YYYY-MM-DD the day_pnl_r belongs to
    day_pnl_r: float                  # realised + unrealised today, in R (loss is negative)
    drawdown_r: float                 # portfolio MTM drawdown from peak, in R (>= 0)
    positions_agree: bool             # execution truth agrees with our position book
    halt_flag_present: bool = False   # latched drawdown halt, cleared only by a human
    positions: tuple = field(default_factory=tuple)

    def to_dict(self):
        return {"known": self.known, "day_utc": self.day_utc, "day_pnl_r": self.day_pnl_r,
                "drawdown_r": self.drawdown_r, "positions_agree": self.positions_agree,
                "halt_flag_present": self.halt_flag_present,
                "positions": [p.to_dict() for p in self.positions]}

    @staticmethod
    def from_dict(d):
        return AccountState(d["known"], d["day_utc"], d["day_pnl_r"], d["drawdown_r"], d["positions_agree"],
                            d.get("halt_flag_present", False),
                            tuple(Position.from_dict(p) for p in d.get("positions", [])))


@dataclass(frozen=True)
class Decision:
    approve: bool
    reason: Reason
    size: str = "0"            # lots as decimal string, "0" unless approved
    risk_usd: str = "0"        # actual initial risk of the approved size

    def to_dict(self):
        return {"approve": self.approve, "reason": self.reason.value, "size": self.size, "risk_usd": self.risk_usd}

    @staticmethod
    def from_dict(d):
        return Decision(d["approve"], Reason(d["reason"]), d["size"], d["risk_usd"])


def reject(reason: Reason) -> Decision:
    return Decision(False, reason)
