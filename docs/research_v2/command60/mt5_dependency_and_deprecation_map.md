# BITDEX — Command 60: MT5 Dependency & Deprecation Map
Generated UTC: `2026-12-21T20:33:00Z` | Status: **`PASS`** (Boundary mapped; no files deleted)

## 1. Complete Reference Map (`mt5_broker_adapter.py` / `ExnessMT5BrokerAdapter`)
* **Broker Package Exports:** `backend/app/services/brokers/__init__.py:8,17`, `base_contract.py:7`, `strategy_risk_engine.py:5`.
* **Execution Router:** `backend/app/services/brokers/execution_router.py:14,31,161` (imports `ExnessMT5BrokerAdapter` and selects it if a legacy connection specifies MT5).
* **Customer Routes:** `backend/app/routes/saas_customer.py:2264,2290,2311,2407,2517,3925,4105` (connection-metadata routing strings and docstrings).
* **Background Jobs / Dashboard:** Zero active execution routes depend on MT5 for `17000694512` (`dx.2.trial.raw`), which uses `ExnessTerminalBrokerAdapter` / `ExnessTraderAPIAdapter` (`TERMINAL` direct API).
* **Marker Status:** `DEPRECATED_LEGACY_ADAPTER: bool = True` in `mt5_broker_adapter.py` is an indicator only; imports remain live.

## 2. Safe Future Removal Plan (Requires Separate Approval)
1. Migrate remaining `saas_customer.py` `"adapter": "ExnessMT5BrokerAdapter"` metadata branches to return a clear `MT5_DEPRECATED_USE_EXNESS_TERMINAL` validation error.
2. Remove `ExnessMT5BrokerAdapter` branch in `execution_router.py:161` and export in `__init__.py`.
3. Archive `mt5_broker_adapter.py` and `mt5_gateway_adapter.py` after full staging regression.
