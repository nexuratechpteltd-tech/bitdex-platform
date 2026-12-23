"""Append-only, hash-chained journal of demo trades (reuses the decision-log chain: any edit breaks verification).

Kinds: ENTRY (why the trade was taken), EXIT (how it ended), NOTE (a lesson tied to a trade). R-multiples are computed here
from prices and the stop, never typed in by hand. Costs (commission and swap) come in as a USD figure and are converted
to R with the trade's own risk in USD."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from ..risk import declog


class JournalError(Exception):
    pass


def _dec(x, name):
    try:
        v = Decimal(str(x))
    except (InvalidOperation, ValueError):
        raise JournalError(f"{name} is not a number")
    if not v.is_finite():
        raise JournalError(f"{name} is not finite")
    return v


@dataclass(frozen=True)
class Trade:
    coid: str
    strategy_id: str
    instrument: str
    side: str                 # BUY | SELL
    size: str
    entry_price: str
    stop_price: str
    risk_usd: str
    reason: str
    entry_time: float
    exit_price: str = ""
    exit_time: float = 0.0
    exit_reason: str = ""     # STOP | CH_EXIT | MANUAL | OTHER
    cost_usd: str = "0"
    gross_r: str = ""
    net_r: str = ""
    notes: tuple = ()

    @property
    def closed(self):
        return self.exit_price != ""


class TradeJournal:
    def __init__(self, path):
        self._p = path

    # ---- writing ------------------------------------------------------------------------------------------
    def record_entry(self, coid, strategy_id, instrument, side, size, entry_price, stop_price, risk_usd, reason, time):
        if side not in ("BUY", "SELL"):
            raise JournalError("side must be BUY or SELL")
        if not coid or not reason or not strategy_id or not instrument:
            raise JournalError("coid, strategy_id, instrument and reason are required")
        e, s, r = _dec(entry_price, "entry_price"), _dec(stop_price, "stop_price"), _dec(risk_usd, "risk_usd")
        if _dec(size, "size") <= 0 or r <= 0 or e <= 0 or s <= 0:
            raise JournalError("size, risk, entry and stop must be positive")
        if e == s or (side == "BUY") != (s < e):
            raise JournalError("the stop must be on the losing side of the entry")
        if any(t.coid == coid for t in self._trades()):
            raise JournalError("duplicate entry for this client order id")
        return declog.append(self._p, "ENTRY", dict(coid=coid, strategy_id=strategy_id, instrument=instrument, side=side,
                                                    size=str(size), entry_price=str(entry_price), stop_price=str(stop_price),
                                                    risk_usd=str(risk_usd), reason=str(reason)[:500], time=float(time)))

    def record_exit(self, coid, exit_price, time, exit_reason, cost_usd="0"):
        t = {x.coid: x for x in self._trades()}.get(coid)
        if t is None:
            raise JournalError("exit without an entry")
        if t.closed:
            raise JournalError("trade already closed")
        if _dec(exit_price, "exit_price") <= 0 or float(time) < t.entry_time:
            raise JournalError("exit price must be positive and the exit cannot precede the entry")
        _dec(cost_usd, "cost_usd")
        return declog.append(self._p, "EXIT", dict(coid=coid, exit_price=str(exit_price), time=float(time),
                                                   exit_reason=str(exit_reason)[:20], cost_usd=str(cost_usd)))

    def add_note(self, coid, tag, text, time):
        if coid not in {x.coid for x in self._trades()}:
            raise JournalError("note for an unknown trade")
        return declog.append(self._p, "NOTE", dict(coid=coid, tag=str(tag)[:30], text=str(text)[:500], time=float(time)))

    # ---- reading ------------------------------------------------------------------------------------------
    def verify(self):
        ok, n, head, err = declog.verify_log(self._p)
        return ok, n, err

    def trades(self):
        ok, _, err = self.verify()
        if not ok:
            raise JournalError("journal failed verification: " + str(err))
        return self._trades()

    def _trades(self):
        import json
        out, notes = {}, {}
        for ln in declog._read(self._p):
            e = json.loads(ln)
            k, d = e["kind"], e["data"]
            if k == "ENTRY":
                out[d["coid"]] = Trade(d["coid"], d["strategy_id"], d["instrument"], d["side"], d["size"], d["entry_price"],
                                       d["stop_price"], d["risk_usd"], d["reason"], d["time"])
            elif k == "EXIT" and d["coid"] in out:
                t = out[d["coid"]]
                en, st, ex = Decimal(t.entry_price), Decimal(t.stop_price), Decimal(d["exit_price"])
                sign = 1 if t.side == "BUY" else -1
                gross = sign * (ex - en) / abs(en - st)
                net = gross - Decimal(d["cost_usd"]) / Decimal(t.risk_usd)
                out[d["coid"]] = Trade(**{**t.__dict__, "exit_price": d["exit_price"], "exit_time": d["time"],
                                          "exit_reason": d["exit_reason"], "cost_usd": d["cost_usd"],
                                          "gross_r": format(gross, "f"), "net_r": format(net, "f")})
            elif k == "NOTE":
                notes.setdefault(d["coid"], []).append((d["tag"], d["text"]))
        return [Trade(**{**t.__dict__, "notes": tuple(notes.get(t.coid, ()))}) for t in out.values()]
