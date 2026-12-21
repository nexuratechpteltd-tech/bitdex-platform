# BITDEX — Command 59: Isolated Backup & Restore Drill Report
Generated UTC: `2026-12-21T20:25:00Z` | Status: **`PASS`**

## 1. Backup Sources & Checksums
* **SQLite Backup:** `/opt/tauric-platform-staging/backend/data/tauric_saas.db.bak_phase12b` (`mtime = Nov 15 19:43`)
  * **SHA256:** `0a19894f0c7ecfa2f53ded19ac7815ab66440e04240eae25d5af1a612629faee`
* **State & Lock Files:** `experiment_lock.json`, `a2_leg_state_ACC-1.json`, `a2_post_fill_incidents_ACC-1.jsonl`

## 2. Isolated Drill Execution (`/tmp/cmd59_restore_drill/`)
* **Restored DB SHA256 Match:** `0a19894f0c7ecfa2f53ded19ac7815ab66440e04240eae25d5af1a612629faee` (`100%` exact match)
* **`PRAGMA quick_check`:** `ok` (`67` tables verified)
* **`experiment_lock.json`:** `authorized = false`
* **`a2_leg_state_ACC-1.json`:** `14` keys parsed cleanly
* **Recovery Time:** `0.1805s`
* **Cleanup & Safety:** Temporary `/tmp/cmd59_restore_drill/` removed after verification; original staging and production databases untouched.
