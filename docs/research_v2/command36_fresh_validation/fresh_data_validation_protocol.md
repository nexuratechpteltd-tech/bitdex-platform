# BITDEX Command 36 — Area 3: Pre-Registered Fresh-Data Validation Protocol
Generated UTC: `2026-12-20T09:18:50Z`

- **Rule:** Parameters and acceptance gates below are locked BEFORE any newly acquired Dukascopy `>= 3Y` EURUSD Bid/Ask data is examined.
- **Independent Implementation:** Must use an independent simulator (`command25/independent_simulator.py` or a clean-room rewrite), never re-labeling a Command 23/24 re-execution as independent validation.
- **Pre-Registered Acceptance Criteria:**
  1. **Out-of-Sample & Holdout Split:** Chronological walk-forward (`>= 8` folds) + untouched final 12-month holdout; zero look-ahead and no intrabar SL/TP optimistic tie-breaking (worst-case SL-first when ambiguous).
  2. **Execution-Cost Realism:** Separate `Bid` (short entry / long exit) and `Ask` (long entry / short exit), `-$5.00/lot` RT Forex commission, sensitivity at observed spread + `+0.5` pip / `+1.0` pip slippage, and confirmed Exness swap rates.
  3. **Statistical Significance:** Block-bootstrap 95% CI lower bound `> 0R`, net expectancy `> +0.10R` after full costs, profit factor `>= 1.25`, and positive performance excluding any single outlier fold (e.g., Fold 6).
  4. **Multiple-Testing Adjustment:** Report Holm-Bonferroni / BHY adjusted p-values across all tested variants (`BASELINE_A2_ER020`, `BASELINE_A2_ER025`, `REGIME_FILTERED_ER020_ADX20`, `REGIME_FILTERED_ER025_ADX20`).
