# BITDEX — Command 49: Recorder Integrity & Acceptance Readiness Audit
Generated UTC: `2026-12-21T15:45:55Z`

## 1. Recorder Integrity Assessment (`VERIFIED`)
- **Service:** `MainPID=919209, NRestarts=0, ExecMainStartTimestamp=Fri 2026-12-18 06:19:17 CET, ActiveState=active`
- **SQLite `PRAGMA quick_check`:** `ok` | **SQLite duplicate `(ts_epoch_ms, instrument)` groups:** `0`
- **All Finalized Partitions Passed (`2026-12-16`..`2026-12-20`):** **`True`**
- **Open Partition (`2026-12-21`):** Explicitly marked `SKIPPED_OPEN_CONCURRENT_APPENDS` (not treated as finalized).

| Finalized Date | SQLite | JSONL | SHA256 Match | JSONL Dups | Non-Mono | Passed |
|---|---:|---:|---|---:|---:|---|
| `2026-12-16` | 44,929 | 44,929 | `True` | `0` | `0` | `True` |
| `2026-12-17` | 398,968 | 398,968 | `True` | `0` | `0` | `True` |
| `2026-12-18` | 372,926 | 372,926 | `True` | `0` | `0` | `True` |
| `2026-12-19` | 0 | 0 | `True` | `0` | `0` | `True` |
| `2026-12-20` | 17,593 | 17,593 | `True` | `0` | `0` | `True` |

## 2. Five-Instrument Data Continuity (`VERIFIED`)
| Instrument | Total Quotes | Pos Spread | Zero Spread (%) | Invalid | Earliest UTC | Latest UTC |
|---|---:|---:|---:|---:|---|---|
| `AUDUSD` | 191,801 | 191,801 | 0 (0.0%) | 0 | `2026-12-16T20:05:46.699Z` | `2026-12-21T15:45:53.846Z` |
| `EURUSD` | 195,856 | 5,315 | 190,541 (97.29%) | 0 | `2026-12-16T20:05:46.856Z` | `2026-12-21T15:45:54.629Z` |
| `GBPUSD` | 211,863 | 6,421 | 205,442 (96.97%) | 0 | `2026-12-16T20:05:46.135Z` | `2026-12-21T15:45:54.024Z` |
| `USDJPY` | 206,794 | 11,299 | 195,495 (94.54%) | 0 | `2026-12-16T20:05:46.717Z` | `2026-12-21T15:45:54.608Z` |
| `XAUUSD` | 297,231 | 297,231 | 0 (0.0%) | 0 | `2026-12-16T20:05:45.626Z` | `2026-12-21T15:45:54.331Z` |

- **Connection Events:** `[{"event_type": "RECONNECT_ERROR", "cnt": 82, "first_ts": "2026-12-17T03:34:33.939Z", "last_ts": "2026-12-19T17:10:48.065Z"}, {"event_type": "CONNECTED", "cnt": 19, "first_ts": "2026-12-16T20:05:45.340Z", "last_ts": "2026-12-19T17:10:49.784Z"}, {"event_type": "STOPPED", "cnt": 1, "first_ts": "2026-12-18T05:19:15.122Z", "last_ts": "2026-12-18T05:19:15.122Z"}]`
- **Weekend Closure Note:** `2026-12-19` (Saturday) has 0 ticks (`FILE_NOT_PRESENT`, expected FX weekend closure); `2026-12-20` reopened Sunday night (`17,593` ticks).

## 3. Acceptance Suite Review (`december30_acceptance_test_suite.py`)
- **Gate:** `2026-12-30T20:05:45Z` (unchanged; criteria & thresholds untouched).
- **Criteria Covered:** `elapsed_days >= 14.0`, 5-instrument coverage, `>= 10` trading days, all past manifests `FINALIZED` with SHA256 match, SQLite-JSONL count match + `PRAGMA quick_check=ok`, 0 invalid bid/ask, 0 non-monotonic timestamps, `< 0.1%` rejected rate, `CONNECTED >= 1`.
- **Open-Partition Concurrency Effect:** `december30_acceptance_test_suite.py` scans `quotes_*.jsonl` after closing the SQLite snapshot; during active trading hours, the `OPEN` day (`quotes_<today>.jsonl`) accumulates new ticks between those two reads. Run `independent_partition_verifier.py` alongside `december30_acceptance_test_suite.py` after `2026-12-30T20:05:45Z` (and verify `2026-12-30` after `2026-12-31T00:01:00Z` rollover).

## 4. Outstanding Data Anomalies & Safety Status
- **Anomalies (`VERIFIED`):** `EURUSD`, `GBPUSD`, `USDJPY` continue >94% zero-spread upstream ticks; `XAUUSD` remains ~6.0 pips constant; `AUDUSD` 0% zero spread.
- **Safety & Other Blockers:** `BLK-01` remains `BLOCKED_BY_EXTERNAL_EVIDENCE`; `REAL_TRADING_PERMANENTLY_LOCKED = True`; `experiment_lock.json authorized = false`; frozen A2 (`231e0259...`) unchanged (`RESEARCH_ONLY / DO_NOT_ACTIVATE`).
