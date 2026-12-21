# BITDEX — Command 47: Operational Readiness Closure & GitHub Continuity
Generated UTC: `2026-12-21T15:35:00Z`

## Phase 0 — GitHub Reconciliation (`VERIFIED`)
- **Repository:** `git@github.com:nexuratechpteltd-tech/bitdex-platform.git`
- **Branch:** `research/eurusd-recovery-and-audit-20261117`
- **Pre-Command-47 Checkpoint (Local HEAD == Remote HEAD at Phase 0):** `8aa88ca6ff2a91c75dd829da12fec014661543a0` (`8aa88ca`); **Command 47 Documentation Commit:** `21f769145e071df03ca10bd115e2beba2d3278a3` (`21f7691`).
- **Command 36 Fresh-Validation Checksum:** `fresh_validation_results.json: OK` (`f3cff317ac052d2cff0e40c8ff50f269b492e03ac984d8dbd0e4e0c8b36d49bb`).

## Phase 1 — BLK-01: Exness Margin Policy Evidence (`UNKNOWN / BLOCKED_BY_EXTERNAL_EVIDENCE`)
- Account `17000694512` (`dx.2.trial.raw`, `Raw Spread DEMO`): `1:2000` leverage and `Hedging` mode reported by live-chat support, and `0.0` DEMO overnight swap/admin fees confirmed.
- Normal-condition margin precedence (`1:2000` = `0.05%` vs `/conditions` `margin_percent = "1"` = `1.0%`) and account-specific `0%` hedged margin remain **unconfirmed** in official account-specific records.
- `BLK-01` remains **`BLOCKED_BY_EXTERNAL_EVIDENCE`**; fail-closed margin guards remain enforced.

## Phase 2 — BLK-04: Recorder Acceptance Preparation (`PENDING_TIME_GATE`)
- **Scheduled Gate:** `2026-12-30T20:05:45Z` (current elapsed: `4.8115` days).
- **Live Recorder Health (`VERIFIED`):** `bitdex-spread-recorder.service` `ActiveState=active`, `MainPID=919209`, `NRestarts=0`, `total_quotes=1,100,022`, `latest_ts_utc=2026-12-21T15:34:06.225Z`.
- **Manifests (`daily_integrity_manifests`):** `2026-12-16` through `2026-12-20` all `FINALIZED`; `2026-12-21` `OPEN`.
- **Pre-Gate Acceptance Suite Run (`december30_acceptance_test_suite.py`):** Returned `NOT_ACCEPTED` (`MATURITY_TIMESTAMP_NOT_REACHED`, `INSUFFICIENT_TRADING_DAYS`, `SQLITE_JSONL_RECONCILIATION_FAILED`).
  - *Operational Note:* During active live trading hours, `quotes_<today>.jsonl` receives new ticks between the SQLite `BEGIN` snapshot and the JSONL file scan; when running post-gate (`>= 2026-12-30T20:05:45Z`), finalized past partitions (`< today_utc`) must match 100% and any in-flight today-partition delta must be reconciled against `MAX(ts_utc)` / post-midnight rollover.

## Phase 3 — BLK-03: Staging Integrity (`VERIFIED`)
All 5 staged files matched `/opt/bitdex-research-v2/data/blk02_blk03_execution/patched_files_sha256.txt` (`OK`):
- `shared_risk_manager.py`: `9174352f6bcbf31b37b0f77669e4565e609f45a3819bcbbfce57616b787fe11e`
- `trader_api_adapter.py`: `22e62bff5dad93e7b6f9aefc92d76a705bcc24bf4db35adc2e1d54ae6c3045c4`
- `canonical_margin_engine.py`: `eeb216bd3141d77c1614dc819ccf69dc12115c882ec75a1562431b5a4671434c`
- `revised_margin_guard.py`: `60edb7a37a94be17f91f4738efa871661315e8f7ef5885b77ba86f4e8c6ce746`
- `corrected_http_and_cache.py`: `8f43c9d8f6464d49ae215c962ffa6c47fda40fdd95cf7d486a970fce6e67e40b`

## Phase 4 — Strategy & Safety State (`VERIFIED`)
- `A2 v2.0` (`231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`) and `REGIME_FILTERED_ER020_ADX20` remain **`RESEARCH_ONLY / DO_NOT_ACTIVATE`**.
- `REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json` `authorized: false`, production `PM2 #0`/`#1` `online` and untouched.
