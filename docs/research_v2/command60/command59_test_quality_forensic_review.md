# BITDEX — Command 60: Forensic Review of Command 59 Test Suite
Inspected File: `backend/tests/test_cmd59_failure_simulation_17.py` (preserved untouched)

| # | Test Name | What It Actually Exercised | Missing Application Target | Classification |
|---:|---|---|---|---|
| 1 | `test_01_broker_api_503_and_timeout` | `_ap_request` w/ `_ensure_access_point=None` | Actual HTTP 503, `ConnectTimeout`, `ReadTimeout` via `httpx` | `PARTIAL_APPLICATION_TEST` |
| 2 | `test_02_invalid_auth_and_no_secret_in_logs` | `sign_request` + `caplog` | HTTP 401 handling & zero-retry verification | `PARTIAL_APPLICATION_TEST` |
| 3 | `test_03_insufficient_margin_fails_closed` | `evaluate_revised_margin_guard` | None | `GENUINE_APPLICATION_TEST` |
| 4 | `test_04_invalid_or_missing_symbol_specs` | `compute_canonical_margin` (empty pair) | Invalid `contract_size`, `point_size`, unknown conversion CCY | `PARTIAL_APPLICATION_TEST` |
| 5 | `test_05_abnormal_spread_threshold_breach` | Local division + `final_pre_execution_risk_check` | `CentralRiskGate.evaluate_full_gate` | `ILLUSTRATIVE_ONLY` |
| 6 | `test_06_stale_market_data_rejected` | `final_pre_execution_risk_check` | `CentralRiskGate.evaluate_full_gate` stale candle check | `PARTIAL_APPLICATION_TEST` |
| 7 | `test_07_duplicate_signal_idempotent` | `tmp_path/leg_state.json` | `OperatorExperimentSupervisor.reserve_a2_leg_pending` | `ILLUSTRATIVE_ONLY` |
| 8 | `test_08_duplicate_order_request_blocked` | `tmp_path/idem.json` | `CentralExecutionRouter.route_place_market_order` | `ILLUSTRATIVE_ONLY` |
| 9 | `test_09_rejected_broker_request_no_phantom_fill` | Local `if broker_response["status"]` | `OperatorExperimentSupervisor.release_a2_leg_reservation` | `ILLUSTRATIVE_ONLY` |
| 10 | `test_10_partial_and_multi_deal_fills_idempotent` | Local `sqlite3` `CREATE TABLE deals` | `trade_memory_service.reconcile_partial_fills` | `ILLUSTRATIVE_ONLY` |
| 11 | `test_11_missing_or_invalid_stop_loss_rejected` | `final_pre_execution_risk_check` | `CentralRiskGate.execute_order_with_fail_safe_protection` | `PARTIAL_APPLICATION_TEST` |
| 12 | `test_12_corrupt_json_state_fails_closed` | Local `json.loads("{corrupt_json")` | `OperatorExperimentSupervisor._read_leg_state_doc_unlocked` | `ILLUSTRATIVE_ONLY` |
| 13 | `test_13_vps_restart_preserves_lock` | Local `json.loads` on `tmp_path` | `SharedCentralRiskManager.is_experiment_locked` | `ILLUSTRATIVE_ONLY` |
| 14 | `test_14_backend_restart_reconciles_open_positions` | Local `json.loads` on `tmp_path` | `ExnessTraderAPIAdapter.reconcile_account` | `ILLUSTRATIVE_ONLY` |
| 15 | `test_15_websocket_reconnect_backoff_bounded` | List comprehension `[min(30.0, 1.5 * 2**n)]` | `market_data_recorder.recorder.run_recorder` | `ILLUSTRATIVE_ONLY` |
| 16 | `test_16_post_fill_risk_breach_disables_entries` | `PostFillRiskBreachGuard.evaluate_fill` | `OperatorExperimentSupervisor.record_critical_incident` | `PARTIAL_APPLICATION_TEST` |
| 17 | `test_17_emergency_shutdown_and_permanent_real_lock` | `assert REAL_TRADING_PERMANENTLY_LOCKED is True` | `CentralExecutionRouter.route_emergency_disarm` & `REAL` block | `ILLUSTRATIVE_ONLY` |

**Summary:** `1` `GENUINE_APPLICATION_TEST`, `6` `PARTIAL_APPLICATION_TEST`, `10` `ILLUSTRATIVE_ONLY`. All `16` weak/illustrative tests were replaced with genuine application-level tests in `test_cmd60_hardened_failure_simulation_17.py`.
