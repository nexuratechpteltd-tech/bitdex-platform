# BITDEX — Command 60: Hardened Failure-Simulation Results
Generated UTC: `2026-12-21T20:33:00Z` | Status: **`PASS`**

## 1. Original 38-Test Baseline (`PASS`)
* Command: `/opt/tauric-platform/backend/.venv/bin/python3.12 -m pytest -q tests/test_immutable_safety_locks.py tests/test_longterm_crash_watchdog.py tests/test_overnight_supervisor_mock.py tests/test_remediation_risk_gate.py`
* Result: **`38 passed in 16.41s`**, `0` failures, `0` skipped.

## 2. Hardened 17-Scenario Application-Level Suite (`PASS`)
* File: `backend/tests/test_cmd60_hardened_failure_simulation_17.py`
* Result: **`17 passed in 8.98s`**, `0` failures, `0` skipped.
* Application Modules Exercised:
  1. `test_01_broker_503_timeouts_and_ap_failure`: `ExnessTraderAPIAdapter._ap_request` (`ACCESS_POINT_UNRESOLVED`, `503`, `httpx.ConnectTimeout`, `httpx.ReadTimeout`) — `PASS`
  2. `test_02_auth_invalid_key_401_no_retry_no_secret_leak`: `ExnessTraderAPIAdapter.sign_request` & `_ap_request` (`401`, `await_count == 1`, zero secret in `caplog`) — `PASS`
  3. `test_03_insufficient_margin_guard`: `evaluate_revised_margin_guard` — `PASS`
  4. `test_04_invalid_instrument_specs_canonical_and_guard`: `compute_canonical_margin` (bad pair, `0` contract size, `-1` point size, missing FX conversion rate) — `PASS`
  5. `test_05_abnormal_spread_central_risk_gate`: `CentralRiskGate.evaluate_full_gate` — `PASS`
  6. `test_06_stale_market_data_rejected`: `CentralRiskGate.evaluate_full_gate` + `final_pre_execution_risk_check` — `PASS`
  7. `test_07_duplicate_signal_leg_state`: `OperatorExperimentSupervisor.reserve_a2_leg_pending` — `PASS`
  8. `test_08_duplicate_order_execution_router`: `CentralExecutionRouter.route_place_market_order` (`idempotent_replay=True`, `await_count == 1`) — `PASS`
  9. `test_09_rejected_broker_request_releases_leg_safely`: `OperatorExperimentSupervisor.release_a2_leg_reservation` (`pending_reservation is None`, `confirmed_legs == {}`) — `PASS`
  10. `test_10_partial_and_multi_deal_fills_trade_memory`: `trade_memory_service.reconcile_partial_fills` (`total_volume=0.03`, deduplicated `D-1`, `vwap=1.0702`) — `PASS`
  11. `test_11_unconfirmed_sl_and_fail_safe_gate`: `CentralRiskGate.execute_order_with_fail_safe_protection` (`ERR_SL_UNCONFIRMED_EMERGENCY_CLOSED`, `close_position` called) — `PASS`
  12. `test_12_corrupt_json_and_missing_state_fails_closed`: `OperatorExperimentSupervisor._read_leg_state_doc_unlocked` — `PASS`
  13. `test_13_vps_restart_preserves_lock`: `SharedCentralRiskManager.is_experiment_locked` (`True`) + `REAL_TRADING_PERMANENTLY_LOCKED` (`True`) — `PASS`
  14. `test_14_backend_restart_reconcile_account`: `ExnessTraderAPIAdapter.reconcile_account` — `PASS`
  15. `test_15_actual_recorder_websocket_reconnect`: `market_data_recorder.recorder.run_recorder` (`sleeps == [1.0, 2.0]`) — `PASS`
  16. `test_16_post_fill_breach_and_durable_incident`: `PostFillRiskBreachGuard.evaluate_fill` + `OperatorExperimentSupervisor.record_critical_incident` + `_has_durable_incidents_on_disk` — `PASS`
  17. `test_17_emergency_disarm_and_real_lock_enforcement`: `CentralExecutionRouter.route_place_market_order` (`REAL` raises `PermissionError`) + `route_emergency_disarm` (`disarmed=True`) — `PASS`
