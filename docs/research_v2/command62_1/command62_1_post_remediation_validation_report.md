# BITDEX — Command 62.1: Post-Remediation Validation & Acceptance Gate
Generated UTC: `2026-12-21T20:54:00Z` | **Final Status: `PASS — COMMAND 62 ACCEPTANCE VERIFIED`**
*(Note: Local commit only; NOT pushed to GitHub. Does NOT authorize DEMO/REAL trading or strategy activation.)*

---

## 1. Obsolete Assertion Resolution (`test_d_reconcile_account_all_cases`)
* **Root Cause:** `test_cmd61_recovery_and_risk_gate_verification.py:211` asserted `r4["discrepancies"] == 0` when `volume` changed (`0.05` vs `0.01`) on matching `position_id = "P1"` to document Command 61's ID-set-only bug.
* **Fix Applied:** Updated only case 4 in `test_d_reconcile_account_all_cases` to assert `r4["discrepancies"] == 1`, `r4["discrepancy_details"][0]["type"] == "VOLUME_MISMATCH"`, and `r4["discrepancy_details"][0]["field"] == "volume"`, preserving all other 6 cases untouched.

## 2. Rigorous Idempotency Concurrency & Crash-Window Findings
All `6` tests (`8` scenarios) in `backend/tests/test_cmd62_1_idempotency_rigorous.py` **PASSED**:
1. Concurrent identical `(key, payload)` (`asyncio.gather`): serialized by `ctx.execution_lock`; `place_market_order.await_count == 1`, second returns `idempotent_replay = True`.
2. Concurrent conflicting payload: second raises `ValueError: IDEMPOTENCY_KEY_CONFLICT`.
3. Process restart while `IN_FLIGHT` & crash window between broker submission and `COMPLETED`: raises `RuntimeError: IDEMPOTENCY_KEY_IN_FLIGHT` (`await_count == 0`).
4. Retry after `FAILED`: raises `RuntimeError: IDEMPOTENCY_KEY_FAILED` (`await_count == 1`).
5. Replay after `COMPLETED`: returns cached response (`idempotent_replay = True`).
6. DB transaction failure: `sqlite3.ProgrammingError` fails closed before `place_market_order`.
7. Separate DB connections: durable `router_idempotency_keys` blocks duplicate across connections even with empty in-memory cache.
* **Architectural Limitation:** Local SQLite persistence provides **fail-closed `IN_FLIGHT` locking and at-most-once local submission**, NOT mathematical exactly-once broker execution if a process crashes after the broker accepts the order and before `COMPLETED` is committed locally. Safe recovery requires reconciling broker order/deal history by `idempotency_key` (`client_request_id`) before clearing `IN_FLIGHT`; automatic retries must never be added.

## 3. Dirty-Entry Preservation (`48` Entries)
Compared `git status --short` (`48` entries) against Command 59's `repository_hygiene_inventory.json`:
* `46/48` match their exact SHA256 hashes (`0` missing, `0` overwritten/deleted).
* `2/48` changed only as expected from Command 59 (`dashboard/src/components/CustomerPortal.tsx` and `dashboard/tsconfig.tsbuildinfo`).
* Command 62 commit `14bb84dedd9e14200c24b5f122d7225041d2c62e` touched only the `7` expected files (`trader_api_adapter.py`, `execution_router.py`, `StrategyCentre.tsx`, `test_cmd62_remediation_verification.py`, `README.md`, and `docs/research_v2/command62/*`).

## 4. Full Diff Review (`14bb84dedd9e14200c24b5f122d7225041d2c62e`)
* Zero unintended execution-path changes, zero weakening of `REAL_TRADING_PERMANENTLY_LOCKED` or `verify_ownership_and_environment`, transactional `with conn:` on `router_idempotency_keys`, zero unsafe retries, and zero production dependencies. (Minor cosmetic note: duplicate `import json` in `execution_router.py:22-24`.)

## 5. Full Regression Rerun Results
1. **Command 62 + 62.1 (`pytest -v tests/test_cmd62_remediation_verification.py tests/test_cmd62_1_idempotency_rigorous.py`):** **`11 passed in 12.46s`** (exit `0`).
2. **Command 60 Hardened (`pytest -q tests/test_cmd60_hardened_failure_simulation_17.py`):** **`17 passed in 8.88s`** (exit `0`).
3. **Command 61 Suite (`pytest -q tests/test_cmd61_recovery_and_risk_gate_verification.py`):** **`13 passed in 8.88s`** (exit `0`).
4. **Baseline Immutable Safety (`pytest -q tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`):** **`38 passed in 16.36s`** (exit `0`).
5. **Dual-Engine & Supervisor (`pytest -q tests/test_dual_engines_suite.py tests/test_supervisor_dispatcher.py`):** **`6 passed, 1 failed in 0.90s`** (`test_micro_sub_dollar_rejection` pre-existing Rule 3 vs Nov 9 fixture mismatch).

## 6. Safety Verification
`REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json authorized = false`, frozen A2 SHA256 `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032` unchanged, `bitdex-spread-recorder.service` `active` (`MainPID=919209`, `NRestarts=0`), PM2 `#0`/`#1` untouched, `PM2 #5` not restarted, `BLK-01`/`BLK-04`/`BLK-05` & `Jev` unchanged, and **no push** performed.
