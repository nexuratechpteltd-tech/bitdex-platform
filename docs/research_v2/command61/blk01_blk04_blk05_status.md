# BITDEX — Command 61: BLK-01, BLK-04 & BLK-05 Status
Generated UTC: `2026-12-21T20:39:00Z`

* **`BLK-01` (Exness Margin Policy — `BLOCKED`):** Fail-closed Command 46 margin guard active. `1:2000` vs `margin_percent = "1"` precedence and `0%` hedged margin remain unconfirmed for `17000694512` (`dx.2.trial.raw`). Requires written Exness confirmation (`docs/research_v2/command53/exness_support_request_draft_v2.md`).
* **`BLK-04` (14-Day Spread Recorder — `PENDING` / `BLOCKED` until `2026-12-30T20:05:45Z`):** `bitdex-spread-recorder.service` `active` (`MainPID=919209`, `NRestarts=0`), `1,180,334` quotes as of `2026-12-21T20:35:58.693Z`. Acceptance suite not run prematurely.
* **`BLK-05` (Execution Lock — `LOCKED`):** `experiment_lock.json` `authorized = false`, `REAL_TRADING_PERMANENTLY_LOCKED = True`, frozen A2 SHA256 `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032` unchanged.
