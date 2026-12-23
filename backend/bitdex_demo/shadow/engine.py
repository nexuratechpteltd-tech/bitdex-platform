"""Shadow replay engine (plan v2 section 10, SH-1..SH-10). Offline, in-process, stdlib only, no order path.

One cycle = all closed bars that share the same close time. Per cycle, in this order:
  1 kill switch is read (SH-10); 2 bars are validated (closed, finite, in order, no gap); 3 pending entries and exits
  from the previous cycle fill at this bar's open +/- slippage; 4 stops are checked against this bar; 5 mark to market;
  6 the strategy sees ONLY closed bars up to now; 7 entries go through the risk manager, exits are never blocked.
Authoritative state is the hash-chained shadow log: a restart rebuilds the book from its last 'cycle' entry (SH-7),
so a bar can neither be decided twice nor skipped."""
from __future__ import annotations
import hashlib, json, math, os, time
from collections import defaultdict

from ..risk import AccountState, Intent, Position, Reason, declog
from .types import Bar, Enter, Exit, OpenPosition
from .calendars import continuous_daily

HOLDOUT_START = 1704067200.0      # 2024-01-01T00:00:00Z (sealed holdout, SH-5)
SLIPPAGE_ATR = 0.02               # Engine A 1x slippage per fill (SH-2)


class LookAheadError(Exception):
    pass


class SimClock:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


class ClosedView:
    """Read-only copy of the closed bars up to now. It holds NO later bar, so the future is unreachable through it;
    asking for one raises LookAheadError (T-S3)."""
    __slots__ = ("_b",)

    def __init__(self, bars, upto):
        object.__setattr__(self, "_b", tuple(bars[:upto]))

    def __setattr__(self, k, v):
        raise AttributeError("ClosedView is read-only")

    def __len__(self):
        return len(self._b)

    def __getitem__(self, i):
        n = len(self._b)
        if isinstance(i, slice):
            if (i.stop is not None and i.stop > n) or (i.start is not None and i.start > n):
                raise LookAheadError("slice beyond the current closed bar")
            return self._b[i]
        if i >= n or i < -n:
            raise LookAheadError("index beyond the current closed bar")
        return self._b[i]

    def __iter__(self):
        return iter(self._b)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def holdout_refused(bars, token_path):
    """SH-5: True if any bar reaches the holdout and the approval token does not exist. Never creates the token."""
    reaches = any(b.t >= HOLDOUT_START or b.t_close > HOLDOUT_START for b in bars)
    return reaches and not (token_path and os.path.exists(token_path))


def _safe(d):
    """Rejected bars may hold NaN or inf, which the canonical log refuses: record them as text instead."""
    return {k: (v if not isinstance(v, float) or math.isfinite(v) else repr(v)) for k, v in d.items()}


class Halt(Exception):
    pass


class Shadow:
    def __init__(self, risk, kill_reader, log_dir, strategy, strategy_id, strategy_file, clock,
                 token_path=None, calendar=continuous_daily, slippage_atr=SLIPPAGE_ATR,
                 stale_after_s=300.0, rt=time.time):
        if not isinstance(clock, SimClock):
            raise ValueError("clock must be the SimClock shared with the RiskManager")
        if risk._clock is not clock:
            raise ValueError("the RiskManager must be built with the same SimClock")
        self.risk, self.kill, self.strat, self.sid = risk, kill_reader, strategy, strategy_id
        self.clock, self.token, self.cal, self.slip = clock, token_path, calendar, slippage_atr
        self.dir, self._rt, self.stale_after = log_dir, rt, stale_after_s
        os.makedirs(log_dir, exist_ok=True)
        self.log = os.path.join(log_dir, "shadow_log.jsonl")
        self.alerts = os.path.join(log_dir, "shadow_alerts.jsonl")
        self.hb = os.path.join(log_dir, "shadow_heartbeat.json")
        self.strategy_sha = sha256_file(strategy_file)
        self.config_sha = risk.cfg.sha256 if risk.cfg else None
        self.halted, self.halt_reason = False, None
        ok, n, head, err = declog.verify_log(self.log)
        if not ok:
            raise ValueError("shadow log is corrupt: " + str(err))
        self.hist = defaultdict(list)       # instrument -> closed bars (in memory; the feed re-supplies them on restart)
        self.last_t = {}                    # instrument -> open time of the last processed bar
        self.book = {"positions": {}, "pending": {}, "realised_r": 0.0, "peak_r": 0.0, "day": None,
                     "day_start_r": 0.0, "trades": [], "n_cycles": 0, "prev_atr": {}}
        self.cycle_done_t = None
        self._restore()

    # ------------------------------------------------------------------ log / alerts / state
    def _alert(self, kind, detail):
        try:
            fd = os.open(self.alerts, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
            try:
                os.write(fd, (json.dumps({"kind": kind, "detail": detail, "t_sim": self.clock.t}, sort_keys=True) + "\n").encode())
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass            # an alert that cannot be written must never mask the halt that caused it

    def _append(self, kind, data):
        """Every log line is either written or the harness halts: there is no silent drop (F-S7, T-S9)."""
        try:
            return declog.append(self.log, kind, data)
        except OSError as e:
            self._halt("LOG_WRITE_FAILED:" + str(e.errno))
            raise Halt(self.halt_reason)

    def _halt(self, reason):
        self.halted, self.halt_reason = True, reason
        self._alert("HALT", reason)

    def _restore(self):
        last = None
        for ln in declog._read(self.log):
            e = json.loads(ln)
            if e["kind"] == "cycle":
                last = e["data"]
        if last:
            self.book = last["book"]
            self.last_t = dict(last["last_t"])
            self.cycle_done_t = last["t_close"]

    def heartbeat(self):
        tmp = self.hb + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"rt": self._rt(), "t_sim": self.clock.t, "halted": self.halted}, f)
            f.flush(); os.fsync(f.fileno())
        os.replace(tmp, self.hb)

    @staticmethod
    def watchdog_stale(hb_path, now, max_age):
        try:
            with open(hb_path) as f:
                return (now - json.load(f)["rt"]) > max_age
        except Exception:
            return True     # missing or unreadable heartbeat counts as stale

    # ------------------------------------------------------------------ bar acceptance
    def _accept(self, b):
        """Returns (ok, event). Events are logged, never silently dropped."""
        if not isinstance(b, Bar) or not b.valid():
            return False, "BAR_INVALID"
        if not b.closed:
            return False, "BAR_NOT_CLOSED"
        last = self.last_t.get(b.instrument)
        if last is not None:
            if b.t == last:
                prev = self.hist[b.instrument][-1] if self.hist[b.instrument] else None
                if prev is not None and prev.to_dict() != b.to_dict():
                    return False, "BAR_REVISED"
                return False, "BAR_DUPLICATE"
            if b.t < last:
                return False, "BAR_OUT_OF_ORDER"
        return True, None

    # ------------------------------------------------------------------ fills
    def _fill_price(self, pos_dir, b, atr, entering):
        buy = (pos_dir == "LONG") == entering          # entering long or exiting short buys at the ask
        return (b.ask_o + self.slip * atr) if buy else (b.o - self.slip * atr)

    def _close(self, p, price, t, why, trades):
        r = ((price - p.entry_price) if p.direction == "LONG" else (p.entry_price - price)) / p.stop_distance
        trades.append({"instrument": p.instrument, "direction": p.direction, "entry_t": p.entry_t,
                       "entry_price": p.entry_price, "exit_t": t, "exit_price": price, "r": r,
                       "reason": why, "risk_usd": p.risk_usd, "size": p.size})
        self.book["realised_r"] += r
        del self.book["positions"][p.instrument]

    def _unrealised(self, closes):
        u = 0.0
        for inst, d in self.book["positions"].items():
            p = OpenPosition.from_dict(d)
            c = closes.get(inst, p.entry_price)
            u += (((c - p.entry_price) if p.direction == "LONG" else (p.entry_price - c)) / p.stop_distance)
        return u

    # ------------------------------------------------------------------ one cycle
    def step(self, bars):
        """bars: list of Bar sharing one close time. Returns the cycle log record (dict)."""
        if self.halted:
            raise Halt(self.halt_reason)
        # SH-10: the kill switch is read first, every cycle. Anything but a clean 'not tripped' stops decisions.
        try:
            tripped = bool(self.kill.verdict().tripped)
        except Exception:
            tripped = True
        if tripped:
            self._halt("KILL_SWITCH")
            self._append("halt", {"reason": "KILL_SWITCH", "t_sim": self.clock.t})
            raise Halt("KILL_SWITCH")
        events, accepted = [], []
        for b in sorted(bars, key=lambda x: x.instrument):
            ok, ev = self._accept(b)
            if not ok:
                events.append({"event": ev, "instrument": getattr(b, "instrument", None),
                               "bar": _safe(b.to_dict()) if isinstance(b, Bar) else None})
                self._alert(ev, getattr(b, "instrument", None))
            else:
                accepted.append(b)
        if not accepted:
            rec = {"t_close": None, "events": events, "decisions": []}
            self._append("rejected", rec)
            return rec
        tc = accepted[0].t_close
        if any(b.t_close != tc for b in accepted):
            raise ValueError("a cycle must contain bars with one close time")
        self.clock.t = tc
        gap_inst = set()
        for b in accepted:
            last = self.last_t.get(b.instrument)
            exp = self.cal(b.instrument, last) if last is not None else None
            if exp is not None and b.t != exp:
                events.append({"event": "BAR_MISSING", "instrument": b.instrument,
                               "expected_t": exp, "got_t": b.t})
                self._alert("BAR_MISSING", b.instrument)
                gap_inst.add(b.instrument)
        trades, fills, decisions = [], [], []
        closes = {}
        for b in accepted:
            self.hist[b.instrument].append(b)
            self.last_t[b.instrument] = b.t
            closes[b.instrument] = b.c
        # 3: fills of what was decided in the previous cycle
        for b in accepted:
            inst = b.instrument
            pend = self.book["pending"].pop(inst, None)
            if pend is None:
                continue
            if pend["kind"] == "EXIT" and inst in self.book["positions"]:
                p = OpenPosition.from_dict(self.book["positions"][inst])
                xa = pend.get("atr") or p.atr
                px = self._fill_price(p.direction, b, xa, entering=False)
                fills.append({"instrument": inst, "kind": "EXIT", "t": b.t, "price": px, "side_atr": xa})
                self._close(p, px, b.t, pend["reason"], trades)
            elif pend["kind"] == "ENTER" and inst not in self.book["positions"] and inst not in gap_inst:
                px = self._fill_price(pend["direction"], b, pend["atr"], entering=True)
                sd = pend["stop_distance"]
                stop = px - sd if pend["direction"] == "LONG" else px + sd
                pos = OpenPosition(inst, pend["group"], pend["direction"], b.t, px, stop, sd, pend["atr"],
                                   pend["size"], pend["risk_usd"])
                self.book["positions"][inst] = pos.to_dict()
                fills.append({"instrument": inst, "kind": "ENTER", "t": b.t, "price": px, "atr": pend["atr"]})
        # 4: stops against this bar (gap-aware), then 5: mark to market
        for b in accepted:
            d = self.book["positions"].get(b.instrument)
            if d is None:
                continue
            p = OpenPosition.from_dict(d)
            # slippage ATR on a stop fill: the previous bar's ATR when the strategy supplies it, else the entry ATR
            sa = self.book.get("prev_atr", {}).get(b.instrument) or p.atr
            sh_high = b.ask_h if b.ask_h is not None else b.h      # a short stop is hit by the ASK high when known
            if p.direction == "LONG" and b.l <= p.stop_price:
                px = min(b.o, p.stop_price) - self.slip * sa
            elif p.direction == "SHORT" and sh_high >= p.stop_price:
                px = max(b.ask_o, p.stop_price) + self.slip * sa
            else:
                continue
            fills.append({"instrument": b.instrument, "kind": "STOP", "t": b.t, "price": px, "side_atr": sa})
            self._close(p, px, b.t, "STOP", trades)
        equity = self.book["realised_r"] + self._unrealised(closes)
        day = time.strftime("%Y-%m-%d", time.gmtime(tc))
        if self.book["day"] != day:
            self.book["day"], self.book["day_start_r"] = day, equity
        self.book["peak_r"] = max(self.book["peak_r"], equity)
        # 6/7: strategy sees closed bars only; entries are risk-gated, exits are not
        intents, meta = [], {}
        for b in sorted(accepted, key=lambda x: x.instrument):
            inst = b.instrument
            view = ClosedView(self.hist[inst], len(self.hist[inst]))
            cur = OpenPosition.from_dict(self.book["positions"][inst]) if inst in self.book["positions"] else None
            atr_fn = getattr(self.strat, "atr_of", None)
            if atr_fn is not None:
                av = atr_fn(view)
                if av is not None and math.isfinite(av) and av > 0:
                    self.book.setdefault("prev_atr", {})[inst] = av
            if inst in self.book["pending"]:
                continue
            try:
                act = self.strat.on_bar(view, cur)
            except LookAheadError as e:
                self._halt("LOOKAHEAD:" + str(e))
                self._append("halt", {"reason": "LOOKAHEAD", "instrument": inst, "t_sim": self.clock.t})
                raise Halt(self.halt_reason)
            if isinstance(act, Exit) and cur is not None:
                self.book["pending"][inst] = {"kind": "EXIT", "reason": act.reason, "atr": act.atr}
                decisions.append({"instrument": inst, "action": "EXIT", "risk": None})
            elif isinstance(act, Enter) and cur is None:
                if inst in gap_inst:
                    decisions.append({"instrument": inst, "action": "ENTER_SUPPRESSED_AFTER_GAP", "risk": None})
                    continue
                if not (act.stop_distance > 0 and act.atr > 0 and math.isfinite(act.stop_distance + act.atr)) \
                        or act.direction not in ("LONG", "SHORT"):
                    decisions.append({"instrument": inst, "action": "ENTER_INVALID", "risk": None})
                    continue
                it = Intent(self.sid, inst, act.direction, tc, b.c, tc, act.stop_distance)
                intents.append(it)
                meta[inst] = act
        if intents:
            state = AccountState(True, day, equity - self.book["day_start_r"], max(0.0, self.book["peak_r"] - equity),
                                 True, False, tuple(
                                     Position(i, self._group(i), d["risk_usd"]) for i, d in sorted(self.book["positions"].items())))
            for it, dec in self.risk.decide_batch(intents, state):
                a = meta[it.instrument]
                decisions.append({"instrument": it.instrument, "action": "ENTER", "risk": dec.to_dict()})
                if dec.approve:
                    self.book["pending"][it.instrument] = {"kind": "ENTER", "direction": a.direction, "atr": a.atr,
                                                          "stop_distance": a.stop_distance, "size": dec.size,
                                                          "risk_usd": dec.risk_usd, "group": self._group(it.instrument)}
        self.book["trades"] += trades
        self.book["n_cycles"] += 1
        rec = {"t_close": tc, "inputs": [b.to_dict() for b in accepted], "events": events, "decisions": decisions,
               "fills": fills, "trades": trades, "equity_r": equity, "book": self.book, "last_t": self.last_t,
               "strategy_sha256": self.strategy_sha, "config_sha256": self.config_sha}
        self._append("cycle", rec)
        self.cycle_done_t = tc
        self.heartbeat()
        return rec

    def _group(self, inst):
        return self.risk.cfg.instruments[inst].group

    # ------------------------------------------------------------------ driver
    def replay(self, bars_by_instrument, warmup_only_through=None):
        """Feeds merged bars cycle by cycle. Bars already covered by the log (restart) only rebuild history (SH-7).
        Returns a status string: DONE, REFUSED_HOLDOUT, HALTED:<reason>."""
        allbars = [b for v in bars_by_instrument.values() for b in v]
        if holdout_refused(allbars, self.token):
            self._append("refused", {"reason": "HOLDOUT_DATES_WITHOUT_TOKEN", "first_t": min(b.t for b in allbars)})
            self._alert("HOLDOUT_REFUSED", "no token")
            return "REFUSED_HOLDOUT"
        groups = defaultdict(list)
        for b in allbars:
            groups[b.t_close].append(b)
        try:
            for tc in sorted(groups):
                if self.cycle_done_t is not None and tc <= self.cycle_done_t:
                    for b in groups[tc]:
                        self.hist[b.instrument].append(b)       # history only; no decision, no log line
                    continue
                self.step(groups[tc])
        except Halt as h:
            return "HALTED:" + str(h)
        return "DONE"
