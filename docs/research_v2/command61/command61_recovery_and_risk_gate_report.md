# BITDEX — Command 61: Recovery, Risk-Gate & Staging Readiness Report
Generated UTC: `2026-12-21T20:39:00Z` | **Overall Trading Readiness: `NOT READY`**

## 1. Evidence Classification Summary
* **Verified through read-only live runtime inspection:** `REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json` (`authorized = false`), frozen A2 SHA256 (`231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`), `bitdex-spread-recorder.service` (`active`, `MainPID=919209`, `NRestarts=0`, `1,180,334` quotes as of `2026-12-21T20:35:58.693Z`), PM2 `#0`/`#1` `online` and untouched.
* **Verified through isolated automated tests:**
  * Original 38-test baseline: **`38 passed in 16.98s`** (`0` failed, `0` skipped).
  * Command 60 hardened 17-scenario suite: **`17 passed in 8.95s`** (`0` failed, `0` skipped).
  * Command 61 suite (`test_cmd61_recovery_and_risk_gate_verification.py`): **`13 passed in 8.82s`** (`0` failed, `0` skipped).
  * Regression (`test_dual_engines_suite.py` + `test_supervisor_dispatcher.py`): **`6 passed, 1 failed in 0.80s`** (`test_micro_sub_dollar_rejection` pre-existing failure: `WEAK_TRIGGER_BODY` returned before `SUB_DOLLAR_BUDGET_EXCEEDED`).
* **Simulated behaviour / Mocked dependencies:** All risk-gate, broker adapter (`ExnessTraderAPIAdapter`), process-restart lock recovery, and emergency-close failure tests use mocked HTTP/broker adapters and isolated `tmp_path` / `:memory:` SQLite fixtures.
* **Not tested:** Live browser click-through of `StrategyCentre` in `PM2 #5` (`tauric-dashboard-staging` not rebuilt/restarted due to pre-existing unrelated TS errors in `CustomerPortal.tsx` and `LongTermStrategyView.tsx`).
* **Not implemented (verified gap):** `ExnessTraderAPIAdapter.reconcile_account()` compares only `position_id` sets and does **not** flag changed volume on an identical `position_id` (`discrepancies = 0` observed in `test_d`).
* **External owner action required:** `BLK-01` Exness margin confirmation, `TYPESAFE_API_KEY` renewal/removal for Jev (`HTTP_401`), and post-`2026-12-30T20:05:45Z` `BLK-04` gate evaluation.
