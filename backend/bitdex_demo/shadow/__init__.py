"""BITDEX shadow replay harness (plan v2 section 10, SH-1..SH-10). Offline and in-process only: no order path,
no network, no broker. Strategy-agnostic: a strategy is any object with on_bar(view, position) -> Enter | Exit | None."""
from .types import Bar, Enter, Exit, OpenPosition
from .engine import (Shadow, SimClock, ClosedView, LookAheadError, Halt, holdout_refused,
                     sha256_file, HOLDOUT_START, SLIPPAGE_ATR)
from .scan import scan_source, scan_paths, scan_package_dir
from .report import drift_report, can_read_result
from . import calendars

__all__ = ["Bar", "Enter", "Exit", "OpenPosition", "Shadow", "SimClock", "ClosedView", "LookAheadError", "Halt",
           "holdout_refused", "sha256_file", "HOLDOUT_START", "SLIPPAGE_ATR",
           "scan_source", "scan_paths", "scan_package_dir", "drift_report", "can_read_result", "calendars"]
