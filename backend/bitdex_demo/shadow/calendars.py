"""Expected-bar rules (F-S4). A calendar maps (instrument, previous bar open time) to the next expected open time.
The real rules MUST be copied from the development build and confirmed; these two are generic examples only."""
from __future__ import annotations
from datetime import datetime, timezone, timedelta

DAY = 86400.0


def continuous_daily(instrument, prev_t):
    """24/7 instruments: a bar every day."""
    return prev_t + DAY


def fx_weekday_daily(instrument, prev_t):
    """Weekday-only instruments: Saturday and Sunday open times are skipped (Friday -> Monday)."""
    d = datetime.fromtimestamp(prev_t, timezone.utc) + timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.timestamp()
