# BITDEX — Command 61: Command 60 Test Gap Remediation Report
Generated UTC: `2026-12-21T20:39:00Z`

| Gap Identified in Command 60 | Remediation in `test_cmd61_recovery_and_risk_gate_verification.py` | Status |
|---|---|---|
| **Test A — Abnormal Spread:** `test_05` did not isolate `ERR_SPREAD_EXCEEDS_ATR_THRESHOLD` from earlier checks | `test_a_exact_abnormal_spread_rejection` passes all preceding gates and asserts `error_code == "ERR_SPREAD_EXCEEDS_ATR_THRESHOLD"` + `place_market_order.assert_not_called()` | **Closed (`PASS`)** |
| **Test B — Stale Market Data:** `test_06` used `open_time` instead of `time` | `test_b_exact_stale_market_data_rejection` uses `m5_candles=[{"time": ...}]`, verifies fresh passes `4_FRESH_MARKET_DATA`, and stale rejects with exact `ERR_STALE_MARKET_DATA` | **Closed (`PASS`)** |
| **Test C — Simulated Process Restart:** `test_13` only read live file | `test_c_simulated_process_restart_lock_recovery` tests valid `authorized=False`, corrupt JSON, and missing lock file in isolated `tmp_path` | **Closed (`PASS`)** |
| **Test D — Backend Reconciliation:** `test_14` only checked `isinstance(rec, dict)` | `test_d_reconcile_account_all_cases` tests all 7 cases; reveals `reconcile_account` ignores volume changes when `position_id` matches (`discrepancies == 0`) | **Closed (`PASS` — code gap documented)** |
| **Test E — Duplicate Signal Persistence:** `test_07` used single instance | `test_e_duplicate_signal_persistence_across_new_instances` instantiates two separate `OperatorExperimentSupervisor` objects (`PENDING` state persists on disk); `CentralExecutionRouter.seen_idempotency_keys` remains in-memory only | **Closed (`PASS` — router in-memory gap documented)** |
| **Test F — Partial Fill Reconciliation:** `test_10` omitted zero-vol/invalid fill cases | `test_f_partial_fill_reconciliation_edge_cases` verifies duplicate `deal_ticket`, zero-volume filtering, VWAP, and empty/invalid fill handling | **Closed (`PASS`)** |
