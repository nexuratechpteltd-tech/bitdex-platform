# BITDEX — Command 51: Upstream Evidence Provenance, Quote-Gap & Reconnect Recovery Audit
Generated UTC: `2026-12-21T15:50:43Z`

## 1. Zero-Spread Evidence Provenance
- **Data Path Traced:** `EXNESS_TRADER_API_WS_TICKS` -> `recorder.py:163` -> `validator.py:93-143` -> `storage.py` (`raw_quotes` + `quotes_YYYY-MM-DD.jsonl`).
- **Raw Wire Frame Retention (`VERIFIED`):** `raw_ws_frames_retained_for_valid_quotes = False` (`storage.py` stores `raw_payload_json` only for `rejected_quotes`, not for valid `raw_quotes`).
- **What Is Proven (`VERIFIED`):** `validator.py` and `storage.py` perform zero rounding, truncation, or side-overwriting between `recorder.py` tick receipt (`msg`) and SQLite/JSONL persistence.
- **What Remains `UNKNOWN` / `INFERRED`:** Because raw WebSocket wire frames are not retained for valid quotes, upstream broker/Cloudflare proxy behavior prior to `recorder.py` receipt is `INFERRED` from `recorder.py` pass-through and `UNKNOWN` at the wire-frame/matching-engine level.

## 2. Authoritative Symbol Specifications & XAUUSD Recalculation (`VERIFIED`)
- **Source:** `/opt/bitdex-research-v2/data/financing/contract_specifications.json` (`retrieved_at_utc: 2026-12-16T20:13:51Z`):
  - `EURUSD`, `GBPUSD`, `AUDUSD`: `point_digits=5`, `point_size=0.00001`, `pip_size=0.0001`
  - `USDJPY`: `point_digits=3`, `point_size=0.001`, `pip_size=0.01`
  - `XAUUSD`: `point_digits=3`, `point_size=0.001`, `pip_size=0.01`, `tick_size=0.001`
- **XAUUSD Recalculation:** `\$0.06 = 60.0 points (0.001) = 6.0 pips (0.01)`; `\$0.07 = 70.0 points = 7.0 pips`.

## 3. Maximum Quote-Gap Investigation (`VERIFIED`)
| Instrument | Largest Active Gap (`< 6h`) | Duration | Gaps > 120s |
|---|---|---:|---:|
| `AUDUSD` | `2026-12-17T19:22:55.119Z` -> `2026-12-17T19:33:43.099Z` | `647.98s` | `1` |
| `EURUSD` | `2026-12-17T19:22:54.803Z` -> `2026-12-17T19:33:43.100Z` | `648.297s` | `2` |
| `GBPUSD` | `2026-12-17T21:59:57.742Z` -> `2026-12-17T22:15:11.065Z` | `913.323s` | `3` |
| `USDJPY` | `2026-12-17T19:22:54.217Z` -> `2026-12-17T19:33:43.551Z` | `649.334s` | `3` |
| `XAUUSD` | `2026-12-16T21:57:59.067Z` -> `2026-12-16T23:00:32.382Z` | `3753.314s` | `3` |

- **`AUDUSD` (`647.98s`), `EURUSD` (`648.297s`), `USDJPY` (`649.334s`):** All occurred `2026-12-17T19:22:54Z` -> `19:33:43Z`, correlating 1:1 with Reconnect Burst #9 (`25` `RECONNECT_ERROR`s starting `19:22:56.017Z`, recovered `19:33:42.813Z`, `646.796s`).
- **`XAUUSD` (`3753.314s` = `62.55m`):** `2026-12-16T21:57:59Z` -> `23:00:32Z`, matching Exness's official daily Gold break (`21:58:00`–`23:00:29Z` `trading_disabled`).
- **`GBPUSD` (`913.323s` = `15.2m`):** `2026-12-17T21:59:57Z` -> `22:15:11Z` (daily `22:00 UTC` winter rollover quiet window; no `RECONNECT_ERROR`).
- **BLK-04 Suite Treatment:** `december30_acceptance_test_suite.py` checks daily trading-day count (`>= 10` days) and monotonicity, not sub-hour intraday gaps.

## 4. Reconnection Recovery (`VERIFIED`)
- **Total Bursts:** `17` bursts covering all `82` `RECONNECT_ERROR` events; **`unrecovered_bursts = 0` (`100%` recovered)**.
- **Latency:** `14/17` bursts recovered in `1.51s–1.99s`; `1` in `17.89s`; `1` weekday `503` outage in `646.796s` (`2026-12-17T19:22:56Z`); `1` Saturday `503` outage in `1,069.717s` (`2026-12-19T12:27:13Z`).
- **Dec 18 `STOPPED` (`2026-12-18T05:19:15.122Z`):** Planned `systemd` restart (`Dec 18 06:19:13..17 CET`).

## 5. Final Evidence Classification Table
| Finding | Evidence available | Evidence missing | Classification | Consequence |
|---|---|---|---|---|
| **Recorder pipeline integrity** | `validator.py`, `storage.py`, `100%` finalized SQLite/JSONL match | None | `VERIFIED` | Zero internal rounding, loss, or corruption |
| **Upstream feed provenance** | `recorder.py` pass-through, `dx.2.trial.raw` ticks | Retained raw WS frames for valid quotes | `INFERRED` | Cannot prove wire-level broker quotes before Python receipt |
| **Market-data usability** | `EURUSD`/`GBPUSD`/`USDJPY` >94% zero spread; `XAUUSD` `\$0.06` constant | Live fill-to-quote execution telemetry | `VERIFIED` | `XAUUSD` unsuitable for spread-volatility modelling; `0`-pip executability `UNKNOWN` |
| **Quote continuity** | Exact gap timestamps + `17` reconnect bursts + Gold break schedule | None | `VERIFIED` | All max gaps explained (outage, Gold break, or rollover) |
| **Reconnection recovery** | `17/17` bursts followed by `CONNECTED` + resumed ticks | None | `VERIFIED` | All 5 instruments recovered after every interruption |
| **XAUUSD pip/tick interpretation** | `contract_specifications.json` (`0.001` pt, `0.01` pip) + raw `\$0.06` | None | `VERIFIED` | `\$0.06` = `60` pts = `6.0` pips confirmed |
