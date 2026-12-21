# BITDEX — Command 59: Offline Failure-Simulation Results
Generated UTC: `2026-12-21T20:25:00Z` | Status: **`PASS`**

## 1. Original 38-Test Baseline (`PASS`)
* Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -q tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`
* Result: **`38 passed in 17.21s`**, `0` failures, `0` skipped.

## 2. New Unified 17-Scenario Suite (`PASS`)
* File: `/opt/tauric-platform-staging/backend/tests/test_cmd59_failure_simulation_17.py`
* Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -v tests/test_cmd59_failure_simulation_17.py`
* Result: **`17 passed in 0.78s`**, `0` failures, `0` skipped (strictly offline mocks & `tmp_path` fixtures, zero broker calls).
* Scenarios Verified (`1`–`17`):
  1. `test_01_broker_api_503_and_timeout` (`PASS`)
  2. `test_02_invalid_auth_and_no_secret_in_logs` (`PASS`)
  3. `test_03_insufficient_margin_fails_closed` (`PASS`)
  4. `test_04_invalid_or_missing_symbol_specs` (`PASS`)
  5. `test_05_abnormal_spread_threshold_breach` (`PASS`)
  6. `test_06_stale_market_data_rejected` (`PASS`)
  7. `test_07_duplicate_signal_idempotent` (`PASS`)
  8. `test_08_duplicate_order_request_blocked` (`PASS`)
  9. `test_09_rejected_broker_request_no_phantom_fill` (`PASS`)
  10. `test_10_partial_and_multi_deal_fills_idempotent` (`PASS`)
  11. `test_11_missing_or_invalid_stop_loss_rejected` (`PASS`)
  12. `test_12_corrupt_json_state_fails_closed` (`PASS`)
  13. `test_13_vps_restart_preserves_lock` (`PASS`)
  14. `test_14_backend_restart_reconciles_open_positions` (`PASS`)
  15. `test_15_websocket_reconnect_backoff_bounded` (`PASS`)
  16. `test_16_post_fill_risk_breach_disables_entries` (`PASS`)
  17. `test_17_emergency_shutdown_and_permanent_real_lock` (`PASS`)
