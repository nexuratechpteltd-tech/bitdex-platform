"""Hash-chained decision log (RM-10) and replay. Each entry holds every input needed to recompute the decision."""
from __future__ import annotations
import hashlib, json, os
from .types import Intent, AccountState, Decision
from .engine import evaluate

GENESIS = "0" * 64


def _canon(o):
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _hash(prev, body):
    return hashlib.sha256((prev + _canon(body)).encode()).hexdigest()


def _read(path):
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [ln for ln in f.read().split("\n") if ln]


def verify_log(path):
    """Returns (ok, entries, head, error)."""
    prev, n = GENESIS, 0
    for ln in _read(path):
        try:
            e = json.loads(ln)
            body = {k: e[k] for k in ("seq", "kind", "data")}
            if e["prev"] != prev or e["seq"] != n or e["hash"] != _hash(prev, body):
                return False, n, prev, f"chain broken at line {n + 1}"
        except Exception:
            return False, n, prev, f"unreadable entry at line {n + 1}"
        prev, n = e["hash"], n + 1
    return True, n, prev, None


def append(path, kind, data):
    ok, n, head, err = verify_log(path)
    if not ok:
        raise ValueError("refusing to append to an invalid log: " + str(err))
    body = {"seq": n, "kind": kind, "data": data}
    e = dict(body, prev=head, hash=_hash(head, body))
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
    try:
        os.write(fd, (_canon(e) + "\n").encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    return e["hash"]


def replay_log(path, cfg):
    """Re-evaluates every logged decision with the same config. Returns (ok, checked, mismatches)."""
    ok, _, _, err = verify_log(path)
    if not ok:
        return False, 0, [err]
    checked, bad = 0, []
    for ln in _read(path):
        e = json.loads(ln)
        if e["kind"] != "decision":
            continue
        d = e["data"]
        if d["config_sha256"] != cfg.sha256:
            bad.append(f"seq {e['seq']}: config hash not available for replay")
            continue
        st = AccountState.from_dict(d["state"]) if d["state"] is not None else None
        got = evaluate(cfg, st, Intent.from_dict(d["intent"]), d["now"], d["kill_tripped"], d["config_ok"])
        checked += 1
        if got.to_dict() != d["decision"]:
            bad.append(f"seq {e['seq']}: logged {d['decision']['reason']} but replay gives {got.reason.value}")
    return (not bad), checked, bad
