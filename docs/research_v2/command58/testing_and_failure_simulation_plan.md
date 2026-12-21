# BITDEX — Command 58: Offline Testing & Failure-Simulation Plan (Phase 7)
Generated UTC: `2026-12-21T16:18:00Z`

All tests below run **strictly offline using mocks and isolated SQLite/JSON fixtures** (zero broker orders, zero live API calls, zero changes to `experiment_lock.json` or `bitdex-spread-recorder.service`).

## Existing Verified Baseline (`38 passed in 21.95s`)
* `tests/test_immutable_safety_locks.py`
* `tests/test_longterm_crash_watchdog.py`
* `tests/test_overnight_supervisor_mock.py`
* `tests/test_remediation_risk_gate.py`

## 17-Scenario Offline Failure-Simulation Matrix
| # | Scenario | Expected Fail-Closed Behavior | Target Module | Current Coverage |
|---:|---|---|---|---|
| 1 | Broker API unavailable (`503` / timeout) | Return `503` / `NO_TRADE`, preserve lock | `trader_api_adapter.py` | Partial (`HTTP` mock needed) |
| 2 | Invalid authentication (`401` / bad Ed25519 sig) | Fail closed, zero credential logging | `trader_api_adapter.py` | Needs dedicated mock test |
| 3 | Insufficient margin | Reject `ERR_INSUFFICIENT_MARGIN` / `50%` free cap | `central_risk_gate.py` | Covered (`test_remediation_risk_gate.py`) |
| 4 | Invalid / missing symbol specifications | Reject in `revised_margin_guard.py` | `revised_margin_guard.py` | Covered (Cmd 46 `8/8` edge tests) |
| 5 | Zero or abnormal spread (`spread/ATR > 0.35`) | Reject `ERR_SPREAD_EXCEEDS_ATR_THRESHOLD` | `central_risk_gate.py` | Covered (`test_remediation_risk_gate.py`) |
| 6 | Stale market data (`age > 600s`) | Reject `ERR_STALE_MARKET_DATA` | `central_risk_gate.py` | Covered (`test_remediation_risk_gate.py`) |
| 7 | Duplicate signals | Idempotent skip in leg state | `a2_leg_state` | Covered (Cmd 19/20/21) |
| 8 | Duplicate order requests | Reuse persisted `idem_key`, block resubmit | `execution_router.py` | Covered (Cmd 19/20/21) |
| 9 | Rejected broker requests | Release/lock safely without phantom fill | `execution_router.py` | Needs unified regression test |
| 10 | Partial fills / multi-deal fills | Deal-ID ledger idempotency | `trade_memory_service.py` | Covered (Cmd 19/20/21) |
| 11 | Missing / unconfirmed stop-loss | Emergency close `ERR_SL_UNCONFIRMED_EMERGENCY_CLOSED` | `central_risk_gate.py` | Covered (`test_remediation_risk_gate.py`) |
| 12 | Database interruption / corrupt JSON state | Fail closed on entry, quarantine/recover | `a2_leg_state` / SQLite | Needs unified simulation |
| 13 | VPS restart | Restore `experiment_lock.json` & durable post-fill lock | `longterm_crash_watchdog.py` | Covered (`test_longterm_crash_watchdog.py`) |
| 14 | Backend restart | Reconcile open positions & `order_submitted` before entry | `execution_router.py` | Covered (Cmd 19/20/21) |
| 15 | WebSocket disconnection | Exponential backoff reconnect (`<= 30s`) | `market_data_recorder` | Verified in live recorder (`17/17` bursts) |
| 16 | Risk-limit breach (`daily` / `post-fill`) | Persist incident + disable new entries | `PostFillRiskBreachGuard` | Covered (`test_remediation_risk_gate.py`) |
| 17 | Emergency shutdown / kill switch | Immediate `NO_TRADE` across all routes | `central_risk_gate.py` | Covered (`test_immutable_safety_locks.py`) |
