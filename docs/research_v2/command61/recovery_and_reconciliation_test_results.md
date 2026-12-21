# BITDEX — Command 61: Recovery, Reconciliation & Regression Test Results
Generated UTC: `2026-12-21T20:39:00Z`

## 1. Exact Commands & Counts
1. **Original Baseline (38 tests):**
   * Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -q tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`
   * Result: **`38 passed in 16.98s`** (`0` failed, `0` skipped, `0` xfailed).
2. **Command 60 Hardened Suite (17 tests):**
   * Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -q tests/test_cmd60_hardened_failure_simulation_17.py`
   * Result: **`17 passed in 8.95s`** (`0` failed, `0` skipped, `0` xfailed).
3. **New Command 61 Suite (13 tests):**
   * Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -v tests/test_cmd61_recovery_and_risk_gate_verification.py`
   * Result: **`13 passed in 8.82s`** (`0` failed, `0` skipped, `0` xfailed).
4. **Regression (`test_dual_engines_suite.py` + `test_supervisor_dispatcher.py`):**
   * Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -q tests/test_dual_engines_suite.py tests/test_supervisor_dispatcher.py`
   * Result: **`6 passed, 1 failed in 0.80s`** (`TestDualStrategyArchitecture.test_micro_sub_dollar_rejection`: pre-existing assertion mismatch — `micro_scalping_engine.evaluate_setup` returned `WEAK_TRIGGER_BODY: Body 0.0000 is 0.00x ATR (min 0.4x required)` instead of `SUB_DOLLAR_BUDGET_EXCEEDED`).
