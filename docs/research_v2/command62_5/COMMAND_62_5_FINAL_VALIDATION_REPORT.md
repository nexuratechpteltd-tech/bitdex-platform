# BITDEX — COMMAND 62.5: Legacy Test Compatibility & Final Regression Validation Report
Generated UTC: `2026-12-21T21:53:00Z` | **Branch:** `research/eurusd-recovery-and-audit-20261117`
**Starting Commit:** `e43bd2dbcb118a3c35979a8d266aeb26def94b59` (Parent: `5312e4b084b1b8249986de2b9bc482041b504201`)

*(Note: Local commit only; NOT pushed to GitHub. Zero production source changes, zero DEMO/REAL trading, zero service restarts.)*

---

## 1. Finding Classification Summary

| Workstream / Finding | Classification | Before / After Evidence |
|---|---|---|
| **WS-A:** `test_cmd62_3_remediation_verification.py::test_ws_a_duplicate_ids_broker_and_local_and_missing_ids` | **FIXED AND VERIFIED** | **Before:** Fixture omitted `entry_price`, causing Command 62.4 fail-closed validation to report `INVALID_OR_MISSING_ENTRY_PRICE` (`5` discrepancies vs `4`). **After:** Added `"entry_price": 1.07000` to all `P_DUP` and missing-ID fixture items while preserving duplicate-ID and missing-ID assertions (`res["discrepancies"] == 4`). Passes `reconcile_account()` without weakening validation. |
| **WS-B:** `test_cmd61_recovery_and_risk_gate_verification.py::test_d_reconcile_account_all_cases` | **FIXED AND VERIFIED** | **Before:** Minimal fixtures contained only `position_id` and `volume`, omitting `symbol`, `direction`, and `entry_price`. **After:** Supplied `"symbol": "EURUSD"`, `"direction": "BUY"`, `"entry_price": 1.07000` across cases 1, 3, 4, and 5 while preserving all original assertions (including Case 4 `VOLUME_MISMATCH`). Passes `reconcile_account()` under Command 62.4. |
| **WS-C:** Expand Command 62.4 fail-closed `reconcile_account()` test coverage | **FIXED AND VERIFIED** | Expanded `test_cmd62_4_reconciliation_fail_closed.py` to **`17` passing tests** covering all `16` required scenarios (`symbol=None`, `""`, `"   "`; `direction=None`, `"HOLD"`, `2`, `True`; `entry_price=None`, `"abc"`, `NaN`, `+inf`, `-inf`; one-side-missing; valid match; numeric BUY `0` & SELL `1`; duplicate broker & local IDs) asserting exact discrepancy codes. |
| **WS-D (Known Remaining):** `test_dual_engines_suite.py::TestDualStrategyArchitecture::test_micro_sub_dollar_rejection` | **PRE-EXISTING / UNCHANGED** | Kept visible (`AssertionError: 'SUB_DOLLAR_BUDGET_EXCEEDED' not found in 'WEAK_TRIGGER_BODY: Body 0.0000 is 0.00x ATR (min 0.4x required)'`). `micro_scalping_engine.py` and `test_dual_engines_suite.py` left untouched. |

---

## 2. Offline Test Results vs Live VPS Read-Only Verification

### Offline Mocked / Temp-SQLite Test Results (`regression_test_results.log`)
1. **`cmd62_5_fixtures`** (`test_ws_a_duplicate_ids_broker_and_local_and_missing_ids`, `test_d_reconcile_account_all_cases`): **`2 passed, 1 warning in 0.66s`** (`EXIT_CODE=0`)
2. **`cmd62_3_remediation`** (`tests/test_cmd62_3_remediation_verification.py`): **`17 passed, 1 warning in 0.95s`** (`EXIT_CODE=0`)
3. **`cmd62_4_fail_closed`** (`tests/test_cmd62_4_reconciliation_fail_closed.py`): **`17 passed, 1 warning in 0.28s`** (`EXIT_CODE=0`)
4. **`cmd62_1_idempotency`** (`tests/test_cmd62_1_idempotency_rigorous.py`): **`6 passed, 1 warning in 0.88s`** (`EXIT_CODE=0`)
5. **`cmd60_hardened_17`** (`tests/test_cmd60_hardened_failure_simulation_17.py`): **`17 passed in 8.97s`** (`EXIT_CODE=0`)
6. **`cmd61_complete`** (`tests/test_cmd61_recovery_and_risk_gate_verification.py`): **`13 passed, 1 warning in 8.81s`** (`EXIT_CODE=0`)
7. **`baseline_38`** (`test_immutable_safety_locks.py`, `test_longterm_crash_watchdog.py`, `test_overnight_supervisor_mock.py`, `test_remediation_risk_gate.py`): **`38 passed in 16.44s`** (`EXIT_CODE=0`)
8. **`dual_engines_and_supervisor`** (`test_dual_engines_suite.py`, `test_supervisor_dispatcher.py`): **`6 passed, 1 failed, 1 warning in 0.81s`** (`EXIT_CODE=1`; known `test_micro_sub_dollar_rejection` failure preserved)

### Live VPS Read-Only Safety Verification (`safety_verification.log`)
- **Timestamp:** `2026-12-21T21:51:55Z`
- `REAL_TRADING_PERMANENTLY_LOCKED` intact across `execution_router.py` and `shared_risk_manager.py`.
- `backend/data/experiment_lock.json`: `"authorized": false`.
- Frozen A2 v2.0 (`/opt/bitdex-research-v2/strategies/eurusd_structure_a2.frozen_v2_0.py`): `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`.
- `bitdex-spread-recorder.service`: `ActiveState=active`, `MainPID=919209`, `NRestarts=0`.
- PM2 `#0` (`tauric-backend`), `#1` (`tauric-dashboard`), `#5` (`tauric-dashboard-staging`): `online` and untouched.
- A2 & `REGIME_FILTERED_ER020_ADX20` remain `RESEARCH_ONLY`; `BLK-01`, `BLK-03`, `BLK-04`, and `BLK-05` unchanged.
