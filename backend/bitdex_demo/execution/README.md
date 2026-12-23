# BITDEX execution truth (plan v2 section 13, EX-1..EX-12, W7)

Stdlib-only, in-process only. **There is no real broker adapter here.** `BrokerPort` is an interface and `MockBroker` is test-only.
`trader_api_adapter.py` is not imported, read or modified (EX-12; the frozen-file hash trigger in the kill switch watches it).

What it does: write-ahead intent log with unique client order ids (EX-1); three-way reconciliation of intent log, broker history and broker
positions after every submit and on a timer (EX-2); the eight mismatch classes (EX-3); any mismatch writes a halt flag file, alerts, and sends
no corrective order; only a human removes the flag (EX-4/EX-10); after a submit timeout it queries by client order id and never submits again,
and if it cannot settle the state it halts (EX-5); truncated history and clock skew over the limit are UNKNOWN_STATE (EX-6/EX-7);
demo account allow-list, real and customer accounts hard-denied (EX-8); commission, swap and slippage recorded per trade (EX-9);
redaction of keys, tokens and signatures in everything written (EX-11).

## Honest limits
- Tested against a mock that Claude wrote. It proves the logic, not that a real broker API behaves like the mock (field names, pagination,
  idempotency, what "not found" means). A real adapter and a paper-account soak are separate, approved steps.
- Retry policy is deliberately conservative: an order that cannot be found after a timeout is NOT resubmitted. A human decides.
- The halt flag is a file; anyone with write access to its directory can remove it. OS-level separation is a deployment step.
- Alerts use the kill switch's local file sink only (no network channel).
- Redaction is pattern-based; a secret in an unusual format could slip through. Nothing here reads credentials, so none should arrive.
- Closing positions (`record_close`) is bookkeeping only; no exit module exists yet.
