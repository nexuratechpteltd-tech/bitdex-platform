# BITDEX — Command 58: Full Platform Trading Readiness Report
Generated UTC: `2026-12-21T16:18:00Z` | Starting Commit: `2338322cafa5006a4d2aa9e0819d2b97552b1be0`

---

## Executive Summary
This strictly read-only audit evaluates the entire BITDEX / Tauric platform across Phases 1–8 (excluding the `BLK-04` 14-day waiting period) against actual source code, running services, SQLite databases, and offline test outputs. **BITDEX is NOT ready for live or DEMO trading.** Infrastructure, safety locks, and core margin/HTTP/risk modules are strong on staging, while **broker margin rules (`BLK-01`), validated strategy edge (`REGIME_FILTERED_ER020_ADX20` failed Command 36 holdout), dashboard Strategy Centre wiring, and `BLK-04` maturity (`2026-12-30T20:05:45Z`) remain incomplete or blocked.**

---

## Categorized Platform Readiness Matrix (Phase 9)

### Category A — `READY` (Verified & Complete)
| Component | Current Status | Evidence Inspected | Missing Requirement | Next Action | Safe Before Dec 30 w/o Affecting BLK-04? | Owner Approval? |
|---|---|---|---|---|---|---|
| **Immutable Safety Locks** | `READY` | `central_risk_gate.py:28` (`REAL_TRADING_PERMANENTLY_LOCKED=True`), `experiment_lock.json` (`authorized=false`), `38/38` pytest pass | None | Keep locked | Yes | No |
| **Frozen A2 v2.0 Preservation** | `READY` | `eurusd_structure_a2.frozen_v2_0.py` SHA256 `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032` | None | Preserve untouched | Yes | No |
| **BLK-03 Staged Margin/HTTP Patch** | `READY` | `sha256sum -c patched_files_sha256.txt` (`5/5 OK`), `canonical_margin_engine.py`, `revised_margin_guard.py`, `corrected_http_and_cache.py` | None (fail-closed until `BLK-01`) | Keep staged | Yes | No |
| **Staging Backend & DB Integrity** | `READY` | `/api/v1/health` (`200 HEALTHY`, `live_trading_locked=true`), `6/6` `.db` files `PRAGMA quick_check=ok`, `PM2 #3/#5/#11` `online` | None | Monitor | Yes | No |
| **Offline Safety/Risk Test Suite** | `READY` | `pytest` on `test_immutable_safety_locks.py`, `test_longterm_crash_watchdog.py`, `test_overnight_supervisor_mock.py`, `test_remediation_risk_gate.py` (`38 passed in 21.95s`) | None | Expand w/ Phase 7 failure-sim tests | Yes | No |

### Category B — `READY AFTER DOCUMENTATION` (Implementation Complete, Evidence/Docs Missing)
| Component | Current Status | Evidence Inspected | Exact Missing Requirement | Recommended Next Action | Safe Before Dec 30 w/o Affecting BLK-04? | Owner Approval? |
|---|---|---|---|---|---|---|
| **Backup, Restore & Rollback Runbook** | `READY_AFTER_DOC` | `.bak_*` files, `blk02_blk03_execution/backups/`, `deployment_and_rollback_plan.md` | Tested restore drill log & formal backup retention schedule | Document & verify read-only restore drill on staging copy | Yes | No |
| **17-Scenario Failure-Simulation Suite** | `READY_AFTER_DOC` | `tests/test_remediation_risk_gate.py`, `test_overnight_supervisor_mock.py`, `command58/testing_and_failure_simulation_plan.md` | Unified offline pytest runner covering all 17 scenarios | Implement & run offline mock suite | Yes | Yes (for new test code) |

### Category C — `NEEDS FIX` (Technical Work Required)
| Component | Current Status | Evidence Inspected | Exact Missing Requirement | Recommended Next Action | Safe Before Dec 30 w/o Affecting BLK-04? | Owner Approval? |
|---|---|---|---|---|---|---|
| **Dashboard Strategy Centre Wiring** | `NEEDS_FIX` | `StrategyCentre.tsx`, `StrategyCard.tsx`, `MarketSuitabilityPanel.tsx` are untracked & unimported in `CustomerPortal.tsx` | Wire Strategy Centre & live backend endpoint into `CustomerPortal.tsx` | Complete UI integration & Playwright verification | Yes | Yes (code edit) |
| **Jev AI Provider (`HTTP_401`)** | `NEEDS_FIX` | `/api/v1/health` reports `jev.status = HTTP_401` (`venice = CONNECTED`) | Valid Jev credential or disable Jev health probe | Fix config or remove unused Jev dependency | Yes | Yes (config edit) |
| **Staging Working-Tree & `.bak` Hygiene** | `NEEDS_FIX` | `git status` shows uncommitted edits in `saas_admin.py`, `saas_customer.py`, `CustomerPortal.tsx`, plus `.bak_*` files | Clean commit/reconcile of staging working tree | Audit & commit/archive stale `.bak_*` files | Yes | Yes |
| **Strategy Validation & Independent Edge** | `NEEDS_FIX` | Command 36 fresh-data validation `FAIL` (`REGIME_FILTERED_ER020_ADX20` `-0.3641R` 2025 holdout); `EURUSD`/`GBPUSD`/`USDJPY` >94% zero-spread | New pre-registered strategy hypothesis + genuine OOS/holdout pass | Research new hypothesis offline (no A2/ER020 retuning) | Yes | Yes |
| **MT5 Gateway Deprecation/Cleanup** | `NEEDS_FIX` | Windows MT5 gateway offline; direct Exness Trader API is primary | Formal deprecation flag/cleanup of legacy `mt5_broker_adapter.py` paths | Deprecate MT5 execution route cleanly | Yes | Yes |

### Category D — `BLOCKED` (Requires External Evidence or Explicit Authorization)
| Component | Current Status | Evidence Inspected | Exact Missing Requirement | Recommended Next Action | Safe Before Dec 30 w/o Affecting BLK-04? | Owner Approval? |
|---|---|---|---|---|---|---|
| **`BLK-01` Exness Margin Precedence & Hedging** | `BLOCKED` | `source_evidence.json`, `blk01_evidence_gap_matrix.json`, `exness_support_request_draft_v2.md` | Written Exness confirmation of `1:2000` vs `margin_percent="1"` & `0%` hedged margin for `17000694512` | Owner reviews & sends `exness_support_request_draft_v2.md` | Yes | **Yes (Owner)** |
| **`BLK-05` Execution Authorization (`experiment_lock.json`)** | `BLOCKED` | `experiment_lock.json` (`authorized=false`), `central_risk_gate.py` | Closure of `BLK-01`, `BLK-04`, & validated strategy + explicit owner unlock | Keep locked until all gates pass | No (must stay locked) | **Yes (Owner)** |

### Category E — `BLK-04 WAITING` (Dependent on December 30 Assessment)
| Component | Current Status | Evidence Inspected | Exact Missing Requirement | Recommended Next Action | Safe Before Dec 30 w/o Affecting BLK-04? | Owner Approval? |
|---|---|---|---|---|---|---|
| **`BLK-04` 14-Day Spread Recorder** | `WAITING` | `bitdex-spread-recorder.service` (`active`, `MainPID=919209`, `NRestarts=0`, `1,112,305` quotes as of `2026-12-21T16:13:20Z`) | Continuous collection to `2026-12-30T20:05:45Z` (`>= 10` qualifying days) + `ACCEPTED` suite run | Leave untouched; run `december30_acceptance_test_suite.py` after gate | N/A | **Yes (for post-Dec-30 review)** |
| **Calibration Window (`2027-01-05`–`2027-02-04`)** | `WAITING` | `normal_market_calibration_window_plan.md` | `BLK-04` completion & post-holiday normal-liquidity window | Execute after `BLK-04` | No | **Yes (Owner)** |
