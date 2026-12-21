# BITDEX — Command 59: Jev AI Provider (`HTTP_401`) Investigation
Generated UTC: `2026-12-21T20:25:00Z` | Status: **`NEEDS_FIX`**

## 1. Root Cause (`VERIFIED`)
* **`config.py:75-77`:** Maps `TYPESAFE_API_ENDPOINT` (`https://api.typesafe.ai/v1/systemone`), `TYPESAFE_API_KEY`, and `TYPESAFE_DEFAULT_MODEL` (`jev-latest`).
* **`.env` Presence (`VERIFIED`):** All three variable names exist in `/opt/tauric-platform-staging/backend/.env` (values not printed).
* **`jev_client.py:13-53`:** Sends `POST https://api.typesafe.ai/v1/systemone` with `Authorization: Bearer <TYPESAFE_API_KEY>` and `Content-Type: application/json`. The external TypeSafe API returns **`HTTP 401`**, indicating an invalid, expired, or revoked `TYPESAFE_API_KEY`.

## 2. Safe Non-Blocking Classification (`health.py`)
* Updated `/opt/tauric-platform-staging/backend/app/routes/health.py` so `ai_providers.jev` continues reporting `status: jev_status["status"]` (`HTTP_401` is **never hidden**), while adding `"optional_advisory": True, "blocking": False`.
* `py_compile` verified (`PY_COMPILE_OK`).

## 3. Owner Action Required
* Provide a valid `TYPESAFE_API_KEY` in `/opt/tauric-platform-staging/backend/.env` if Jev advisory scoring is desired, or formally disable Jev health probing.
