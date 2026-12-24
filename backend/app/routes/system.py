from fastapi import APIRouter
from ..services.system_metrics import get_system_health
from ..services.venice_client import venice_client

router = APIRouter(prefix="/system", tags=["System"])

@router.get("")
async def get_system_status():
    metrics = get_system_health()
    venice = await venice_client.check_connectivity()
    
    return {
        "server": metrics,
        "ai_connectivity": venice,
        "security_policy": {
            "live_trading": "STRICTLY_DISABLED",
            "api_keys_exposed": False,
            "read_only": True
        }
    }

@router.get("/venice/test")
async def test_venice_connection():
    return await venice_client.check_connectivity()


# ── Read-Only Truthful System Status (BITDEX-WEB-06E / 06F) ──────────────────
from datetime import datetime, timezone
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional
from fastapi import Depends, HTTPException
from ..services.auth_manager import get_current_user
from ..services.market_integrity import market_integrity, classify as _mi_classify

_DEFAULT_SAAS_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "tauric_saas.db",
)
_DEFAULT_FUTURES_DB_PATH = _DEFAULT_SAAS_DB_PATH


def _mask_id(val: Optional[Any]) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    return f"***{s[-4:]}" if len(s) >= 4 else "***"


def _epoch_to_iso(ts: Optional[float]) -> Optional[str]:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return None


def _read_market_integrity_ro(now_epoch: float) -> Dict[str, Any]:
    providers_out: List[Dict[str, Any]] = []
    symbols_out: List[Dict[str, Any]] = []
    try:
        for pname, pstate in sorted(getattr(market_integrity, "providers", {}).items()):
            conn_state = str(getattr(pstate, "connection_state", "UNAVAILABLE") or "UNAVAILABLE")
            last_msg_ts = getattr(pstate, "last_message_ts", None)
            last_ok_ts = getattr(pstate, "last_success_ts", None)
            providers_out.append({
                "provider_name": pname,
                "source_classification": "PUBLIC_INDICATIVE",
                "connection_state": conn_state,
                "last_message_utc": _epoch_to_iso(last_msg_ts),
                "last_success_utc": _epoch_to_iso(last_ok_ts),
            })

        for _key, rec in sorted(getattr(market_integrity, "records", {}).items()):
            pname = rec.get("provider")
            sym = rec.get("symbol")
            prov_ts = rec.get("provider_ts")
            recv_ts = rec.get("receipt_ts")
            last_ok_ts = rec.get("last_success_ts")
            prov_age = round(max(0.0, now_epoch - float(prov_ts)), 3) if prov_ts is not None else None
            recv_age = round(max(0.0, now_epoch - float(recv_ts)), 3) if recv_ts is not None else None

            live_max, delayed_max = market_integrity._thresholds(pname) if hasattr(market_integrity, "_thresholds") else (15.0, 60.0)
            pstate = getattr(market_integrity, "providers", {}).get(pname)
            conn_state = str(getattr(pstate, "connection_state", "UNAVAILABLE") or "UNAVAILABLE") if pstate is not None else "UNAVAILABLE"
            is_connected = conn_state.upper() in ("CONNECTED", "POLLING")
            market_open = rec.get("market_open")

            # Classify strictly from provider_data_age_sec; never substitute receipt_ts
            if prov_age is None:
                status = "UNAVAILABLE"
            else:
                status = _mi_classify(prov_age, live_max, delayed_max, connected=is_connected)
                if pname == "yahoo_fx_metals" and market_open is False and status == "LIVE":
                    status = "DELAYED"

            sym_entry: Dict[str, Any] = {
                "symbol": sym,
                "provider_name": pname,
                "source_classification": "PUBLIC_INDICATIVE",
                "provider_timestamp_utc": _epoch_to_iso(prov_ts),
                "server_receipt_timestamp_utc": _epoch_to_iso(recv_ts),
                "last_success_timestamp_utc": _epoch_to_iso(last_ok_ts),
                "provider_data_age_sec": prov_age,
                "server_receipt_age_sec": recv_age,
                "status": status,
            }
            if market_open is not None:
                sym_entry["market_open"] = bool(market_open)
            symbols_out.append(sym_entry)
    except Exception:
        return {
            "source_classification": "PUBLIC_INDICATIVE",
            "exness_broker_quotes": False,
            "status": "UNAVAILABLE",
            "providers": [],
            "symbols": [],
        }

    return {
        "source_classification": "PUBLIC_INDICATIVE",
        "exness_broker_quotes": False,
        "status": "OBSERVED" if (providers_out or symbols_out) else "UNAVAILABLE",
        "providers": providers_out,
        "symbols": symbols_out,
    }


def _open_sqlite_ro(db_path: str) -> sqlite3.Connection:
    if not os.path.exists(db_path):
        raise FileNotFoundError("DB_MISSING")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _read_exness_connections_ro(user_id: str, db_path: str) -> Dict[str, Any]:
    try:
        conn = _open_sqlite_ro(db_path)
    except Exception:
        return {"status_source": "DATABASE_UNAVAILABLE", "broker_ping_performed": False, "accounts": []}
    try:
        rows = conn.execute(
            "SELECT account_login, account_type, verification_status, environment_confirmed_by, is_active, created_at "
            "FROM exness_demo_connections WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return {"status_source": "TABLE_UNAVAILABLE", "broker_ping_performed": False, "accounts": []}
        return {"status_source": "QUERY_FAILED", "broker_ping_performed": False, "accounts": []}
    except Exception:
        return {"status_source": "QUERY_FAILED", "broker_ping_performed": False, "accounts": []}
    finally:
        conn.close()

    if not rows:
        return {"status_source": "NO_RECORDS_FOR_USER", "broker_ping_performed": False, "accounts": []}

    accounts = []
    for r in rows:
        accounts.append({
            "account_login_masked": _mask_id(r["account_login"]),
            "account_type": r["account_type"],
            "verification_status": r["verification_status"],
            "environment_confirmed_by": r["environment_confirmed_by"],
            "db_is_active_flag": bool(r["is_active"]),
            "last_verified_at_utc": None,
            "created_at": r["created_at"],
        })
    return {"status_source": "DB_RECORD_ONLY", "broker_ping_performed": False, "accounts": accounts}


def _read_futures_kill_switch_ro(user_id: str, db_path: str) -> Dict[str, Any]:
    try:
        conn = _open_sqlite_ro(db_path)
    except Exception:
        return {"scope": "ACCOUNT_LEVEL", "status_source": "DATABASE_UNAVAILABLE", "accounts": []}
    try:
        rows = conn.execute(
            "SELECT account_id, environment, trading_locked, kill_switch_active "
            "FROM futures_accounts WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return {"scope": "ACCOUNT_LEVEL", "status_source": "TABLE_UNAVAILABLE", "accounts": []}
        return {"scope": "ACCOUNT_LEVEL", "status_source": "QUERY_FAILED", "accounts": []}
    except Exception:
        return {"scope": "ACCOUNT_LEVEL", "status_source": "QUERY_FAILED", "accounts": []}
    finally:
        conn.close()

    if not rows:
        return {"scope": "ACCOUNT_LEVEL", "status_source": "NO_RECORDS_FOR_USER", "accounts": []}

    accounts = []
    for r in rows:
        ks = r["kill_switch_active"]
        state = "ACTIVE" if ks == 1 else ("INACTIVE" if ks == 0 else "UNAVAILABLE")
        accounts.append({
            "account_id_masked": _mask_id(r["account_id"]),
            "environment": r["environment"],
            "trading_locked": bool(r["trading_locked"]) if r["trading_locked"] is not None else None,
            "kill_switch_state": state,
        })
    return {"scope": "ACCOUNT_LEVEL", "status_source": "DB_RECORD_ONLY", "accounts": accounts}


@router.get("/status")
async def get_truthful_system_status(
    user: Dict[str, Any] = Depends(get_current_user),
) -> Dict[str, Any]:
    """Strictly read-only system status endpoint. Zero broker, AI, or external network calls."""
    raw_uid = user.get("user_id") if isinstance(user, dict) else None
    user_id = str(raw_uid).strip() if raw_uid is not None else ""
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid authenticated user identity.")

    now_epoch = time.time()
    return {
        "backend": {
            "status": "RESPONDING",
            "scope": "ENDPOINT_PROCESS_ONLY",
            "checked_at_utc": _epoch_to_iso(now_epoch),
            "source": "ACTUAL_BACKEND_OBSERVATION",
        },
        "market_data": _read_market_integrity_ro(now_epoch),
        "broker_connections": _read_exness_connections_ro(user_id, _DEFAULT_SAAS_DB_PATH),
        "safety": {
            "real_trading_permanently_locked": {
                "value": True,
                "source": "CODE_DECLARATION",
                "global_enforcement_verified": False,
            },
            "adapter_live_execution_locked": {
                "value": True,
                "scope": "ADAPTER_DEFAULT_ONLY",
                "global_enforcement_verified": False,
            },
            "kill_switch": _read_futures_kill_switch_ro(user_id, _DEFAULT_FUTURES_DB_PATH),
        },
        "engines": {
            "tauric": "UNVERIFIED",
            "jev": "RESEARCH_ONLY_UNAVAILABLE",
            "cipher": "UNVERIFIED",
            "octobot": "UNVERIFIED",
        },
    }
