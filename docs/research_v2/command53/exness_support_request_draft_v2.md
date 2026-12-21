# DRAFT — Exness Technical Support Request (FOR OWNER REVIEW ONLY — DO NOT SEND)
Prepared UTC: `2026-12-21T16:00:00Z`

**Account:** `17000694512`  
**Account Type:** Raw Spread DEMO  
**Server:** `dx.2.trial.raw`  
**Account Currency:** `USD`  
**Instruments:** `EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `XAUUSD`

---

Dear Exness Support Team,

We are conducting an internal technical audit of our DEMO account **`17000694512`** on server **`dx.2.trial.raw`** (`Raw Spread`, `USD`) and require written, account-specific confirmation of the exact margin rules enforced by this server.

Our read-only Exness Trader API integration reports `leverage = 2000` for account `17000694512`, while `/v1/configuration/accounts/17000694512/conditions` returns `"calc_mode": "forex"` and `"margin_percent": "1"` for all five instruments (`EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `XAUUSD`). In addition, live-chat support previously indicated `1:2000` leverage and `Hedging` mode, and directed us to the general public calculator, which does not confirm server-specific overrides.

Please provide written confirmation for **account `17000694512` (`dx.2.trial.raw`)** on each of the following five points:

1. **Effective Leverage:** Confirm the exact effective leverage enforced for account `17000694512` under normal market conditions (`1:2000` or otherwise) and any equity-based leverage tiers that apply.
2. **Precedence Between `1:2000` Leverage and `margin_percent = 1.0%`:** Clarify whether required margin on `17000694512` is governed by the `1:2000` leverage (`0.05%` of notional), by a fixed `1.0%` margin requirement, or whether `"margin_percent": "1"` in the `/conditions` API is a `1.0x` multiplier rather than `1.0%`.
3. **Opposing Hedged Positions (`0%` Margin):** Confirm whether `17000694512` is configured in `HEDGING` mode and whether opposing hedged positions of equal volume receive `0%` margin (or another percentage).
4. **Applicable Formula & Exceptions:** Provide the exact normal-condition margin formula used on `dx.2.trial.raw` (dynamic vs fixed) and list any exceptions where Higher Margin Requirements (HMR) or fixed-margin overrides apply (e.g., news events, rollover, weekend close, or high-equity tiers).
5. **Uniformity Across All Five Instruments:** Confirm whether the exact same leverage, `margin_percent` precedence, hedged-margin treatment, and HMR rules apply uniformly to **`EURUSD`**, **`GBPUSD`**, **`USDJPY`**, **`AUDUSD`**, and **`XAUUSD`** on account `17000694512`, or specify any per-instrument differences.

Thank you for your assistance.

Best regards,  
[Account Owner / BITDEX Engineering]
