# BITDEX Research V2 — Synchronized Status & Evidence Index

- **Branch:** `research/eurusd-recovery-and-audit-20261117`
- **Latest Checkpoint:** **Command 62.3** (`2026-12-21T21:37:00Z`) — see `command62_3/COMMAND_62_3_REMEDIATION_REPORT.md` (WS-A numeric 0/1 direction, invalid volume, missing symbol/direction, duplicate IDs fixed & verified; WS-B concurrency & crash-window verified; WS-C `test_micro_sub_dollar_rejection` confirmed stale fixture; 17/17 Cmd62.3 + 5/5 Cmd62 + 6/6 Cmd62.1 + 17/17 Cmd60 + 13/13 Cmd61 + 38/38 baseline pass; local commit only).
- **Safety Locks (`VERIFIED`):** `REAL_TRADING_PERMANENTLY_LOCKED = True`, `experiment_lock.json` `authorized: false`, frozen A2 v2.0 SHA256 `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032` unchanged, `bitdex-spread-recorder.service` `active` (`MainPID=919209`, `1,183,350` quotes as of `2026-12-21T20:47:27.373Z`).
- **Completed Milestones:**
  - **Command 46:** Canonical `Decimal` multi-currency margin engine (`54/54` matrix, `8/8` edge cases), revised Command 31 guard, and corrected Command 40 async HTTP pool/cache (`4/4` direct async tests).
  - **BLK-03 (Staging Patch — `PASS`):** All 5 staged files verified `OK` against `patched_files_sha256.txt`; `py_compile` OK, `18/18` watchdog, `7/7` pytest safety/mock.
  - **BLK-02 (HistData 3Y — Acquired & Validated):** `67,815,440` EURUSD Bid/Ask ticks (`2023-01`–`2025-12`, metadata & checksums in `histdata_metadata/`; raw ZIPs/CSVs excluded from Git).
  - **Command 36 Fresh-Data Validation — `FAIL`:** `REGIME_FILTERED_ER020_ADX20` achieved `+0.3741R` (`n=24`, `ci95_low=-0.0699R`, `holm_p=0.632548`) in 2023–2024 OOS and `-0.3641R` (`-$36.41`, `n=10`, `PF=0.46`) on the untouched 2025 holdout. Strategy remains `RESEARCH_ONLY / DO_NOT_ACTIVATE`.
- **Remaining Blockers:** `BLK-01` (Exness `17000694512` `1:2000` vs `1.0%` & `0%` hedged margin), `BLK-04` (awaiting `2026-12-30T20:05:45Z` acceptance test), `BLK-05` (`experiment_lock.json authorized: false`).
