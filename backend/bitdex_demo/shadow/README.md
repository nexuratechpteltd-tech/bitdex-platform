# bitdex_demo.shadow (DEV-04)

Offline shadow replay harness, plan v2 section 10 (SH-1..SH-10). Strategy-agnostic. Stdlib only. No order path,
no network, no broker. Not imported by any service. Standalone: it only imports `bitdex_demo.risk`.

* Strategy interface: `on_bar(view, position) -> Enter | Exit | None`. `view` is a copy of the closed bars up to now.
* Signals become `Intent`s and go through `RiskManager.decide_batch`; exits are never blocked.
* Fills: next bar open (ask for buys, bid for sells) with 0.02 ATR slippage per fill; stops are gap-aware.
* Log: hash-chained `shadow_log.jsonl`; one `cycle` entry per close time with inputs, decisions, fills, trades, book,
  strategy file SHA256 and risk config SHA256. A restart rebuilds the book from the last entry.
* Refuses holdout dates (>= 2024-01-01) unless the token file exists. It never creates the token.

Not covered (needs Engine A code and data, or a live run): T-S2 (122-trade reproduction), T-S10, live feeds, the real
FX calendar (`calendars.py` holds generic examples that MUST be checked against the development build), the 30-day run.
Known limits: a crash between the risk manager's own log write and the shadow log write can leave one extra line in the
risk log for that bar; exits use the strategy-supplied ATR for slippage; stops fill on bid-side bar values only.
