# BITDEX — Command 50: Five-Instrument Market Data Quality Forensic Audit
Generated UTC: `2026-12-21T15:47:50Z`

## 1. Zero-Spread Investigation (`VERIFIED FROM SOURCE` / `UNKNOWN` Upstream Semantics)
- **Pipeline Verification (`market_data_recorder/validator.py:93-143`):** `bid` and `ask` are parsed directly as `float` from the same `EXNESS_TRADER_API_WS_TICKS` JSON message with full broker decimal precision (`5` decimals for `EURUSD`/`GBPUSD`/`AUDUSD`; `3` decimals for `USDJPY`/`XAUUSD`), zero rounding, and zero side-overwriting.
- **Root Cause:** Zero spreads on `EURUSD` (`97.29%`), `GBPUSD` (`96.97%`), and `USDJPY` (`94.54%`) originate **verbatim from the upstream `dx.2.trial.raw` Exness Raw Spread WebSocket feed** (contrasting with `AUDUSD` `0.0%` and `XAUUSD` `0.0%`).
- **Unresolved Upstream Question (`UNKNOWN`):** Whether `0.0`-pip trial-server quotes represent genuine executable top-of-book liquidity cannot be confirmed without live order-fill telemetry.

## 2. XAUUSD Spread & Precision Assessment (`VERIFIED`)
- **Raw Quote Evidence:** `3623.470 / 3623.530` -> `spread_abs = $0.06` (`60` points at `0.001` point size = `6.0` pips at `pip_size = 0.01`).
- **Distribution:** `297,218` quotes (`99.95%`) at `$0.06` (`6.0` pips) and `153` quotes (`0.05%`) at `$0.07` (`7.0` pips).
- **Conclusion:** Not a unit-conversion defect; the upstream `dx.2.trial.raw` feed emits a virtually constant `$0.06` spread on `XAUUSD`, making it **unsuitable for empirical spread-volatility cost modelling**.

## 3. Reconnection & `STOPPED` Event Investigation (`VERIFIED`)
- **`82` `RECONNECT_ERROR` Breakdown:** `65` HTTP `503` (weekend/maintenance rejections), `9` `ConnectionClosedError` (no close frame), `6` `ConnectionClosedOK` (`1000`), `1` CloudFlare proxy restart (`1001`), `1` keepalive ping timeout (`1011`). All recovered automatically (`19` `CONNECTED` events; all 5 instruments active).
- **`STOPPED` Event (`2026-12-18T05:19:15.122Z`):** Verified in `journalctl` (`Dec 18 06:19:13..17 CET`) and `recorder.log` as the planned `systemd` service restart during Phase 0.1.2 `storage.py` deployment (`NRestarts=0`).

## 4. Five-Instrument Market-Data Quality Matrix (`VERIFIED`)
| Instrument | Total | Pos Spread | Zero Spread (%) | P50 / P90 / P99 / Max (pips) | Non-Mono | Max Active Gap (s) | Stale Runs (>=60) |
|---|---:|---:|---:|---|---:|---:|---:|
| `AUDUSD` | 191,894 | 191,894 | 0 (0.0%) | 0.1 / 0.1 / 1.9 / 5.6 | 0 | 647.98 | 2 |
| `EURUSD` | 195,951 | 5,315 | 190,636 (97.29%) | 0.0 / 0.0 / 2.0 / 5.3 | 0 | 648.297 | 3 |
| `GBPUSD` | 211,968 | 6,421 | 205,547 (96.97%) | 0.0 / 0.0 / 5.1 / 14.4 | 0 | 913.323 | 1 |
| `USDJPY` | 206,887 | 11,299 | 195,588 (94.54%) | 0.0 / 0.0 / 2.4 / 35.0 | 0 | 649.334 | 0 |
| `XAUUSD` | 297,371 | 297,371 | 0 (0.0%) | 6.0 / 6.0 / 6.0 / 7.0 | 0 | 3753.314 | 0 |

## 5. Impact on BLK-04 Acceptance Readiness (`VERIFIED`)
- `december30_acceptance_test_suite.py` (untouched; gate `2026-12-30T20:05:45Z`) validates storage integrity, continuity, monotonicity, `< 0.1%` rejection, and manifest hashes, **but does not gate on upstream zero-spread % or `XAUUSD` constant-spread utility**.
- **Recommendation (Future Protocol):** Add separate upstream-usability flags (`zero_spread_pct > 50%` warning, `spread_iqr == 0` constant-spread flag) after `BLK-04` closes.

## 6. Safety & Service Status (`VERIFIED`)
- `bitdex-spread-recorder.service` `active` (`MainPID=919209`, `NRestarts=0`), `REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json authorized = false`, frozen A2 (`231e0259...`) unchanged (`RESEARCH_ONLY / DO_NOT_ACTIVATE`).
