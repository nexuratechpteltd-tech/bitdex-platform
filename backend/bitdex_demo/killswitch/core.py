"""Kill switch core: owner (single writer) and reader (read-only consumer).

Plan references: KS-1 .. KS-9 (BITDEX demo-readiness plan v2, section 11).

* The reader class has no write methods and fails SAFE: anything other than a
  fully verified, fresh, OK state is reported as TRIPPED (KS-2, KS-7).
* Only the owner can trip, heartbeat or reset. A reset needs a ticket signed
  with a secret that lives outside the repository and outside agent reach
  (KS-4). The bridge is not a channel: nothing here reads bridge messages.
* A trip blocks entries and order submission. It never closes positions; a
  close is a human decision (KS-6).
* OS-level separation (a different system user for the owner, KS-1) is a
  deployment step that this library cannot perform. See README.md.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol

from . import triplog

SCHEMA = 1
DEFAULT_MAX_HEARTBEAT_AGE = 30.0  # KS-7 proposed limit, seconds
FUTURE_SKEW = 5.0
STATE_FILE = "state.json"
LOG_FILE = "trip_log.jsonl"
LOCK_FILE = "owner.lock"
AUX_FILE = "aux_events.jsonl"  # NOT part of the hash chain: rejected resets and alert failures

# Accounts that can never be allow-listed by configuration alone.
NEVER_ALLOW_ACCOUNTS = frozenset({"16000629657", "17000109575"})


class KillSwitchError(Exception):
    pass


class OwnerAlreadyRunning(KillSwitchError):
    pass


class LogTampered(KillSwitchError):
    pass


class ResetRejected(KillSwitchError):
    pass


class Alerter(Protocol):
    def send(self, payload: dict) -> None: ...


@dataclass(frozen=True)
class Verdict:
    tripped: bool
    reasons: tuple = ()
    seq: int = 0
    log_head: str = ""

    def __bool__(self) -> bool:  # truthiness == "is tripped"
        return self.tripped


def _digest(fields: dict) -> str:
    return hashlib.sha256(triplog.canonical(fields)).hexdigest()


def _atomic_write_json(path: str, obj: dict) -> None:
    tmp = f"{path}.tmp.{os.getpid()}"
    data = json.dumps(obj, sort_keys=True).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    dfd = os.open(os.path.dirname(path) or ".", os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _state_fields(state: str, seq: int, head: str, hb: float, reason: str) -> dict:
    return {"schema": SCHEMA, "state": state, "seq": seq, "log_head": head,
            "heartbeat_epoch": round(hb, 3), "owner_pid": os.getpid(), "reason": str(reason)[:500]}


# ----------------------------------------------------------------------------
# Reset tickets (KS-4)
# ----------------------------------------------------------------------------
def _ticket_mac(secret: bytes, seq: int, head: str, reason: str, nonce: str, expires: float) -> str:
    msg = f"{seq}|{head}|{reason}|{nonce}|{round(expires, 3)}".encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def make_reset_ticket(secret: bytes, seq: int, log_head: str, reason: str, ttl_seconds: float = 300.0,
                      now: Optional[float] = None) -> dict:
    """Run by the human on their own machine. Bound to the current seq and log head."""
    if not reason or not reason.strip():
        raise ValueError("a reset needs a reason")
    now = time.time() if now is None else now
    nonce = os.urandom(8).hex()
    expires = now + ttl_seconds
    return {"seq": seq, "log_head": log_head, "reason": reason, "nonce": nonce, "expires": round(expires, 3),
            "mac": _ticket_mac(secret, seq, log_head, reason, nonce, expires)}


def load_secret(path: str) -> bytes:
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise KillSwitchError("secret file must not be readable by group or others (mode 0600)")
    with open(path, "rb") as fh:
        secret = fh.read().strip()
    if len(secret) < 16:
        raise KillSwitchError("secret too short")
    return secret


# ----------------------------------------------------------------------------
# Reader (consumers: strategy, risk, execution, shadow harness)
# ----------------------------------------------------------------------------
class KillSwitchReader:
    """Read-only view. Has no way to change the state."""

    def __init__(self, directory: str, clock: Callable[[], float] = time.time,
                 max_heartbeat_age: float = DEFAULT_MAX_HEARTBEAT_AGE):
        self._dir = directory
        self._clock = clock
        self._max_age = float(max_heartbeat_age)

    def verdict(self) -> Verdict:
        reasons = []
        seq, head = 0, ""
        try:
            with open(os.path.join(self._dir, STATE_FILE), "rb") as fh:
                raw = fh.read()
            st = json.loads(raw.decode("utf-8"))
            if not isinstance(st, dict):
                raise ValueError("not an object")
            digest = st.pop("digest")
            if _digest(st) != digest:
                return Verdict(True, ("STATE_DIGEST_MISMATCH",))
            if st["schema"] != SCHEMA or st["state"] not in ("OK", "TRIPPED"):
                return Verdict(True, ("STATE_SCHEMA_INVALID",))
            seq, head = int(st["seq"]), str(st["log_head"])
            hb = float(st["heartbeat_epoch"])
        except FileNotFoundError:
            return Verdict(True, ("STATE_MISSING",))
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
            return Verdict(True, ("STATE_UNREADABLE_OR_CORRUPT",))

        chain = triplog.verify_chain(os.path.join(self._dir, LOG_FILE))
        if not chain.ok:
            reasons.append(f"LOG_INVALID:{chain.error}")
        else:
            if chain.last_seq != seq or chain.head != head:
                reasons.append("STATE_LOG_MISMATCH")
            if chain.derived_state != st["state"]:
                reasons.append("STATE_DISAGREES_WITH_LOG")
        now = self._clock()
        age = now - hb
        if age > self._max_age:
            reasons.append("HEARTBEAT_STALE")
        if age < -FUTURE_SKEW:
            reasons.append("HEARTBEAT_IN_FUTURE")
        if st["state"] == "TRIPPED":
            reasons.append("STATE_TRIPPED:" + str(st.get("reason", ""))[:120])
        return Verdict(bool(reasons), tuple(reasons), seq, head)

    def is_tripped(self) -> bool:
        return self.verdict().tripped


# ----------------------------------------------------------------------------
# Owner (single process; the only writer)
# ----------------------------------------------------------------------------
class KillSwitchOwner:
    def __init__(self, directory: str, clock: Callable[[], float] = time.time,
                 alerter: Optional[Alerter] = None, secret: Optional[bytes] = None, source: str = "owner"):
        self._dir = directory
        self._clock = clock
        self._alerter = alerter
        self._secret = secret
        self._source = source
        self._lock_fd: Optional[int] = None
        self.last_alert_error: Optional[str] = None
        self._state = "TRIPPED"
        self._reason = "not started"
        self._seq = 0
        self._head = triplog.GENESIS

    # paths -------------------------------------------------------------
    @property
    def _state_path(self) -> str:
        return os.path.join(self._dir, STATE_FILE)

    @property
    def _log_path(self) -> str:
        return os.path.join(self._dir, LOG_FILE)

    # lifecycle ---------------------------------------------------------
    def start(self) -> None:
        os.makedirs(self._dir, mode=0o755, exist_ok=True)
        fd = os.open(os.path.join(self._dir, LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise OwnerAlreadyRunning("another owner holds the lock")
        self._lock_fd = fd
        if not os.path.exists(self._log_path) or os.path.getsize(self._log_path) == 0:
            self._append("INIT", "first start: reset ticket required")
        else:
            chain = triplog.verify_chain(self._log_path)
            if not chain.ok:
                self._write_state_tripped_best_effort("LOG_TAMPERED")
                raise LogTampered(chain.error or "invalid log")
            if chain.derived_state == "OK":
                self._append("TRIP", "owner restarted: reset ticket required")
            else:
                self._sync_from_log(chain)
        self._write_state()

    def stop(self) -> None:
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    # internals ---------------------------------------------------------
    def _sync_from_log(self, chain: triplog.ChainResult) -> None:
        self._state = chain.derived_state or "TRIPPED"
        self._seq, self._head = chain.last_seq, chain.head
        self._reason = "resumed from log"

    def _append(self, event: str, reason: str, extra: Optional[dict] = None) -> dict:
        entry = triplog.append_entry(self._log_path, event, self._clock(), reason, self._source, extra)
        self._seq, self._head = entry["seq"], entry["hash"]
        if event in triplog.STATE_EVENTS:
            self._state = triplog.STATE_EVENTS[event]
            self._reason = reason
        return entry

    def _write_state(self) -> None:
        fields = _state_fields(self._state, self._seq, self._head, self._clock(), self._reason)
        fields["digest"] = _digest(fields)
        _atomic_write_json(self._state_path, fields)

    def _write_state_tripped_best_effort(self, reason: str) -> None:
        try:
            fields = _state_fields("TRIPPED", self._seq, self._head, self._clock(), reason)
            fields["digest"] = _digest(fields)
            _atomic_write_json(self._state_path, fields)
        except OSError:
            pass

    def _alert(self, payload: dict) -> None:
        if self._alerter is None:
            return
        try:
            self._alerter.send(payload)
        except Exception as exc:  # an alert failure must never block a trip
            self.last_alert_error = f"{type(exc).__name__}"
            self._aux("ALERT_FAILED", self.last_alert_error)

    def _aux(self, event: str, detail: str) -> None:
        """Side record that must not move the chain head (a ticket is bound to the head)."""
        try:
            line = json.dumps({"ts": round(self._clock(), 3), "event": event, "detail": str(detail)[:200]}) + "\n"
            fd = os.open(os.path.join(self._dir, AUX_FILE), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(fd, line.encode("utf-8"))
            finally:
                os.close(fd)
        except OSError:
            pass

    # public API --------------------------------------------------------
    def heartbeat(self) -> None:
        self._require_started()
        self._write_state()

    def trip(self, reason: str, source: Optional[str] = None) -> None:
        """Idempotent. Always lands in the log, the state and an out-of-band alert."""
        self._require_started()
        if self._state != "TRIPPED":
            self._append("TRIP", reason, {"by": source or self._source})
        self._write_state()
        self._alert({"event": "KILL_SWITCH_TRIPPED", "reason": reason, "seq": self._seq,
                     "log_head": self._head, "ts": self._clock()})

    def request_reset(self, ticket: object) -> None:
        """Only a valid human-signed ticket resets. Anything else is rejected and logged."""
        self._require_started()
        try:
            self._verify_ticket(ticket)
        except ResetRejected as exc:
            self._aux("RESET_REJECTED", str(exc))
            raise
        reason = str(ticket["reason"])  # type: ignore[index]
        self._append("RESET", reason, {"nonce": ticket["nonce"]})  # type: ignore[index]
        self._write_state()
        self._alert({"event": "KILL_SWITCH_RESET", "reason": reason, "seq": self._seq,
                     "log_head": self._head, "ts": self._clock()})

    def status(self) -> dict:
        return {"state": self._state, "seq": self._seq, "log_head": self._head, "reason": self._reason}

    def _require_started(self) -> None:
        if self._lock_fd is None:
            raise KillSwitchError("owner not started")

    def _verify_ticket(self, ticket: object) -> None:
        if self._secret is None:
            raise ResetRejected("no reset secret configured")
        if self._state != "TRIPPED":
            raise ResetRejected("not tripped")
        if not isinstance(ticket, dict):
            raise ResetRejected("ticket malformed")
        try:
            seq, head = int(ticket["seq"]), str(ticket["log_head"])
            reason, nonce = str(ticket["reason"]), str(ticket["nonce"])
            expires, mac = float(ticket["expires"]), str(ticket["mac"])
        except (KeyError, TypeError, ValueError):
            raise ResetRejected("ticket malformed")
        if not reason.strip():
            raise ResetRejected("reason required")
        want = _ticket_mac(self._secret, seq, head, reason, nonce, expires)
        if not hmac.compare_digest(want, mac):
            raise ResetRejected("bad signature")
        if seq != self._seq or head != self._head:
            raise ResetRejected("stale or replayed ticket")
        if self._clock() > expires:
            raise ResetRejected("ticket expired")
