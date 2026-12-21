# BITDEX — Command 59: Legacy MT5 Deprecation Assessment
Generated UTC: `2026-12-21T20:25:00Z` | Status: **`PASS`** (Safe indicator added; no routes removed)

## 1. Audited References
* `backend/app/services/brokers/mt5_broker_adapter.py` (`ExnessMT5BrokerAdapter`)
* `backend/app/services/brokers/execution_router.py:14,31,161`
* `backend/app/services/brokers/base_contract.py:7`
* `backend/app/services/brokers/strategy_risk_engine.py:5`
* `backend/app/services/brokers/__init__.py:8,17`
* `backend/app/routes/saas_customer.py:2264,2290,2311,2407,2517,3925,4105`

## 2. Assessment & Staging Change
* **Primary Architecture:** Direct Exness Trader API (`ExnessTerminalBrokerAdapter` / `ExnessTraderAPIAdapter`) replaces MT5 gateway execution.
* **Compatibility:** `execution_router.py` and `saas_customer.py` still reference `ExnessMT5BrokerAdapter` for legacy connection records; removing files now would break imports.
* **Staging Change Applied:** Added `DEPRECATED_LEGACY_ADAPTER: bool = True` and deprecation comment to `mt5_broker_adapter.py` (`py_compile` `OK`).
* **Future Removal (Requires Separate Approval):** Migrate remaining `saas_customer.py` / `execution_router.py` references to `ExnessTerminalBrokerAdapter` before removing `mt5_broker_adapter.py`.
