# BITDEX — Command 58: Risk Management & Trade Protection Audit (Phase 4)
Generated UTC: `2026-12-21T16:18:00Z`

## 1. Inspected Modules
* `backend/app/services/brokers/central_risk_gate.py`
* `backend/app/services/brokers/shared_risk_manager.py`
* `backend/app/services/brokers/canonical_margin_engine.py`
* `backend/app/services/brokers/revised_margin_guard.py`
* `backend/app/services/brokers/execution_router.py`
* `backend/app/services/longterm_crash_watchdog.py`

## 2. Risk-Control Verification Matrix
| Control | Implementation Reference | Status | Offline Test Evidence |
|---|---|---|---|
| **Permanent Real-Trading Lock** | `central_risk_gate.py:28` (`REAL_TRADING_PERMANENTLY_LOCKED = True`), `REAL_ACCOUNT_IDS` block | `READY` | `test_immutable_safety_locks.py` (`PASS`) |
| **Experiment Lock Gate** | `experiment_lock.json` (`authorized: false`) | `READY` | `test_longterm_crash_watchdog.py` (`PASS`) |
| **Stale Market Data Guard** | `CentralRiskGate.MAX_DATA_AGE_SECONDS = 600` (`ERR_STALE_MARKET_DATA`) | `READY` | `test_remediation_risk_gate.py` (`PASS`) |
| **Spread & Volatility Guard** | `MAX_SPREAD_TO_ATR_RATIO = 0.35`, `MIN_ATR..MAX_ATR = 6.00` | `READY` | `test_remediation_risk_gate.py` (`PASS`) |
| **Daily Loss & Monetary Risk Limit** | `ERR_DAILY_LOSS_LIMIT_REACHED`, `12_MAX_MONETARY_RISK` | `READY` | `test_remediation_risk_gate.py` (`PASS`) |
| **SL Geometry & Unconfirmed-SL Emergency Close** | `shared_risk_manager.py:446–451`, `central_risk_gate.py:323` (`ERR_SL_UNCONFIRMED_EMERGENCY_CLOSED`) | `READY` | `test_remediation_risk_gate.py` (`PASS`) |
| **Post-Fill Breach Guard & Durable Incident Lock** | `PostFillRiskBreachGuard` (`shared_risk_manager.py:478`) + `a2_post_fill_incidents_ACC-1.jsonl` | `READY` | Command 19/20/21 + `38/38` pytest |
| **Margin Availability & Unknown-Spec Fail-Closed** | `MAX_MARGIN_FRACTION_OF_FREE = 0.50` + `revised_margin_guard.py` | `READY` (Blocks on `BLK-01`) | Command 46 `54/54` + `8/8` edge tests |
| **Duplicate Order & Crash Recovery** | `a2_leg_state_ACC-1.json` + atomic pre-submission + `idem_key` | `READY` | Command 19/20/21 |
