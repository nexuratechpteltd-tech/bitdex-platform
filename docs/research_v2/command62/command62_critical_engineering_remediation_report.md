# BITDEX — Command 62: Critical Engineering Gap Remediation Report
Generated UTC: `2026-12-21T20:48:00Z` | **Final Status: `PASS — ENGINEERING REMEDIATION VERIFIED`**
*(Note: Passing Command 62 does NOT authorize DEMO trading, REAL trading, strategy activation, or production deployment.)*

---

## 1. Executive Summary
All five engineering workstreams (`A`–`E`) from Command 61 were investigated, remediated in isolated staging/test environments, and verified via automated tests while keeping all trading locks, frozen A2 v2.0, production PM2 processes, and the `BLK-04` spread recorder untouched.

## 2. Initial Repository & Filesystem State
* **Starting `HEAD`:** `6335b26b039b1169bd9f9d23da4d7e7ff8af5fe0` on `research/eurusd-recovery-and-audit-20261117`.
* **Pre-Existing Dirty Entries:** `48` entries preserved untouched (zero `reset`, `clean`, `stash`, or `checkout`).

## 3. Workstreams A–E Findings & Before/After Behavior
1. **Workstream A — Position-Volume & Field Reconciliation (`trader_api_adapter.py`):**
   * *Before:* `reconcile_account()` compared only `position_id` sets (`discrepancies = 0` even when volume, symbol, direction, or entry price differed on a matching ID).
   * *After:* Compares `position_id` existence (`MISSING_AT_BROKER`, `UNEXPECTED_AT_BROKER`, `INVALID_BROKER_POSITION`, `INVALID_LOCAL_POSITION`), `volume` (`VOLUME_TOLERANCE = 1e-6`), `symbol`, `direction`/`side`/`type`, and `entry_price` (`PRICE_TOLERANCE = 1e-5`), returning both `discrepancies` count and structured `discrepancy_details`. Verified across all `10` cases (`test_ws_a_reconcile_account_all_10_cases`).
2. **Workstream B — Durable Order Idempotency (`execution_router.py`):**
   * *Before:* `CentralExecutionRouter.seen_idempotency_keys` was in-memory only and lost across process restarts.
   * *After:* Added SQLite `router_idempotency_keys` (`PRIMARY KEY (user_id, account_id, idempotency_key)`) with `payload_hash` validation, `IN_FLIGHT` -> `COMPLETED` / `FAILED` transitions, `IDEMPOTENCY_KEY_CONFLICT` on payload mismatch, `IDEMPOTENCY_KEY_IN_FLIGHT` on concurrent duplicates, `IDEMPOTENCY_KEY_FAILED` on failed retries, and durable replay across cleared in-memory caches and new DB connections (`test_ws_b_durable_router_idempotency`).
3. **Workstream C — Strategy Centre Route Correction (`StrategyCentre.tsx`):**
   * *Before:* `StrategyCentre.tsx:19` fetched `/api/v1/customer/strategies` (`HTTP 404`).
   * *After:* Updated to `/api/v1/saas/customer/strategies` (`HTTP 401` unauthenticated, `HTTP 200` authenticated with `4` strategies, all `execution_eligible = False`, `real_trading_permanently_locked = True`). No other frontend component used `/api/v1/customer/strategies`. `PM2 #5` was **not** rebuilt or restarted.
4. **Workstream D — Regression Investigation (`test_micro_sub_dollar_rejection`):**
   * *Historical Evidence:* `test_dual_engines_suite.py` (commit `7f03228`) passes `candles_m1` without an `'open'` key. Pre-existing uncommitted modifications in `micro_scalping_engine.py` (Nov 12) added Rule 3 (`WEAK_TRIGGER_BODY`, line 188) using `trigger_candle.get("open", trigger_candle["close"])`, causing `trigger_body = 0.0000` (`0.00x ATR`) to reject before `SUB_DOLLAR_BUDGET_EXCEEDED` (line 279). Confirmed genuinely pre-existing; neither file modified.
5. **Workstream E — Real Persistence & Freeze Recovery (`test_ws_e_real_account_freeze_persistence_and_restart`):**
   * Exercised `CentralRiskGate.execute_order_with_fail_safe_protection` with **real** `TradingStateManager.freeze_account()` (unmocked) on an isolated `tmp_path` SQLite DB (`row_factory = sqlite3.Row`), confirming `ERR_EMERGENCY_CLOSE_FAILED` persists `cooldown_until` across a fresh `sqlite3.connect(db_path)` restart simulation.

## 4. Files Changed & Added (Staging-Only)
* Modified: `backend/app/services/exness/trader_api_adapter.py`, `backend/app/services/brokers/execution_router.py`, `dashboard/src/components/StrategyCentre.tsx`, `docs/research_v2/README.md`.
* Added: `backend/tests/test_cmd62_remediation_verification.py`, `docs/research_v2/command62/command62_critical_engineering_remediation_report.md`, `docs/research_v2/command62/sha256_manifest.txt`.

## 5. Test Commands & Complete Results
* **A. Focused Command 62 (`pytest -v tests/test_cmd62_remediation_verification.py`):** **`5 passed in 12.85s`** (exit `0`).
* **B. Existing Safety Suites (`pytest -q tests/test_cmd60_hardened_failure_simulation_17.py tests/test_cmd61_recovery_and_risk_gate_verification.py`):** **`29 passed, 1 failed in 17.19s`** (exit `1`). The sole failure is `test_cmd61_recovery_and_risk_gate_verification.py::test_d_reconcile_account_all_cases` line 211 (`assert r4["discrepancies"] == 0` → `AssertionError: assert 1 == 0`), because Command 61 asserted the old ID-only bug that Workstream A fixed.
* **C. Original Baseline (`pytest -q tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`):** **`38 passed in 16.34s`** (exit `0`).

## 6. Known Limitations & Staging Browser Plan
* `PM2 #5` (`tauric-dashboard-staging`) was not rebuilt/restarted; live browser verification of `StrategyCentre.tsx` awaits separate approval and resolution of pre-existing TS errors in `CustomerPortal.tsx` and `LongTermStrategyView.tsx`.
* `Jev / TypeSafe` remains `HTTP_401` (`optional_advisory=True, blocking=False`) awaiting owner-provided `TYPESAFE_API_KEY` or approval to disable.

## 7. Safety Verification & Remaining Blockers
* `REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json authorized = false`, frozen A2 SHA256 `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`, `bitdex-spread-recorder.service` `active` (`MainPID=919209`, `NRestarts=0`, `1,183,350` quotes at `2026-12-21T20:47:27.373Z`), PM2 `#0`/`#1` untouched, `BLK-03` preserved, `BLK-01` `BLOCKED`, `BLK-04` gate `2026-12-30T20:05:45Z`, `BLK-05` locked.
