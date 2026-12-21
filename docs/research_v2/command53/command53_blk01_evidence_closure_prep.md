# BITDEX — Command 53: BLK-01 Exness Margin Evidence Closure Preparation
Generated UTC: `2026-12-21T16:00:00Z` | Status: **`BLOCKED`**

## 1. Objective & Scope
This read-only audit establishes exactly what is confirmed, reported, inferred, or unknown for `BLK-01` on Exness DEMO account `17000694512` (`dx.2.trial.raw`, `RawSpread`, `USD`). No orders, margin-guard edits, or support submissions were performed.

---

## 2. API Exposure Audit (`VERIFIED`)
* **Account Info (`source_evidence.json`, `retrieved_at_utc = 2026-12-16T20:13:51Z`):** Exposes `account_id = 17000694512`, `currency = USD`, `leverage = 2000`, `stream_id = dx.2.trial.raw`, `account_name = RawSpread`, `account_type = DEMO`.
* **Instrument Conditions (`/v1/configuration/accounts/17000694512/conditions`):** Returns `"calc_mode": "forex"` and `"margin_percent": "1"` identically for all 5 instruments (`EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD` with `contract_size = 100000`; `XAUUSD` with `contract_size = 100`).
* **What the API Does NOT Expose:** The Exness Trader API omits `ACCOUNT_MARGIN_MODE` (`HEDGING` vs `NETTING`), whether `"margin_percent": "1"` is a `1.0%` fixed margin override or a `1.0x` multiplier, hedged-position margin rules (`0%` vs non-zero), and Higher Margin Requirement (HMR) schedules.

---

## 3. Precise Margin Conflict & Evidence-Gap Matrix

| Property | Current Evidence | Classification | Gap / Impact |
|---|---|---|---|
| **Account Currency & Server** | `USD`, `RawSpread DEMO`, `dx.2.trial.raw` | `VERIFIED` | None |
| **Leverage Setting** | `leverage = 2000` in API + confirmed in live chat | `VERIFIED` (API) / `REPORTED` (Support) | Effective dynamic vs fixed precedence still unconfirmed |
| **API `margin_percent` Field** | `"1"` on all 5 instruments in `/conditions` | `VERIFIED` (field exists) | Semantics (`1.0%` fixed vs `1.0x` multiplier) `UNKNOWN` |
| **DEMO Overnight Swap & Admin** | `$0.00` overnight swap/admin fees on DEMO | `REPORTED` | Support chat confirmed DEMO exemption |
| **Account Margin Mode** | `HEDGING` stated in support live chat; MT5 gateway offline | `REPORTED` | Not exposed by Trader API; unverified via `ACCOUNT_MARGIN_MODE` |
| **`1:2000` (`0.05%`) vs `1.0%` Precedence** | `Notional / 2000` vs `Notional * 0.01` = **20x** gap (`EURUSD` `0.01` lot: `$0.5333` vs `$10.6669`) | `UNKNOWN` | Unauthenticated public calculator cannot prove `dx.2.trial.raw` precedence |
| **Hedged-Position Margin (`0%`)** | Generic Exness Raw Spread docs state `0%` fully hedged | `UNKNOWN` | Generic docs are not account-specific proof for `17000694512` |
| **Formula & Exceptions (All 5 Instruments)** | Support noted HMR/market-condition dependency and pointed to public calculator | `UNKNOWN` | No written account-specific formula or per-instrument exception list |

---

## 4. Safety & Fresh Recorder Snapshot (`VERIFIED`)
* `bitdex-spread-recorder.service`: `ActiveState=active`, `MainPID=919209`, `NRestarts=0`
* `raw_quotes`: `1,108,021` rows, `MAX(ts_utc) = 2026-12-21T15:59:29.466Z`
* `experiment_lock.json`: `authorized = false`
* `REAL_TRADING_PERMANENTLY_LOCKED = True`
* Frozen A2 v2.0 SHA256: `231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032`
* `BLK-01` remains **`BLOCKED`**; fail-closed Command 46 margin guards remain in place.
