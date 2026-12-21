# BITDEX — Command 60: Jev AI Provider Final Investigation
Generated UTC: `2026-12-21T20:33:00Z` | Status: **`NEEDS_FIX`**

## 1. Exact Root Cause & Boundaries
* **Configuration Mapping (`config.py:75-77`):** `TYPESAFE_API_ENDPOINT` (`https://api.typesafe.ai/v1/systemone`), `TYPESAFE_API_KEY`, `TYPESAFE_DEFAULT_MODEL` (`jev-latest`). All 3 keys exist in `/opt/tauric-platform-staging/backend/.env` (values never exposed).
* **Authentication Scheme (`jev_client.py:13-53`):** `POST https://api.typesafe.ai/v1/systemone` with `Authorization: Bearer <TYPESAFE_API_KEY>`, returning `HTTP 401`.
* **Confirmed vs. External Uncertainty:** Config mapping and Bearer scheme match `jev_client.py`; whether `HTTP 401` is caused by key expiry, revocation, or account-level access restriction on TypeSafe's server cannot be determined locally without an owner-verified key/account check.
* **Health Endpoint (`health.py`):** Preserves `status: HTTP_401` (never concealed) while flagging `optional_advisory: True, blocking: False` (live `PM2 #3` still serves pre-restart JSON until staging backend reload).

## 2. Owner Action Required
Provide a valid `TYPESAFE_API_KEY` for `/opt/tauric-platform-staging/backend/.env` (and reload `PM2 #3` when approved), or formally deprecate the Jev health probe.
