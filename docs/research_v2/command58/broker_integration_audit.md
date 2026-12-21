# BITDEX — Command 58: Broker & Account Integration Audit (Phase 2)
Generated UTC: `2026-12-21T16:18:00Z`

## 1. Direct Exness Trader API (`trader_api_adapter.py` + `corrected_http_and_cache.py`)
* **Authentication & Signing (`VERIFIED`):** Uses `EXN-API-KEY` token + Ed25519 signature (`sign_request()`, lines 203–285) with `credential_vault.json` (`0600` permissions) and `.env` (`0600`).
* **HTTP Reuse & Caching (`VERIFIED`):** Staged `corrected_http_and_cache.py` + `_get_persistent_http_client()` (`trader_api_adapter.py:1205`) eliminate per-request `httpx.AsyncClient` churn; `get_account_configuration()` (`30s` TTL), `get_account_limits()` (`60s` TTL), and `get_trading_snapshot()` (`1.5s` TTL) use `_get_coalesce_lock()`.
* **Rate-Limit & Error Handling (`VERIFIED`):** `_ap_request()` handles `429` retry/backoff and returns `503 ACCESS_POINT_UNRESOLVED` fail-closed when access point discovery fails.
* **Symbol Specs, Pip/Point/Tick (`VERIFIED`):** `contract_specifications.json` (`EURUSD`/`GBPUSD`/`AUDUSD`: `0.00001` point, `0.0001` pip; `USDJPY`: `0.001` point, `0.01` pip; `XAUUSD`: `0.001` point, `0.01` pip, `100` oz contract).
* **Margin & Currency Conversion (`READY` in `canonical_margin_engine.py`, `BLOCKED` by `BLK-01`):** `canonical_margin_engine.py` fixes the `shared_risk_manager.py:308` `161.8x` `USDJPY` conversion defect using `Decimal` arithmetic and explicit pair direction, and `revised_margin_guard.py` fails closed when `BLK-01` is unresolved.
* **Missing Evidence Checklist (`BLK-01`):**
  1. Effective leverage (`1:2000` vs equity tiers) on `17000694512` (`dx.2.trial.raw`).
  2. Precedence between `1:2000` (`0.05%`) and `/conditions` `margin_percent = "1"` (`1.0%` vs `1.0x`).
  3. Account-specific `HEDGING` mode and `0%` hedged-margin confirmation.
  4. Exact dynamic vs. fixed formula and HMR exceptions across all 5 instruments.
  5. Swap-free eligibility for real accounts (`DEMO` confirmed `$0.00` overnight swap/admin by support).
