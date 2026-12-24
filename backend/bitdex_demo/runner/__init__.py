"""One closed-bar cycle of the demo bot: bars in, strategy signals, risk decisions, gateway orders, journal entries.
Stdlib only, no I/O of its own except its small state file. Not imported by any service."""
from .loop import DemoRunner

__all__ = ["DemoRunner"]
