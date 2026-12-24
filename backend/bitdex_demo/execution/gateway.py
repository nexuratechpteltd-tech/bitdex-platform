"""Execution gateway: the only code path that can reach `BrokerPort.submit_order`.

Order of operations for every submit (all fail closed):
  halt flag absent -> kill switch permits ORDER_SUBMIT -> account on demo allow-list -> write-ahead intent record (fsync)
  -> broker call -> result record -> reconcile.
Nothing here sends a corrective order, cancels, closes or resubmits (EX-4/EX-5/EX-10). A halt is a flag file that only a human removes."""
from __future__ import annotations
import hashlib
import os
import time
from decimal import Decimal
from ..killswitch.core import NEVER_ALLOW_ACCOUNTS
from ..risk import declog
from .reconcile import reconcile, take_snapshot
from .redact import redact
from .types import BrokerError, Mismatch, MismatchClass, OrderRefused


class Halted(Exception):
    pass


class AccountNotAllowed(Exception):
    pass


class ExecutionGateway:
    def __init__(self, broker, log_dir, guard, allowed_accounts, cfg, halt_flag_path, alerter,
                 clock=time.time, max_reconcile_age_s=120.0):
        self._b, self._guard, self._cfg = broker, guard, cfg
        self._allowed = frozenset(str(a) for a in allowed_accounts)
        self._halt, self._alert, self._clock, self._max_age = halt_flag_path, alerter, clock, max_reconcile_age_s
        os.makedirs(log_dir, exist_ok=True)
        self._wal = os.path.join(log_dir, "intent_log.jsonl")
        self._costs = os.path.join(log_dir, "cost_log.jsonl")
        self._last_ok = None

    # ------------------------------------------------------------------ helpers
    def _w(self, path, kind, data):
        return declog.append(path, kind, redact(data))

    def halted(self) -> bool:
        return os.path.lexists(self._halt)

    def _check_account(self):
        try:
            acct = str(self._b.account_id())
        except Exception:
            acct = ""
        if acct in NEVER_ALLOW_ACCOUNTS or acct not in self._allowed:
            self._send_alert({"event": "ACCOUNT_NOT_ALLOWED", "hard_denied": acct in NEVER_ALLOW_ACCOUNTS})
            raise AccountNotAllowed("account is not on the demo allow-list")

    def _send_alert(self, payload):
        try:
            self._alert.send(redact(dict(payload, t=self._clock())))
        except Exception:
            pass                                   # an alert failure must never un-halt anything

    def _halt_now(self, mismatches):
        try:
            fd = os.open(self._halt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
            os.write(fd, ("execution mismatch: " + ",".join(sorted({m.kind.value for m in mismatches})) +
                          "\nremove by hand after review\n").encode())
            os.close(fd)
        except FileExistsError:
            pass
        self._w(self._wal, "HALT", {"mismatches": [m.to_dict() for m in mismatches]})
        self._send_alert({"event": "EXECUTION_HALT", "mismatches": [m.to_dict() for m in mismatches]})

    # ------------------------------------------------------------------ write-ahead log (EX-1)
    def _states(self):
        """coid -> dict(state, fields) rebuilt from the log."""
        out = {}
        for ln in declog._read(self._wal):
            import json
            e = json.loads(ln)
            d, k = e["data"], e["kind"]
            if k == "INTENT":
                out[d["coid"]] = dict(d, state="INTENT")
            elif k in ("SUBMITTED", "SUBMIT_UNKNOWN", "ADOPTED", "CLOSED") and d["coid"] in out:
                out[d["coid"]]["state"] = k
                if k == "SUBMITTED" or k == "ADOPTED":
                    out[d["coid"]]["submitted_at"] = d.get("t", out[d["coid"]].get("intent_time", 0.0))
        return out

    def _live(self):
        return [dict(v, coid=c) for c, v in self._states().items() if v["state"] in ("SUBMITTED", "ADOPTED")]

    def live_orders(self):
        """Public read of the orders the write-ahead log believes are live (SUBMITTED or ADOPTED)."""
        return self._live()

    def _local_positions(self):
        net = {}
        for i in self._live():
            q = Decimal(i["size"]) * (1 if i["side"] == "BUY" else -1)
            net[i["instrument"]] = net.get(i["instrument"], Decimal(0)) + q
        return {k: ("BUY" if v > 0 else "SELL", abs(v)) for k, v in net.items() if v != 0}

    # ------------------------------------------------------------------ submit
    def submit(self, intent, decision):
        if not decision.approve:
            raise ValueError("a rejected decision never becomes an order")
        size = Decimal(decision.size)
        if not size.is_finite() or size <= 0:
            raise ValueError("invalid approved size")
        if self.halted():
            raise Halted("execution halted; a human must clear the halt")
        self._guard.require("ORDER_SUBMIT")
        self._check_account()
        ok, n, head, err = declog.verify_log(self._wal)
        if not ok:
            raise Halted("intent log invalid: " + str(err))
        side = "BUY" if intent.direction == "LONG" else "SELL"
        exp = repr(float(intent.reference_price))
        sd = Decimal(repr(float(intent.stop_distance)))
        stop_dec = Decimal(exp) - sd if intent.direction == "LONG" else Decimal(exp) + sd
        if stop_dec <= 0:
            raise OrderRefused("stop price is not positive")
        stop_price = format(stop_dec, "f")                     # every entry carries its stop to the broker
        coid = "BX%06d-%s" % (n, hashlib.sha256(f"{head}|{intent.instrument}|{side}|{decision.size}|{exp}".encode()).hexdigest()[:10])
        self._b.preflight(intent.instrument, side, decision.size, stop_price, coid)   # OrderRefused: nothing written yet
        rec = {"coid": coid, "strategy_id": intent.strategy_id, "instrument": intent.instrument, "side": side,
               "size": decision.size, "expected_price": exp, "stop_price": stop_price, "intent_time": intent.signal_time, "risk_usd": decision.risk_usd}
        self._w(self._wal, "INTENT", rec)                       # written and fsynced BEFORE the broker call
        try:
            self._b.submit_order(coid, intent.instrument, side, decision.size, exp, stop_price)
        except BrokerError as e:
            self._w(self._wal, "SUBMIT_UNKNOWN", {"coid": coid, "error": type(e).__name__})
            return self._resolve_unknown(coid)
        self._w(self._wal, "SUBMITTED", {"coid": coid, "t": self._clock()})
        mm = self.reconcile_now()
        return {"coid": coid, "state": "SUBMITTED", "mismatches": [m.to_dict() for m in mm]}

    def _resolve_unknown(self, coid):
        """EX-5: query by client order id; never submit a second order. If the query cannot settle it, halt."""
        try:
            found = self._b.find_order(coid)
        except Exception:
            found = "ERROR"
        if found not in (None, "ERROR"):
            self._w(self._wal, "ADOPTED", {"coid": coid, "t": self._clock()})
            mm = self.reconcile_now()
            return {"coid": coid, "state": "ADOPTED", "mismatches": [m.to_dict() for m in mm]}
        m = Mismatch(MismatchClass.UNKNOWN_STATE, coid, "order state unknown after submit failure")
        self._halt_now([m])
        return {"coid": coid, "state": "UNKNOWN_HALTED", "mismatches": [m.to_dict()]}

    def close(self, coid, reason):
        """Closes the whole position opened by `coid`. Same gates as an entry (halt flag, kill switch CLOSE, demo account),
        intent written and fsynced BEFORE the broker call, never retried, never resubmitted. An unknown outcome halts."""
        st = self._states().get(coid)
        if st is None or st["state"] not in ("SUBMITTED", "ADOPTED"):
            raise ValueError("no live position for this client order id")
        if self.halted():
            raise Halted("execution halted; a human must clear the halt")
        self._guard.require("CLOSE")
        self._check_account()
        ok, n, head, err = declog.verify_log(self._wal)
        if not ok:
            raise Halted("intent log invalid: " + str(err))
        pos_side = st["side"]
        self._w(self._wal, "CLOSE_INTENT", {"coid": coid, "instrument": st["instrument"], "side": pos_side, "size": st["size"],
                                            "reason": str(reason)[:40], "t": self._clock()})
        try:
            self._b.close_position(coid, st["instrument"], pos_side, st["size"])
        except (BrokerError, OrderRefused) as e:        # refused = nothing was sent, but the local and broker views disagree
            refused = isinstance(e, OrderRefused)
            kind = "CLOSE_REFUSED" if refused else "CLOSE_UNKNOWN"
            self._w(self._wal, kind, {"coid": coid, "error": type(e).__name__})
            m = Mismatch(MismatchClass.UNKNOWN_STATE, coid, "close refused by the broker port" if refused else "close outcome unknown")
            self._halt_now([m])
            return {"coid": coid, "state": kind + "_HALTED", "mismatches": [m.to_dict()]}
        self.record_close(coid)
        mm = self.reconcile_now()
        return {"coid": coid, "state": "CLOSED", "mismatches": [m.to_dict() for m in mm]}

    def record_close(self, coid):
        """Bookkeeping only (an exit module reports that the broker closed it). Sends nothing."""
        self._w(self._wal, "CLOSED", {"coid": coid, "t": self._clock()})

    # ------------------------------------------------------------------ reconcile (EX-2)
    def reconcile_now(self):
        now = self._clock()
        for c, v in self._states().items():                        # intents with no confirmed result
            if v["state"] in ("INTENT", "SUBMIT_UNKNOWN"):
                try:
                    found = self._b.find_order(c)
                except Exception:
                    found = "ERROR"
                if found not in (None, "ERROR"):
                    self._w(self._wal, "ADOPTED", {"coid": c, "t": now})
        pending = [c for c, v in self._states().items() if v["state"] in ("INTENT", "SUBMIT_UNKNOWN")]
        snap = take_snapshot(self._b, now)
        mm = reconcile(self._live(), self._local_positions(), snap, self._cfg, now, set(self._states()))
        mm = list(mm) + [Mismatch(MismatchClass.UNKNOWN_STATE, c, "unresolved intent") for c in pending]
        self._w(self._wal, "RECONCILE", {"t": now, "ok": not mm, "classes": sorted({m.kind.value for m in mm})})
        if mm:
            self._last_ok = None
            self._halt_now(mm)
        else:
            self._last_ok = now
            self._record_costs(snap)
        return mm

    def tick(self, interval_s):
        """Timer entry point: reconcile when the last run is older than interval_s."""
        if self._last_ok is None or self._clock() - self._last_ok >= interval_s:
            return self.reconcile_now()
        return []

    def positions_agree(self) -> bool:
        """Feeds AccountState.positions_agree for the risk manager (RM-8)."""
        return (not self.halted()) and self._last_ok is not None and (self._clock() - self._last_ok) <= self._max_age

    # ------------------------------------------------------------------ realised cost (EX-9)
    def _record_costs(self, snap):
        done = set()
        import json
        for ln in declog._read(self._costs):
            done.add(json.loads(ln)["data"]["trade_id"])
        live = {i["coid"]: i for i in self._live()}
        for t in snap.trades:
            i = live.get(t.client_order_id)
            if i is None or t.trade_id in done:
                continue
            sign = 1 if i["side"] == "BUY" else -1
            slip = (Decimal(t.price) - Decimal(i["expected_price"])) * sign      # positive = worse than intended
            self._w(self._costs, "cost", {"trade_id": t.trade_id, "coid": t.client_order_id, "instrument": t.instrument,
                                          "expected_price": i["expected_price"], "fill_price": t.price,
                                          "slippage_price": format(slip, "f"), "commission": t.commission, "swap": t.swap})
            done.add(t.trade_id)
