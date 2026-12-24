"""DemoRunner: the glue between a closed-bar feed and the safety layers. It owns no order path: every order goes through
ExecutionGateway (halt flag, kill switch, demo allow-list, write-ahead log, reconcile). It stops the whole cycle at the first
sign of trouble and never retries.

Honest limits, recorded in the journal rather than hidden:
  * journal entry/exit prices are the signal-bar close (the reference price), not the broker fill, until the broker's history
    fields are verified; every journal trade gets a `price_source` note saying so.
  * day P&L and drawdown are in R and include the open positions marked at the latest bar close."""
from __future__ import annotations
import json
import math
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from ..execution import Halted
from ..execution.types import OrderRefused
from ..journal import JournalError
from ..killswitch import KillSwitchTripped
from ..risk import AccountState, Intent, Position
from ..shadow.types import Bar, Enter, Exit

PRICE_NOTE = "price is the signal-bar close, not a broker fill"


def _day(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")


class DemoRunner:
    def __init__(self, strategy, risk, gateway, journal, groups, state_path, dd_flag_path, strategy_id="engine_a",
                 clock=time.time, max_future_s=5.0):
        self._s, self._risk, self._gw, self._j = strategy, risk, gateway, journal
        self._groups, self._state_path, self._dd_flag = dict(groups), state_path, dd_flag_path
        self._sid, self._clock, self._max_future = strategy_id, clock, max_future_s
        self._bars = {}
        self._st = self._load_state()

    # ---- state file ---------------------------------------------------------------------------------------
    def _load_state(self):
        try:
            with open(self._state_path) as f:
                d = json.load(f)
            return {"day": str(d["day"]), "day_start_r": float(d["day_start_r"]), "peak_r": float(d["peak_r"])}
        except (OSError, ValueError, KeyError):
            return {"day": None, "day_start_r": 0.0, "peak_r": 0.0}

    def _save_state(self):
        tmp = self._state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._st, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self._state_path)

    # ---- bars ---------------------------------------------------------------------------------------------
    def _accept(self, b, now):
        if not isinstance(b, Bar) or not b.valid() or not b.closed:
            return "INVALID_BAR"
        if b.t_close > now + self._max_future:
            return "FUTURE_BAR"                                   # never act on a bar that has not closed yet
        have = self._bars.get(b.instrument, [])
        if have and b.t <= have[-1].t:
            return "DUPLICATE_OR_OUT_OF_ORDER"
        return None

    def warm(self, bars):
        """Loads history only. Never trades. Bars that fail the checks are skipped and counted."""
        now, skipped = self._clock(), 0
        for b in sorted(bars, key=lambda x: (x.instrument, x.t)):
            if self._accept(b, now) is None:
                self._bars.setdefault(b.instrument, []).append(b)
            else:
                skipped += 1
        return skipped

    # ---- equity in R ----------------------------------------------------------------------------------------
    def _equity(self, live, last_close):
        trades = self._j.trades()                                 # raises JournalError on a broken chain
        realised = sum(float(t.net_r) for t in trades if t.closed)
        unreal = 0.0
        for o in live:
            c = last_close.get(o["instrument"])
            sd = abs(float(o["expected_price"]) - float(o["stop_price"]))
            if c is not None and sd > 0:
                sign = 1.0 if o["side"] == "BUY" else -1.0
                unreal += sign * (c - float(o["expected_price"])) / sd
        return realised + unreal, trades

    def _account_state(self, tc, live, last_close):
        day = _day(tc)
        try:
            equity, _ = self._equity(live, last_close)
        except JournalError:
            return AccountState(False, day, 0.0, 0.0, False, os.path.exists(self._dd_flag), ())
        if self._st["day"] != day:
            self._st["day"], self._st["day_start_r"] = day, equity
        self._st["peak_r"] = max(self._st["peak_r"], equity)
        self._save_state()
        positions = tuple(Position(o["instrument"], self._groups[o["instrument"]], o["risk_usd"]) for o in live)
        return AccountState(True, day, equity - self._st["day_start_r"], max(0.0, self._st["peak_r"] - equity),
                            self._gw.positions_agree(), os.path.exists(self._dd_flag), positions)

    # ---- the cycle ------------------------------------------------------------------------------------------
    def cycle(self, new_bars):
        now = self._clock()
        rep = {"status": "OK", "rejected_bars": [], "actions": []}
        if self._gw.halted():
            rep["status"] = "HALTED"
            return rep
        if self._gw.reconcile_now():                              # fresh execution truth before any decision (EX-2)
            rep["status"] = "HALTED"
            return rep
        accepted = []
        for b in sorted(new_bars, key=lambda x: (x.t_close, x.instrument)):
            why = self._accept(b, now)
            if why:
                rep["rejected_bars"].append({"instrument": getattr(b, "instrument", "?"), "why": why})
                continue
            self._bars.setdefault(b.instrument, []).append(b)
            accepted.append(b)
        if not accepted:
            return rep
        tc = max(b.t_close for b in accepted)
        by_inst = {}
        for o in self._gw.live_orders():
            by_inst.setdefault(o["instrument"], []).append(o)
        last_close = {i: bs[-1].c for i, bs in self._bars.items()}
        entries = []
        # 1) exits first
        for b in accepted:
            inst = b.instrument
            mine = by_inst.get(inst, [])
            if len(mine) > 1:
                rep["actions"].append({"instrument": inst, "action": "SKIPPED_AMBIGUOUS_POSITION"})
                continue
            pos = SimpleNamespace(direction="LONG" if mine[0]["side"] == "BUY" else "SHORT") if mine else None
            act = self._s.on_bar(self._bars[inst], pos)
            if isinstance(act, Exit) and pos is not None:
                try:
                    r = self._gw.close(mine[0]["coid"], act.reason)
                except (Halted, KillSwitchTripped):
                    rep["actions"].append({"instrument": inst, "action": "CLOSE_BLOCKED"})
                    rep["status"] = "STOPPED_CLOSE_BLOCKED"       # a human decides: the broker-side stop stays in force
                    return rep
                rep["actions"].append({"instrument": inst, "action": "CLOSE", "state": r["state"]})
                if r["state"] != "CLOSED" or r["mismatches"]:
                    rep["status"] = "STOPPED_ON_CLOSE_" + r["state"]
                    return rep
                try:
                    self._j.record_exit(mine[0]["coid"], repr(b.c), b.t_close, "CH_EXIT" if act.reason == "CH_EXIT" else "OTHER")
                    self._j.add_note(mine[0]["coid"], "price_source", PRICE_NOTE, b.t_close)
                except (JournalError, ValueError):
                    rep["status"] = "STOPPED_JOURNAL_ERROR"       # the position is closed and logged in the gateway log
                    return rep
                by_inst[inst] = []
            elif isinstance(act, Enter) and pos is None:
                if not (act.stop_distance > 0 and act.atr > 0 and math.isfinite(act.stop_distance + act.atr)) \
                        or act.direction not in ("LONG", "SHORT"):
                    rep["actions"].append({"instrument": inst, "action": "ENTER_INVALID"})
                    continue
                entries.append(Intent(self._sid, inst, act.direction, b.t_close, b.c, b.t_close, act.stop_distance))
        # 2) entries, decided together so the portfolio caps see each other
        if entries:
            live = [o for L in by_inst.values() for o in L]
            state = self._account_state(tc, live, last_close)
            for it, dec in self._risk.decide_batch(entries, state):
                if not dec.approve:
                    rep["actions"].append({"instrument": it.instrument, "action": "REJECTED", "reason": dec.reason.value})
                    continue
                try:
                    r = self._gw.submit(it, dec)
                except OrderRefused as e:
                    rep["actions"].append({"instrument": it.instrument, "action": "REFUSED", "why": str(e)[:60]})
                    continue
                except (Halted, KillSwitchTripped):
                    rep["status"] = "HALTED"
                    return rep
                rep["actions"].append({"instrument": it.instrument, "action": "SUBMIT", "state": r["state"]})
                if r["state"] in ("SUBMITTED", "ADOPTED"):          # the order is live: it goes into the journal even if a mismatch follows
                    ref, sd = Decimal(repr(float(it.reference_price))), Decimal(repr(float(it.stop_distance)))
                    stop = ref - sd if it.direction == "LONG" else ref + sd
                    try:
                        self._j.record_entry(r["coid"], self._sid, it.instrument, "BUY" if it.direction == "LONG" else "SELL",
                                             dec.size, format(ref, "f"), format(stop, "f"), dec.risk_usd,
                                             "%s %s signal on the closed daily bar" % (self._sid, it.direction), it.signal_time)
                        self._j.add_note(r["coid"], "price_source", PRICE_NOTE, it.signal_time)
                    except (JournalError, ValueError):
                        rep["status"] = "STOPPED_JOURNAL_ERROR"   # the order is live and logged in the gateway log
                        return rep
                if r["state"] not in ("SUBMITTED", "ADOPTED") or r["mismatches"]:
                    rep["status"] = "STOPPED_ON_SUBMIT_" + r["state"]
                    return rep
        return rep
