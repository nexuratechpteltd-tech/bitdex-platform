"""Tests for GET /api/v1/system/status (BITDEX-WEB-06E)."""
import hashlib
import os
import sqlite3
import time
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import system as system_route
from app.services.auth_manager import get_current_user


def _build_test_db(path: str) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE exness_demo_connections (
            connection_id TEXT,
            user_id TEXT,
            account_login TEXT,
            account_type TEXT,
            verification_status TEXT,
            environment_confirmed_by TEXT,
            is_active INTEGER,
            encrypted_credentials TEXT,
            api_key TEXT,
            created_at TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO exness_demo_connections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("C1", "user-a", "17000660016", "DEMO", "ACCOUNT_DATA_VERIFIED", "PROVIDER_VERIFIED", 1, "SECRET_ENC_A", "SECRET_KEY_A", "2026-11-06T10:19:36Z"),
    )
    conn.execute(
        "INSERT INTO exness_demo_connections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("C2", "user-b", "17000694512", "DEMO", "ACCOUNT_DATA_VERIFIED", "PROVIDER_VERIFIED", 1, "SECRET_ENC_B", "SECRET_KEY_B", "2026-11-09T23:30:03Z"),
    )
    conn.execute(
        """
        CREATE TABLE futures_accounts (
            account_id TEXT,
            user_id TEXT,
            environment TEXT,
            trading_locked INTEGER,
            kill_switch_active INTEGER
        )
        """
    )
    conn.execute(
        "INSERT INTO futures_accounts VALUES (?, ?, ?, ?, ?)",
        ("FUT-99887766", "user-a", "DEMO", 1, 1),
    )
    conn.execute(
        "INSERT INTO futures_accounts VALUES (?, ?, ?, ?, ?)",
        ("FUT-11223344", "user-b", "DEMO", 1, 0),
    )
    conn.commit()
    conn.close()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def test_unauthenticated_rejected():
    app = FastAPI()
    app.include_router(system_route.router, prefix="/api/v1")
    client = TestClient(app)
    resp = client.get("/api/v1/system/status")
    assert resp.status_code == 401


def test_tenant_isolation_redaction_and_readonly_db(tmp_path, monkeypatch):
    db_file = str(tmp_path / "test_saas.db")
    _build_test_db(db_file)
    sha_before = _sha256(db_file)
    monkeypatch.setattr(system_route, "_DEFAULT_SAAS_DB_PATH", db_file)

    # Ensure venice_client is never called
    def _forbid(*args, **kwargs):
        raise AssertionError("External AI/network call must not occur")
    monkeypatch.setattr(system_route.venice_client, "check_connectivity", _forbid)

    app = FastAPI()
    app.include_router(system_route.router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-a", "role": "CUSTOMER"}
    client = TestClient(app)

    resp = client.get("/api/v1/system/status")
    assert resp.status_code == 200
    body = resp.json()
    raw = resp.text

    # No secrets, no unmasked logins, no tenant B data
    assert "SECRET_ENC_A" not in raw
    assert "SECRET_KEY_A" not in raw
    assert "17000660016" not in raw
    assert "17000694512" not in raw
    assert "FUT-11223344" not in raw

    # Tenant A masked data present
    assert body["broker_connections"]["status_source"] == "DB_RECORD_ONLY"
    assert body["broker_connections"]["broker_ping_performed"] is False
    assert len(body["broker_connections"]["accounts"]) == 1
    assert body["broker_connections"]["accounts"][0]["account_login_masked"] == "***0016"
    assert body["broker_connections"]["accounts"][0]["last_verified_at_utc"] is None

    # Account-level kill switch for tenant A only
    ks = body["safety"]["kill_switch"]
    assert ks["scope"] == "ACCOUNT_LEVEL"
    assert len(ks["accounts"]) == 1
    assert ks["accounts"][0]["account_id_masked"] == "***7766"
    assert ks["accounts"][0]["kill_switch_state"] == "ACTIVE"

    # Truthful lock declarations (never claim global enforcement)
    rt = body["safety"]["real_trading_permanently_locked"]
    assert rt["value"] is True
    assert rt["source"] == "CODE_DECLARATION"
    assert rt["global_enforcement_verified"] is False
    assert body["safety"]["adapter_live_execution_locked"]["global_enforcement_verified"] is False

    # Engines never fabricated
    assert body["engines"]["jev"] == "RESEARCH_ONLY_UNAVAILABLE"
    assert body["engines"]["tauric"] == "UNVERIFIED"

    # Database file byte-identical (read-only)
    assert _sha256(db_file) == sha_before


def test_independent_provider_and_receipt_timestamps(monkeypatch):
    now = time.time()
    monkeypatch.setattr(
        system_route.market_integrity,
        "records",
        {
            "binance_spot:BTCUSDT": {
                "provider": "binance_spot",
                "symbol": "BTCUSDT",
                "provider_ts": None,
                "received_at": now - 5.0,
            },
            "yahoo_fx_metals:XAUUSD": {
                "provider": "yahoo_fx_metals",
                "symbol": "XAUUSD",
                "provider_ts": now - 120.0,
                "received_at": None,
            },
        },
    )
    out = system_route._read_market_integrity_ro(now)
    assert out["source_classification"] == "PUBLIC_INDICATIVE"
    assert out["exness_broker_quotes"] is False
    by_sym = {s["symbol"]: s for s in out["symbols"]}
    assert by_sym["BTCUSDT"]["provider_data_age_sec"] is None
    assert by_sym["BTCUSDT"]["server_receipt_age_sec"] is not None
    assert by_sym["XAUUSD"]["provider_data_age_sec"] is not None
    assert by_sym["XAUUSD"]["server_receipt_age_sec"] is None


def test_database_failure_classifications(tmp_path, monkeypatch):
    # 1. Missing DB file
    missing_db = str(tmp_path / "does_not_exist.db")
    bc_missing = system_route._read_exness_connections_ro("user-a", missing_db)
    ks_missing = system_route._read_futures_kill_switch_ro("user-a", missing_db)
    assert bc_missing["status_source"] == "DATABASE_UNAVAILABLE"
    assert ks_missing["status_source"] == "DATABASE_UNAVAILABLE"

    # 2. Empty DB (missing tables)
    empty_db = str(tmp_path / "empty.db")
    sqlite3.connect(empty_db).close()
    bc_tbl = system_route._read_exness_connections_ro("user-a", empty_db)
    ks_tbl = system_route._read_futures_kill_switch_ro("user-a", empty_db)
    assert bc_tbl["status_source"] == "TABLE_UNAVAILABLE"
    assert ks_tbl["status_source"] == "TABLE_UNAVAILABLE"

    # 3. No records for authenticated user
    full_db = str(tmp_path / "full.db")
    _build_test_db(full_db)
    bc_none = system_route._read_exness_connections_ro("user-unknown", full_db)
    ks_none = system_route._read_futures_kill_switch_ro("user-unknown", full_db)
    assert bc_none["status_source"] == "NO_RECORDS_FOR_USER"
    assert ks_none["status_source"] == "NO_RECORDS_FOR_USER"
