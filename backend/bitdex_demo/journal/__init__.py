"""Trade journal and review report for demo practice (stdlib only, offline, not imported by any service).
Every demo trade is recorded with its reason, and the review turns the record into numbers and plain-language flags,
refusing to draw conclusions from too few trades."""
from .journal import JournalError, Trade, TradeJournal
from .review import MIN_TRADES_FOR_CONCLUSIONS, build_review, render_text

__all__ = ["JournalError", "Trade", "TradeJournal", "MIN_TRADES_FOR_CONCLUSIONS", "build_review", "render_text"]
