# BITDEX Website Redesign Handover

## Overview
This handover directory consolidates the agreed dark navy institutional design system, Exness-only & read-only truthfulness requirements, and component inventory for the BITDEX dashboard (`dashboard/src/`).

## Design System Tokens
- **Theme:** Dark Navy Institutional
  - Canvas background: `#0B0E11`
  - Surface / Card: `#151921` and `#1E2329`
  - Border: `#2B3139`
  - Primary text: `#EAECEF`
  - Secondary / muted text: `#848E9C`
- **Primary Accent:** Cyan / Blue (`#00E5FF`, `cyan-500` / `cyan-400`). Inconsistent yellow (`#F0B90B` / `amber-500`) primary CTAs are removed.
- **Typography:** `Inter` (body/UI) + monospace (`tabular-nums`) for prices, timestamps, and metrics.

## Truthfulness & Safety Invariants
1. **Exness-only customer experience:** Unsupported Binance Pay, Binance, and Bybit connection/order options are removed.
2. **No fabricated engine/feed claims:** JEV is marked `UNAVAILABLE (Research Only)`; public market feeds are labeled `Public Indicative` (never Exness broker quotes); expired signal countdowns show `EXPIRED` or `Unavailable` (never resetting to 3600s).
3. **Trading & Payments Locked:** `Activate Account ($20.00)` CTAs are removed until payments are authorised; `REAL_TRADING_PERMANENTLY_LOCKED` remains enforced.

## Files in This Handover
- `README.md` — Implementation and design rules summary.
- `DESIGN_TOKENS_AND_SPEC.json` — Machine-readable colour tokens, typography, responsive breakpoints, and audited component inventory.
