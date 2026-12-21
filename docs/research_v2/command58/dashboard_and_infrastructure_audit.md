# BITDEX — Command 58: Dashboard & Infrastructure Audit (Phases 5 & 6)
Generated UTC: `2026-12-21T16:18:00Z`

## 1. Dashboard & UI Audit (`dashboard/src/components/`)
* **Operational Views (`VERIFIED`):**
  * `LongTermStrategyView.tsx` calls `/api/v1/saas/longterm/opportunities`, `/api/v1/orders/positions?environment=DEMO&market_type=ALL`, `/api/v1/saas/customer/trading/hft/account-summary?account_id=17000694512`, `/preflight`, and `/execute`.
  * `ProtectionCenter.tsx` is wired into `AdminPanel.tsx` and `CustomerPortal.tsx` (calling `/api/backend/saas/customer/protection/status` and `/api/backend/saas/admin/protection/status`).
  * `tauric-dashboard-staging` (`127.0.0.1:33900`) responds `HTTP 200`.
* **Gaps / Needs Fix (`NEEDS_FIX`):**
  * `StrategyCentre.tsx`, `StrategyCard.tsx`, `StrategyDetail.tsx`, `StrategyPerformance.tsx`, `StrategyStatusBadge.tsx`, and `MarketSuitabilityPanel.tsx` are **untracked files** in `dashboard/src/components/` and are **not imported** into `CustomerPortal.tsx` or `InstitutionalTradingDashboard.tsx`.
  * `StrategyCentre.tsx` accepts static `strategies = []` prop with no backend fetch wired yet.
  * **Prioritized UI Plan (Requires Approval):** (1) Wire `StrategyCentre` into `CustomerPortal.tsx` with a live read-only strategy registry API; (2) verify `/api/backend/...` Next.js rewrite for `ProtectionCenter.tsx`; (3) add explicit `BLK-01`/`BLK-04`/`BLK-05` readiness badges.

## 2. Infrastructure & Deployment Audit (`VERIFIED`)
* **VPS Resources:** Uptime `63d 23h`, load `0.36`, RAM `2,390 / 7,941 MB` used (`5,550 MB` available), disk `68G / 96G` (`70%`, `29G` free).
* **PM2 Processes:**
  * Production (`#0 tauric-backend` `8001`, `#1 tauric-dashboard` `3000`): `online`, untouched.
  * Staging (`#3 tauric-backend-staging` `8002`, `#5 tauric-dashboard-staging` `33900`, `#11 bitdex-longterm-protection-watchdog-staging`): `online`.
  * Disabled/Stopped daemons (`#7`, `#12`, `#13`, `#16`): `stopped` (`#16` historical `restart_time = 2,312,332` before Command 22).
* **Health Endpoint (`/api/v1/health` on `8002`):** `status = HEALTHY`, `live_trading_locked = true`, `read_only_mode = true`, `venice = CONNECTED`, **`jev = HTTP_401` (`NEEDS_FIX`)**.
* **SQLite Integrity:** All 6 `.db` files under `/opt/tauric-platform-staging/backend/data/` (`saas.db`, `saas_platform.db`, `shadow_validation.db`, `tauric.db`, `tauric_saas.db`, `tauric_staging.db`) pass `PRAGMA quick_check = ok`.
* **Security & Nginx:** `/etc/nginx/sites-available/tauric-portal.conf` proxies `80/443`; `.env` files and `credential_vault.json` are `0600` (`root:root`).
* **Repo Hygiene (`NEEDS_FIX`):** Staging working tree has uncommitted edits (`saas_admin.py`, `saas_customer.py`, `CustomerPortal.tsx`, etc.) and `.bak_*` backup files.
