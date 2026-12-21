# BITDEX Master Command 46 — Deployment & Rollback Plan (NOT APPLIED)
Generated UTC: `2026-12-20T12:15:03Z`

1. **Prerequisites:** Resolve `BLK-01` (Exness `17000694512` margin precedence & hedged margin) and obtain operator approval (`BLK-03`).
2. **Backup:** Snapshot `/opt/tauric-platform-staging/backend/data/tauric_saas.db` and create timestamped backups of `shared_risk_manager.py`, `trader_api_adapter.py`, `mock_adapter.py`, `demo_execution_service.py`, `paper_trading_simulator.py`.
3. **Apply:** Install `corrected_margin_engine_package/` + `command31_integration_package/` + `command40_integration_package/` on staging branch only; run safety + margin + async regression suites.
4. **Rollback:** Restore timestamped file backups + `tauric_saas.db` snapshot; keep `experiment_lock.json authorized=false`.
