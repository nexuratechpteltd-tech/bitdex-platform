# BITDEX risk manager (plan v2 section 12, RM-1..RM-12, W6)

Stdlib-only. Pure decision function (`engine.evaluate`) plus a stateful shell (`RiskManager`).
It returns APPROVE with a size or REJECT with a reason code. It places no orders, has no broker, network or credential access,
and is not imported by any service.

Check order (contract): kill switch (RM-11) -> config hash (RM-9) -> intent validity -> strategy/instrument known -> account state
known, same UTC day, positions agree with execution truth (RM-8) -> price freshness (RM-8) -> drawdown halt incl. latched flag (RM-7)
-> daily loss stop (RM-6) -> one position per instrument (RM-3) -> size, rounded DOWN to the lot step, below min lot rejects (RM-2)
-> portfolio cap (RM-4) -> group cap (RM-5).

Config (`risk_config.json`): every limit is REQUIRED, no defaults. A missing or null limit makes the manager reject everything.
The test values in the tests are NOT approved limits. RM-4/RM-5 cap values still need the check of maximum concurrent positions
in the development run (plan v2). Do not approve numbers before that.

## Honest limits
- The caller supplies `AccountState` (day P&L in R, drawdown in R, positions, `positions_agree`). Those numbers come from the
  execution-truth layer (DEV-03), which does not exist yet; this module trusts but cannot verify them. `positions_agree=False` fails closed.
- Drawdown halt latch is a flag file only a human removes. Anyone with write access to that directory could remove it. OS-level separation is a deployment step.
- A config file edit after start is detected by re-hashing on every decision (rejects until restart); it cannot stop someone with write access
  from also restarting the process. The group/world-writable check is a guard, not a security boundary.
- Money is Decimal; R values are floats supplied by the caller.
- No wiring into any running service. That is a separate, approved change.
