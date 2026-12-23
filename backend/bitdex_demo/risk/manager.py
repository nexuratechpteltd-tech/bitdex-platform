"""Stateful shell around the pure engine: reads the kill switch, re-verifies the config file hash on every
decision, latches the drawdown halt, and logs every decision (inputs + config hash + reason)."""
from __future__ import annotations
import hashlib, json, os, time
from dataclasses import replace
from .types import Decision, Reason, reject, Position, AccountState
from .config import parse_config, read_config_bytes, ConfigError
from .engine import evaluate
from . import declog


class RiskManager:
    def __init__(self, config_path, log_dir, kill_reader, halt_flag_path, clock=time.time):
        self._path, self._dir, self._kill, self._halt = config_path, log_dir, kill_reader, halt_flag_path
        self._clock = clock
        os.makedirs(log_dir, exist_ok=True)
        self._dlog = os.path.join(log_dir, "risk_decisions.jsonl")
        self._clog = os.path.join(log_dir, "risk_config_history.jsonl")
        self.cfg, self.config_error = None, None
        try:
            raw = read_config_bytes(config_path)
            self.cfg = parse_config(raw)
        except (ConfigError, OSError) as e:
            self.config_error = str(e)
        self._log_config_change()

    # RM-9: a changed config hash is logged with old and new hash at startup.
    def _log_config_change(self):
        new = self.cfg.sha256 if self.cfg else None
        old = None
        for ln in declog._read(self._clog):
            old = json.loads(ln)["data"]["new_sha256"]
        ok, _, _, _ = declog.verify_log(self._clog)
        if ok and (new != old or not os.path.exists(self._clog)):
            declog.append(self._clog, "config", {"old_sha256": old, "new_sha256": new, "error": self.config_error, "t": self._clock()})

    def _config_unchanged(self):
        if self.cfg is None:
            return False
        try:
            return hashlib.sha256(read_config_bytes(self._path)).hexdigest() == self.cfg.sha256
        except Exception:
            return False

    def _kill_tripped(self):
        try:
            v = self._kill.verdict()
            return (False if v.tripped is False else True), None
        except Exception:
            return True, Reason.KILL_SWITCH_ERROR

    def _effective_state(self, state):
        if state is None:
            return None
        flag = os.path.lexists(self._halt)
        return replace(state, halt_flag_present=bool(state.halt_flag_present or flag))

    def _latch(self, d, state):
        if d.reason is Reason.DRAWDOWN_HALT and self.cfg and state is not None and state.drawdown_r >= self.cfg.drawdown_halt_r:
            try:
                fd = os.open(self._halt, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
                os.write(fd, b"drawdown halt latched; remove by hand to re-enable\n"); os.close(fd)
            except FileExistsError:
                pass

    def decide(self, intent, state):
        return self._one(intent, state, self._clock())

    def _one(self, intent, state, now):
        tripped, err = self._kill_tripped()
        st = self._effective_state(state)
        ok = self._config_unchanged()
        try:
            d = evaluate(self.cfg, st, intent, now, tripped, ok)
            if err is not None and d.reason is Reason.KILL_SWITCH_TRIPPED:
                d = reject(err)
        except Exception:
            d = reject(Reason.INTERNAL_ERROR)
        self._latch(d, st)
        declog.append(self._dlog, "decision", {
            "intent": intent.to_dict(), "state": st.to_dict() if st is not None else None, "now": now,
            "kill_tripped": tripped, "config_ok": ok, "config_sha256": self.cfg.sha256 if self.cfg else None,
            "decision": d.to_dict()})
        return d

    # RM-12: deterministic order for simultaneous signals; approvals update the book for the next one.
    def decide_batch(self, intents, state):
        now = self._clock()
        out, cur = [], state
        for it in sorted(intents, key=lambda i: (i.signal_time, i.instrument)):
            d = self._one(it, cur, now)
            out.append((it, d))
            if d.approve and cur is not None and self.cfg is not None:
                spec = self.cfg.instruments[it.instrument]
                cur = replace(cur, positions=cur.positions + (Position(it.instrument, spec.group, d.risk_usd),))
        return out
