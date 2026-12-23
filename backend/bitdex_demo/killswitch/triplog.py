"""Append-only, hash-chained trip log (plan KS-9).

Each line is a JSON object. ``hash`` is SHA-256 over the canonical JSON of the
entry without the ``hash`` field, and ``prev`` is the hash of the previous
entry (genesis prev is 64 zeros). Editing, deleting or reordering any line
breaks the chain and is reported by :func:`verify_chain`.

Limits (stated honestly): the chain shows tampering only to someone who
compares against an independent anchor, because anybody who can rewrite the
whole file can recompute every hash. The head hash is therefore included in
every out-of-band alert (KS-8) so an outside copy exists.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from typing import Optional

GENESIS = "0" * 64
STATE_EVENTS = {"INIT": "TRIPPED", "TRIP": "TRIPPED", "RESET": "OK"}


def canonical(obj: dict) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def entry_hash(entry_without_hash: dict) -> str:
    return hashlib.sha256(canonical(entry_without_hash)).hexdigest()


@dataclass(frozen=True)
class ChainResult:
    ok: bool
    entries: int
    head: str
    last_seq: int
    derived_state: Optional[str]
    error: Optional[str] = None
    bad_line: Optional[int] = None


def verify_chain(path: str) -> ChainResult:
    """Read the whole log and verify it. Never raises for bad content."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        return ChainResult(False, 0, GENESIS, 0, None, f"unreadable: {type(exc).__name__}")
    if not raw:
        return ChainResult(False, 0, GENESIS, 0, None, "empty log")
    if not raw.endswith(b"\n"):
        return ChainResult(False, 0, GENESIS, 0, None, "truncated: no final newline")
    prev = GENESIS
    expected_seq = 1
    derived: Optional[str] = None
    count = 0
    for idx, line in enumerate(raw.split(b"\n")[:-1], start=1):
        try:
            entry = json.loads(line.decode("utf-8"))
            if not isinstance(entry, dict):
                raise ValueError("not an object")
            claimed = entry.pop("hash")
            seq = entry["seq"]
            if entry["prev"] != prev:
                return ChainResult(False, count, prev, expected_seq - 1, derived, "prev hash mismatch", idx)
            if seq != expected_seq:
                return ChainResult(False, count, prev, expected_seq - 1, derived, "sequence gap or reorder", idx)
            if entry_hash(entry) != claimed:
                return ChainResult(False, count, prev, expected_seq - 1, derived, "entry hash mismatch", idx)
            event = entry["event"]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            return ChainResult(False, count, prev, expected_seq - 1, derived, f"malformed: {type(exc).__name__}", idx)
        if event in STATE_EVENTS:
            derived = STATE_EVENTS[event]
        prev = claimed
        expected_seq += 1
        count += 1
    return ChainResult(True, count, prev, expected_seq - 1, derived)


def append_entry(path: str, event: str, ts: float, reason: str, source: str, extra: Optional[dict] = None) -> dict:
    """Append one entry (single writer). Returns the full entry including hash."""
    res = verify_chain(path) if os.path.exists(path) and os.path.getsize(path) else None
    if res is not None and not res.ok:
        raise ValueError(f"refusing to append to an invalid log: {res.error}")
    prev = res.head if res else GENESIS
    seq = (res.last_seq if res else 0) + 1
    entry = {"seq": seq, "ts": round(float(ts), 3), "event": event, "reason": str(reason)[:500],
             "source": str(source)[:100], "prev": prev}
    if extra:
        entry["extra"] = extra
    entry["hash"] = entry_hash(entry)
    line = canonical(entry) + b"\n"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)
    return entry
