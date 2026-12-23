# BITDEX kill switch (plan v2 section 11, W5)

Stdlib-only library. Nothing here places orders, talks to a broker or network, reads credentials,
imports `app.*`, or sets `REAL_TRADING_PERMANENTLY_LOCKED` (a test enforces each of these).

## What it does
- `KillSwitchOwner` is the only writer. State file + hash-chained trip log. First start and every owner restart are TRIPPED.
- `KillSwitchReader` is read-only and fails safe: missing/corrupt/stale/future-dated/inconsistent state is TRIPPED.
- `Guard` blocks ENTRY and ORDER_SUBMIT when tripped; CLOSE is reported as needing a human decision; unknown actions are denied.
- `Watcher` + `TriggerEvaluator` trip on: lock constant not literally True (parsed with `ast`, never imported),
  experiment lock `authorized` not false, HOLDOUT_APPROVED.token present, frozen-file hash mismatch, manual stop,
  drawdown-halt flag, execution-mismatch flag, stale data feed, and any check that raises.
- `AccountGuard` trips on an account not on the allow-list. The real and customer accounts are hard-denied even if listed.
- Reset needs an HMAC ticket made by the human with a secret file (mode 0600) kept OUTSIDE the repo. Tickets are bound to the
  current seq and log head, expire, and cannot be replayed. Rejected attempts go to `aux_events.jsonl` and do not move the chain.

## What it does NOT do (honest limits)
- KS-1: real separation needs the owner to run as a different system user with the state directory read-only to others.
  That is a deployment step needing root and approval. Until then a process with write access to the directory can forge both
  state and log consistently. Detection of partial forgery is tested; full forgery is only detectable against an outside anchor.
- KS-8: only a local file alert sink exists. A network channel needs approval (network, credentials). Alerts carry the log head hash.
- T-K9: risk manager and shadow harness do not exist yet; a generic consumer stands in.
- Nothing is wired into any running service. Importing it from a service is a separate, approved change.
