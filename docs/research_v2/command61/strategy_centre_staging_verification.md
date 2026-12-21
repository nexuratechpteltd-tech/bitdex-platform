# BITDEX — Command 61: Strategy Centre Staging Verification
Generated UTC: `2026-12-21T20:39:00Z` | Status: **`NEEDS_FIX`** (API `200` on `/api/v1/saas/customer/strategies`, UI URL mismatch + Browser `NOT_TESTED`)

## 1. Pre-Existing TypeScript Errors (`VERIFIED`)
`tsc --noEmit` errors in `CustomerPortal.tsx` (lines 69, 184, 2231), `LongTermStrategyView.tsx` (lines 348, 485, 624, 630), `FourEngineDecisionBoard.tsx`, and `UnifiedSignalDashboard.tsx` are pre-existing and unrelated to `StrategyCentre.tsx` / `Strategy*` / `MarketSuitabilityPanel.tsx` (which have **0** TS errors).

## 2. API Authentication & Route Path Finding (`NEEDS_FIX` in UI)
* Unauthenticated `GET /api/v1/customer/strategies` returned `HTTP 401` (`UNAUTHORIZED_API_REQUEST`).
* Authenticated `TestClient` (ephemeral in-memory `AuthManager.get_user_from_token` fixture, zero secrets):
  * `GET /api/v1/customer/strategies` → **`HTTP 404 Not Found`**
  * `GET /api/v1/saas/customer/strategies` → **`HTTP 200 OK`** (`real_trading_permanently_locked: True`, `4` strategies: `LT_STRUCTURE_EURUSD_A`, `LT_STRUCTURE_EURUSD_A2`, `LT_STRUCTURE_EURUSD_B`, `EURUSD_DONCHIAN_BENCHMARK`, all `execution_eligible: False`).
* **UI Bug Found:** `StrategyCentre.tsx` fetches `/api/v1/customer/strategies` instead of `/api/v1/saas/customer/strategies`.

## 3. PM2 #5 & Browser Status (`NOT_TESTED`)
`PM2 #5` (`tauric-dashboard-staging`) was **not** rebuilt or restarted; live browser rendering remains `NOT_TESTED`.
