# BITDEX — Command 59: Independent Strategy Hypothesis Pre-Registration Template
Pre-Registration Date (UTC): `2026-12-21` | Version: `v0.1-DRAFT (UNVALIDATED / DO_NOT_ACTIVATE)`

> **Governance Rule:** Frozen `A2 v2.0` and `REGIME_FILTERED_ER020_ADX20` (Command 36 holdout `FAIL`) remain `RESEARCH_ONLY / DO_NOT_ACTIVATE`. Do NOT retune against the 2025 holdout.

## 1. Hypothesis & Market Rationale
* **Hypothesis ID:** `STRAT-H2-PRE-REG` (Template)
* **Rationale:** Post-holiday FX session transitions (London open `07:00–10:00 UTC` and NY overlap `12:00–16:00 UTC`) exhibit distinct volatility expansion vs. Asian-session range compression, potentially offering cleaner risk-adjusted structure than unfiltered H1 breakouts.

## 2. Instrument, Timeframe & Rules (Pre-Registered Before Testing)
* **Instrument & Timeframe:** `EURUSD`, `H1` / `M15` (single instrument first; zero-spread anomalies documented).
* **Entry Definition:** Exact deterministic rule to be locked before any OOS run (e.g., session-range breakout + confirmed retest with `ADX` & `ATR` bounds).
* **Exit Definition:** Fixed hard `SL` (`<= 45` pips, `<= 0.5%` / `$10` max risk), `TP` (`>= 2.0R`), and time-stop.
* **Execution & Cost Assumptions:** `1` bar open/close delay, Exness Raw Spread `$5.00`/lot round-trip commission + conservative spread/slippage sensitivity (`0.5` & `1.0` pip stress).

## 3. Data, Calibration & Rejection Criteria
* **Normal-Market Calibration Window:** `2027-01-05` to `2027-02-04` (pending `BLK-04` completion and owner approval).
* **Independent OOS Methodology:** Walk-forward folds + untouched holdout with Holm/BHY multiple-testing adjustment and block-bootstrap 95% CI.
* **Mandatory Rejection Criteria:** Reject immediately if holdout expectancy `<= 0R`, `Holm p >= 0.05`, or edge vanishes under `1.0`-pip cost stress.
