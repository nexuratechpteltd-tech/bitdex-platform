"""Plain data types for the shadow harness. No order types exist here (SH-1)."""
from __future__ import annotations
import math
from dataclasses import dataclass

# Closed-bar record. `o` is the BID open, `ask_o` the ASK open of this bar; h/l/c are bid values.
@dataclass(frozen=True)
class Bar:
    instrument: str
    t: float            # bar OPEN time, epoch seconds
    dt: float           # bar length in seconds (86400 for daily)
    o: float
    h: float
    l: float
    c: float
    ask_o: float
    closed: bool = True
    ask_h: float = None     # optional: ask high, used for short stops (harness-faithful replay)
    ask_c: float = None     # optional: ask close, used to mark shorts

    @property
    def t_close(self):
        return self.t + self.dt

    def valid(self):
        vals = (self.t, self.dt, self.o, self.h, self.l, self.c, self.ask_o)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in vals):
            return False
        for v in (self.ask_h, self.ask_c):
            if v is not None and not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0):
                return False
        return self.dt > 0 and self.l <= min(self.o, self.c) and self.h >= max(self.o, self.c) \
            and self.l > 0 and self.ask_o >= self.o

    def to_dict(self):
        d = {"instrument": self.instrument, "t": self.t, "dt": self.dt, "o": self.o, "h": self.h,
             "l": self.l, "c": self.c, "ask_o": self.ask_o}
        if self.ask_h is not None:
            d["ask_h"] = self.ask_h
        if self.ask_c is not None:
            d["ask_c"] = self.ask_c
        return d


# What a strategy may return. It can never express an order: only an intent to enter or to exit.
@dataclass(frozen=True)
class Enter:
    direction: str        # LONG | SHORT
    stop_distance: float  # price units > 0
    atr: float            # price units > 0, used for the slippage model


@dataclass(frozen=True)
class Exit:
    reason: str = "STRATEGY_EXIT"
    atr: float = None     # optional: ATR at the exit signal bar, used for the exit slippage (harness-faithful)


@dataclass
class OpenPosition:
    instrument: str
    group: str
    direction: str
    entry_t: float
    entry_price: float
    stop_price: float
    stop_distance: float
    atr: float
    size: str
    risk_usd: str

    def to_dict(self):
        return dict(self.__dict__)

    @staticmethod
    def from_dict(d):
        return OpenPosition(**d)
