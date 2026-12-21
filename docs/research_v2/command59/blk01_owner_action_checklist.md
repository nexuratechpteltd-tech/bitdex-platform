# BITDEX — Command 59: BLK-01 Owner Action Checklist
Generated UTC: `2026-12-21T20:25:00Z` | Status: **`BLOCKED`**

## 1. Existing Draft Verified
* **Path:** `docs/research_v2/command53/exness_support_request_draft_v2.md`
* **Account:** `17000694512` (`Raw Spread DEMO`, `dx.2.trial.raw`, `USD`)

## 2. Coverage Check Against Command 59 Requirements
| Required Item | Covered in `exness_support_request_draft_v2.md`? | Note |
|---|---|---|
| 1. Effective leverage & equity tiers | `YES` (Item 1) | Covers `1:2000` & equity-based tiers |
| 2. `margin_percent = 1.0%` vs `1:2000` precedence | `YES` (Item 2) | Covers `0.05%` vs `1.0%` vs `1.0x` |
| 3. Account-specific `HEDGING` mode | `YES` (Item 3) | Requests written confirmation |
| 4. Hedged margin treatment (`0%`) | `YES` (Item 3) | Equal-volume opposing positions |
| 5. Dynamic vs. fixed margin formula | `YES` (Item 4) | Server `dx.2.trial.raw` formula |
| 6. HMR exceptions for all 5 instruments | `YES` (Items 4 & 5) | `EURUSD`, `GBPUSD`, `USDJPY`, `AUDUSD`, `XAUUSD` |
| 7. **Real-account swap-free eligibility** | `PARTIAL` (DEMO confirmed; real omitted in v2) | **Owner should append:** *"Also confirm swap-free eligibility conditions for an equivalent Real Raw Spread account."* |

## 3. Owner Action Required
1. Review `docs/research_v2/command53/exness_support_request_draft_v2.md` (optionally append the Real-account swap-free question).
2. Submit to official Exness Support (or capture authenticated Exness Personal Area / MT5 `ACCOUNT_MARGIN_MODE` proof) and archive the written reply.
3. **Do not** unlock `BLK-01` or `BLK-05` until written account-specific evidence is archived.
