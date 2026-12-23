"""Read-only trigger watcher (plan KS-3, KS-5).

The watcher only READS: the lock constant is parsed from source text with
``ast`` (no import, no execution of project code), lock files and hashes are
read, flags are checked for existence. Nothing here sets REAL_TRADING_PERMANENTLY_LOCKED
or touches experiment_lock.json. A failing check is itself a trigger (fail safe).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .core import KillSwitchOwner, NEVER_ALLOW_ACCOUNTS


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_lock_constant(source_path: str, name: str = "REAL_TRADING_PERMANENTLY_LOCKED") -> Optional[bool]:
    """Return the literal boolean assigned to ``name`` at module level, or None if it
    is absent, assigned more than once, or not a plain True/False literal."""
    with open(source_path, "rb") as fh:
        tree = ast.parse(fh.read())
    values = []
    for node in tree.body:
        targets = []
        value = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        for t in targets:
            if isinstance(t, ast.Name) and t.id == name:
                if isinstance(value, ast.Constant) and isinstance(value.value, bool):
                    values.append(value.value)
                else:
                    values.append(None)
    if len(values) != 1:
        return None
    return values[0]


@dataclass
class TriggerConfig:
    lock_source_path: Optional[str] = None            # file that defines REAL_TRADING_PERMANENTLY_LOCKED
    experiment_lock_path: Optional[str] = None        # JSON with "authorized": false
    holdout_token_path: Optional[str] = None          # must NOT exist
    frozen_hashes: Dict[str, str] = field(default_factory=dict)  # path -> expected sha256
    manual_stop_path: Optional[str] = None            # existence trips
    drawdown_halt_flag_path: Optional[str] = None     # written by the risk manager (RM-7); existence trips
    exec_mismatch_flag_path: Optional[str] = None     # written by execution truth (EX-4); existence trips
    feed_ok_path: Optional[str] = None                # file whose mtime must be recent
    feed_max_age: float = 120.0
    extra_checks: List[Callable[[], Optional[str]]] = field(default_factory=list)  # return reason or None


class TriggerEvaluator:
    def __init__(self, cfg: TriggerConfig, clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self._clock = clock

    def evaluate(self) -> List[str]:
        """Return trigger codes. A check that raises becomes a trigger itself."""
        out: List[str] = []
        checks = [self._lock_constant, self._experiment_lock, self._token, self._frozen, self._flags, self._feed]
        for check in checks:
            try:
                out.extend(check())
            except Exception as exc:
                out.append(f"CHECK_ERROR:{check.__name__}:{type(exc).__name__}")
        for fn in self.cfg.extra_checks:
            try:
                r = fn()
                if r:
                    out.append(f"EXTRA:{r}")
            except Exception as exc:
                out.append(f"CHECK_ERROR:extra:{type(exc).__name__}")
        return out

    def _lock_constant(self) -> List[str]:
        if not self.cfg.lock_source_path:
            return ["LOCK_SOURCE_NOT_CONFIGURED"]
        v = read_lock_constant(self.cfg.lock_source_path)
        return [] if v is True else [f"REAL_TRADING_LOCK_NOT_TRUE:{v!r}"]

    def _experiment_lock(self) -> List[str]:
        if not self.cfg.experiment_lock_path:
            return ["EXPERIMENT_LOCK_NOT_CONFIGURED"]
        with open(self.cfg.experiment_lock_path, "rb") as fh:
            data = json.loads(fh.read().decode("utf-8"))
        return [] if data.get("authorized") is False else ["EXPERIMENT_LOCK_AUTHORIZED_NOT_FALSE"]

    def _token(self) -> List[str]:
        if not self.cfg.holdout_token_path:
            return ["HOLDOUT_TOKEN_PATH_NOT_CONFIGURED"]
        return ["HOLDOUT_TOKEN_PRESENT"] if os.path.lexists(self.cfg.holdout_token_path) else []

    def _frozen(self) -> List[str]:
        bad = []
        for path, want in sorted(self.cfg.frozen_hashes.items()):
            try:
                got = sha256_file(path)
            except OSError:
                bad.append(f"FROZEN_FILE_UNREADABLE:{os.path.basename(path)}")
                continue
            if got != want:
                bad.append(f"FROZEN_HASH_MISMATCH:{os.path.basename(path)}")
        return bad

    def _flags(self) -> List[str]:
        out = []
        for name, p in (("MANUAL_STOP", self.cfg.manual_stop_path), ("DRAWDOWN_HALT", self.cfg.drawdown_halt_flag_path),
                        ("EXECUTION_MISMATCH", self.cfg.exec_mismatch_flag_path)):
            if p and os.path.lexists(p):
                out.append(name)
        return out

    def _feed(self) -> List[str]:
        if not self.cfg.feed_ok_path:
            return []
        age = self._clock() - os.stat(self.cfg.feed_ok_path).st_mtime
        return ["DATA_FEED_STALE"] if age > self.cfg.feed_max_age else []


class Watcher:
    """One cycle: evaluate triggers, trip on any, then heartbeat."""

    def __init__(self, owner: KillSwitchOwner, evaluator: TriggerEvaluator):
        self.owner = owner
        self.evaluator = evaluator

    def run_once(self) -> List[str]:
        codes = self.evaluator.evaluate()
        if codes:
            self.owner.trip("; ".join(codes)[:480], source="watcher")
        else:
            self.owner.heartbeat()
        return codes

    def run_forever(self, interval: float = 5.0, stop: Callable[[], bool] = lambda: False,
                    sleep: Callable[[float], None] = time.sleep) -> None:
        while not stop():
            self.run_once()
            sleep(interval)


class AccountGuard:
    """Allow-list check for the execution layer (KS-3). Empty allow-list denies everything."""

    def __init__(self, owner: KillSwitchOwner, allowed: frozenset = frozenset()):
        self._owner = owner
        self._allowed = frozenset(str(a) for a in allowed)

    def check(self, account_id: object) -> bool:
        acct = str(account_id)
        if acct in NEVER_ALLOW_ACCOUNTS or acct not in self._allowed:
            self._owner.trip(f"ACCOUNT_NOT_ALLOWED:{'hard-denied' if acct in NEVER_ALLOW_ACCOUNTS else 'unlisted'}",
                             source="account_guard")
            return False
        return True
