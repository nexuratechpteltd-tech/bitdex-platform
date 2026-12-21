# BITDEX — COMMAND 62.3: Critical Audit Finding Remediation Report
Generated UTC: `2026-12-21T21:37:00Z` | **Branch:** `research/eurusd-recovery-and-audit-20261117`
**Starting Commit:** `955200fc25098b6a0cba677b14b2730b9a2701e5` (Parent: `14bb84dedd9e14200c24b5f122d7225041d2c62e`)

*(Note: Local commit only; NOT pushed to GitHub. No DEMO/REAL trading, no strategy activation, no service restarts.)*

---

## 1. Finding Classification Summary

| Finding / Workstream | Classification | Evidence Summary |
|---|---|---|
| **WS-A1:** Numeric direction `0` (BUY) / `1` (SELL) truthiness bug | **FIXED AND VERIFIED** | `_norm_side()` in `trader_api_adapter.py` checks key presence (`k in pos`) and handles `0`/`1` explicitly without `or` fallback; verified by `test_ws_a_numeric_buy_0_and_sell_1`. |
| **WS-A2:** Invalid / zero / negative / non-numeric / NaN volume | **FIXED AND VERIFIED** | `_norm_positive_float()` rejects `None`, `bool`, non-numeric, non-finite, and `<= 0` volumes on both sides even when both match; verified by `test_ws_a_invalid_zero_negative_non_numeric_volume` (`7` parametrized cases). |
| **WS-A3:** Missing symbol / direction / entry_price fields | **FIXED AND VERIFIED** | `_norm_symbol()`, `_norm_side()`, and `_norm_positive_float()` flag missing/malformed values whenever a key is present-but-invalid or present on only one side; verified by `test_ws_a_missing_direction_and_missing_symbol`. |
| **WS-A4:** Duplicate `position_id` silent overwrite | **FIXED AND VERIFIED** | `reconcile_account()` emits `DUPLICATE_BROKER_POSITION_ID` and `DUPLICATE_LOCAL_POSITION_ID` instead of overwriting lookup dicts; verified by `test_ws_a_duplicate_ids_broker_and_local_and_missing_ids`. |
| **WS-B:** Durable idempotency concurrency & crash window | **FIXED AND VERIFIED** | Existing `execution_router.py` `router_idempotency_keys` verified across two separate DB connections, two independent `TenantAccountExecutionContext` locks, conflict rejection, DB failure fail-closed, replay, and crash-after-broker-accept (`4/4` tests in `test_cmd62_3_remediation_verification.py` + `6/6` in `test_cmd62_1_idempotency_rigorous.py`). **Limitation:** SQLite provides fail-closed at-most-once local submission, NOT mathematical exactly-once broker execution; recovery requires broker order/deal reconciliation by `idempotency_key`. |
| **WS-C:** `test_micro_sub_dollar_rejection` (`WEAK_TRIGGER_BODY` vs `SUB_DOLLAR_BUDGET_EXCEEDED`) | **PRE-EXISTING / UNCHANGED** | Confirmed stale/incomplete fixture in `test_dual_engines_suite.py:20` (missing `'open'` key, non-breakout final bar, and 50-pip spread). Isolated corrected fixture in `test_ws_c_micro_sub_dollar_rejection_fixture_diagnosis` reaches `SUB_DOLLAR_BUDGET_EXCEEDED` without modifying `micro_scalping_engine.py` or Rule 3. |

---

## 2. Local Test Evidence vs Live VPS Verification

* **Isolated / Local Test Evidence (Offline Mocked Broker & Temp SQLite):**
  - `cmd62_3_all` (`./.venv/bin/python -m pytest -v tests/test_cmd62_3_remediation_verification.py`): **`17 passed, 1 warning in 1.00s`**, `EXIT_CODE=0`
  - `cmd62_focused` (`./.venv/bin/python -m pytest -v tests/test_cmd62_remediation_verification.py`): **`5 passed, 5 warnings in 14.57s`**, `EXIT_CODE=0`
  - `cmd62_1_idempotency` (`./.venv/bin/python -m pytest -v tests/test_cmd62_1_idempotency_rigorous.py`): **`6 passed, 1 warning in 0.78s`**, `EXIT_CODE=0`
  - `cmd60_hardened_17` (`./.venv/bin/python -m pytest -v tests/test_cmd60_hardened_failure_simulation_17.py`): **`17 passed in 9.07s`**, `EXIT_CODE=0`
  - `cmd61_suite` (`./.venv/bin/python -m pytest -v tests/test_cmd61_recovery_and_risk_gate_verification.py`): **`13 passed in 8.81s`**, `EXIT_CODE=0`
  - `baseline_38` (`./.venv/bin/python -m pytest -v tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`): **`38 passed in 16.44s`**, `EXIT_CODE=0`
  - `dual_engines_and_supervisor` (`./.venv/bin/python -m pytest -v --tb=long tests/test_dual_engines_suite.py tests/test_supervisor_dispatcher.py`): **`6 passed, 1 failed in 0.93s`**, `EXIT_CODE=1` (`test_micro_sub_dollar_rejection` pre-existing fixture mismatch; `AssertionError: 'SUB_DOLLAR_BUDGET_EXCEEDED' not found in 'WEAK_TRIGGER_BODY: Body 0.0000 is 0.00x ATR (min 0.4x required)'`).
* **Live VPS Read-Only Verification (`safety_verification.log`):**
  - `REAL_TRADING_PERMANENTLY_LOCKED` intact across `execution_router.py` and `shared_risk_manager.py`.
  - `backend/data/experiment_lock.json`: `"authorized": false`.
  - Frozen A2 v2.0 (`/opt/bitdex-research-v2/strategies/eurusd_structure_a2.frozen_v2_0.py`): `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`.
  - `bitdex-spread-recorder.service`: `ActiveState=active`, `MainPID=919209`, `NRestarts=0`.
  - PM2 `#0` (`tauric-backend`), `#1` (`tauric-dashboard`), `#5` (`tauric-dashboard-staging`): `online`, untouched.
  - A2 & `REGIME_FILTERED_ER020_ADX20` remain `RESEARCH_ONLY / DO_NOT_ACTIVATE`; `BLK-01`, `BLK-04`, and `BLK-05` remain unchanged.

---

## 3. Git & Change Hygiene

* **Authorized Modifications Only:**
  - `backend/app/services/exness/trader_api_adapter.py` (Workstream A `reconcile_account` hardening + `import math`)
  - `backend/tests/test_cmd62_3_remediation_verification.py` (17 new tests covering WS-A, WS-B, WS-C)
  - `docs/research_v2/command62_3/*` & `docs/research_v2/README.md`
* **Pre-Existing Dirty Entries (`48`):** Verified against Command 59 `repository_hygiene_inventory.json`: `46/48` match exact SHA256 (`0` missing), `2/48` changed only as expected from Command 59 (`CustomerPortal.tsx`, `tsconfig.tsbuildinfo`). Zero dirty entries overwritten or staged.
