# BITDEX — Command 61: Exact Risk-Gate Rejection Evidence
Generated UTC: `2026-12-21T20:39:00Z`

## 1. Abnormal Spread Rejection (`test_a_exact_abnormal_spread_rejection` — `PASS`)
* **Target:** `CentralRiskGate.evaluate_full_gate` (`central_risk_gate.py:193-194`)
* **Inputs:** Valid `DEMO` adapter (`17000694512`), `equity = $1,000.0`, fresh `m5_candles` (`time = now - 30`), `atr_m5 = 1.00`, `spread_pts = 0.50` (`0.50 > MAX_SPREAD_TO_ATR_RATIO = 0.35`).
* **Observed Output:** `res["passed"] is False`, `res["error_code"] == "ERR_SPREAD_EXCEEDS_ATR_THRESHOLD"`, `adapter.place_market_order.assert_not_called()`.

## 2. Stale Market Data Rejection (`test_b_exact_stale_market_data_rejection` — `PASS`)
* **Target:** `CentralRiskGate.evaluate_full_gate` (`central_risk_gate.py:108-112`)
* **Stale Case (`m5_candles = [{"time": now - 900}]`, `age > MAX_DATA_AGE_SECONDS = 600`):** `res["passed"] is False`, `res["error_code"] == "ERR_STALE_MARKET_DATA"`, `adapter.place_market_order.assert_not_called()`.
* **Fresh Case (`m5_candles = [{"time": now - 30}]`):** `"4_FRESH_MARKET_DATA"` present in passed `checks`, `adapter.place_market_order.assert_not_called()`.
