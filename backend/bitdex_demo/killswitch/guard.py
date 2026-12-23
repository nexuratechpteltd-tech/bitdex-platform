"""Consumer-side guard (plan KS-6). Used by strategy, risk, execution, shadow code.

A tripped or unverifiable switch blocks new entries and order submission.
It does NOT close positions: a close is reported as needing a human decision.
Unknown actions are denied (fail closed).
"""
from __future__ import annotations

from dataclasses import dataclass

from .core import KillSwitchReader, Verdict

BLOCKED_WHEN_TRIPPED = frozenset({"ENTRY", "ORDER_SUBMIT"})
HUMAN_DECISION_WHEN_TRIPPED = frozenset({"CLOSE"})
ALL_ACTIONS = BLOCKED_WHEN_TRIPPED | HUMAN_DECISION_WHEN_TRIPPED | frozenset({"READ_ONLY"})


class KillSwitchTripped(Exception):
    def __init__(self, verdict: Verdict, action: str):
        super().__init__(f"kill switch tripped; {action} denied: {', '.join(verdict.reasons)[:200]}")
        self.verdict = verdict
        self.action = action


@dataclass(frozen=True)
class Decision:
    allowed: bool
    action: str
    human_decision_required: bool = False
    reasons: tuple = ()


class Guard:
    def __init__(self, reader: KillSwitchReader):
        self._reader = reader

    def permit(self, action: str) -> Decision:
        if action not in ALL_ACTIONS:
            return Decision(False, str(action), False, ("UNKNOWN_ACTION",))
        v = self._reader.verdict()
        if action == "READ_ONLY":
            return Decision(True, action)
        if not v.tripped:
            return Decision(True, action)
        return Decision(False, action, action in HUMAN_DECISION_WHEN_TRIPPED, v.reasons)

    def require(self, action: str) -> None:
        d = self.permit(action)
        if not d.allowed:
            raise KillSwitchTripped(self._reader.verdict(), action)
