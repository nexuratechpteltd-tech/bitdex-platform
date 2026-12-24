"""Tests for GET /api/v1/system/status (BITDEX-WEB-06E / 06F)."""
import hashlib
import sqlite3
import time
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routes import system as system_route
from app.services.auth_manager import get_current_user
from app.services.market_integrity import ProviderState


def _build_saas_db(path: str) -> None:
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
    conn.commit()
    conn.close()


def _build_futures_db(path: str) -> None:
    conn = sqlite3.connect(path)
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
    conn.execute("INSERT INTO futures_accounts VALUES (?, ?, ?, ?, ?)", ("FUT-99887766", "user-a", "DEMO", 1, 1))
    conn.execute("INSERT INTO futures_accounts VALUES (?, ?, ?, ?, ?)", ("FUT-11223344", "user-b", "DEMO", 1, 0))
    conn.commit()
    conn.close()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def test_unauthenticated_and_empty_user_rejected():
    app = FastAPI()
    app.include_router(system_route.router, prefix="/api/v1")
    client = TestClient(app)
    assert client.get("/api/v1/system/status").status_code == 401

    app.dependency_overrides[get_current_user] = lambda: {"user_id": "   ", "role": "CUSTOMER"}
    assert client.get("/api/v1/system/status").status_code == 401

    app.dependency_overrides[get_current_user] = lambda: {"user_id": None, "role": "CUSTOMER"}
    assert client.get("/api/v1/system/status").status_code == 401


def test_separate_dbs_tenant_isolation_inactive_killswitch_and_readonly(tmp_path, monkeypatch):
    saas_db = str(tmp_path / "saas.db")
    fut_db = str(tmp_path / "futures.db")
    _build_saas_db(saas_db)
    _build_futures_db(fut_db)
    sha_saas = _sha256(saas_db)
    sha_fut = _sha256(fut_db)

    monkeypatch.setattr(system_route, "_DEFAULT_SAAS_DB_PATH", saas_db)
    monkeypatch.setattr(system_route, "_DEFAULT_FUTURES_DB_PATH", fut_db)
    monkeypatch.setattr(
        system_route.venice_client,
        "check_connectivity",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("External AI/network call forbidden")),
    )

    app = FastAPI()
    app.include_router(system_route.router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: {"user_id": "user-b", "role": "CUSTOMER"}
    client = TestClient(app)

    resp = client.get("/api/v1/system/status")
    assert resp.status_code == 200
    body = resp.json()
    raw = resp.text

    assert body["backend"]["status"] == "RESPONDING"
    assert body["backend"]["scope"] == "ENDPOINT_PROCESS_ONLY"
    assert "SECRET_ENC_B" not in raw
    assert "17000694512" not in raw
    assert "17000660016" not in raw
    assert "FUT-99887766" not in raw

    assert body["broker_connections"]["accounts"][0]["account_login_masked"] == "***4512"
    assert body["safety"]["kill_switch"]["accounts"][0]["account_id_masked"] == "***3344"
    assert body["safety"]["kill_switch"]["accounts"][0]["kill_switch_state"] == "INACTIVE"
    assert body["safety"]["real_trading_permanently_locked"]["global_enforcement_verified"] is False
    assert _sha256(saas_db) == sha_saas
    assert _sha256(fut_db) == sha_fut


def test_market_integrity_real_fields_and_freshness_rules(monkeypatch):
    now = time.time()
    p_conn = ProviderState("binance_spot", "websocket", "wss://example")
    p_conn.connection_state = "CONNECTED"
    p_conn.last_message_ts = now - 2.0
    p_conn.last_success_ts = now - 2.0

    p_disc = ProviderState("yahoo_fx_metals", "rest_poll", "https://example")
    p_disc.connection_state = "DISCONNECTED"
    p_disc.last_message_ts = now - 10.0
    p_disc.last_success_ts = now - 10.0

    monkeypatch.setattr(system_route.market_integrity, "providers", {"binance_spot": p_conn, "yahoo_fx_metals": p_disc})
    monkeypatch.setattr(
        system_route.market_integrity,
        "records",
        {
            "binance_spot:BTCUSDT": {
                "provider": "binance_spot",
                "symbol": "BTCUSDT",
                "provider_ts": now - 3.0,
                "receipt_ts": now - 1.0,
                "last_success_ts": now - 1.0,
            },
            "binance_spot:ETHUSDT": {
                "provider": "binance_spot",
                "symbol": "ETHUSDT",
                "provider_ts": None,
                "receipt_ts": now - 1.0,
                "last_success_ts": now - 1.0,
            },
            "binance_spot:SOLUSDT": {
                "provider": "binance_spot",
                "symbol": "SOLUSDT",
                "provider_ts": now - 300.0,
                "receipt_ts": now - 1.0,
                "last_success_ts": now - 1.0,
            },
            "yahoo_fx_metals:XAUUSD": {
                "provider": "yahoo_fx_metals",
                "symbol": "XAUUSD",
                "provider_ts": now - 3.0,
                "receipt_ts": now - 1.0,
                "last_success_ts": now - 1.0,
            },
        },
    )

    out = system_route._read_market_integrity_ro(now)
    assert out["source_classification"] == "PUBLIC_INDICATIVE"
    assert out["exness_broker_quotes"] is False

    by_prov = {p["provider_name"]: p for p in out["providers"]}
    assert by_prov["binance_spot"]["connection_state"] == "CONNECTED"
    assert by_prov["yahoo_fx_metals"]["connection_state"] == "DISCONNECTED"

    by_sym = {s["symbol"]: s for s in out["symbols"]}
    assert by_sym["BTCUSDT"]["status"] == "LIVE"
    assert by_sym["ETHUSDT"]["provider_data_age_sec"] is None
    assert by_sym["ETHUSDT"]["server_receipt_age_sec"] is not None
    assert by_sym["ETHUSDT"]["status"] == "UNAVAILABLE"
    assert by_sym["SOLUSDT"]["status"] != "LIVE"
    assert by_sym["XAUUSD"]["status"] != "LIVE"


def test_database_failure_and_query_failed_classifications(tmp_path):
    missing = str(tmp_path / "missing.db")
    assert system_route._read_exness_connections_ro("user-a", missing)["status_source"] == "DATABASE_UNAVAILABLE"

    empty = str(tmp_path / "empty.db")
    sqlite3.connect(empty).close()
    assert system_route._read_exness_connections_ro("user-a", empty)["status_source"] == "TABLE_UNAVAILABLE"
    assert system_route._read_futures_kill_switch_ro("user-a", empty)["status_source"] == "TABLE_UNAVAILABLE"

    # Bad schema -> QUERY_FAILED (missing columns)
    bad = str(tmp_path / "bad.db")
    c = sqlite3.connect(bad)
    c.execute("CREATE TABLE exness_demo_connections (id INTEGER)")
    c.execute("CREATE TABLE futures_accounts (id INTEGER)")
    c.commit()
    c.close()
    assert system_route._read_exness_connections_ro("user-a", bad)["status_source"] == "QUERY_FAILED"
    assert system_route._read_futures_kill_switch_ro("user-a", bad)["status_source"] == "QUERY_FAILED"


def test_polling_provider_live_and_yahoo_market_closed_not_live(monkeypatch):
    now = time.time()
    p_poll_cg = ProviderState("coingecko", "rest_poll", "https://example")
    p_poll_cg.connection_state = "POLLING"
    p_poll_cg.last_message_ts = now - 5.0
    p_poll_cg.last_success_ts = now - 5.0

    p_poll_fx = ProviderState("yahoo_fx_metals", "rest_poll", "https://example")
    p_poll_fx.connection_state = "POLLING"
    p_poll_fx.last_message_ts = now - 5.0
    p_poll_fx.last_success_ts = now - 5.0

    monkeypatch.setattr(system_route.market_integrity, "providers", {"coingecko": p_poll_cg, "yahoo_fx_metals": p_poll_fx})
    monkeypatch.setattr(
        system_route.market_integrity,
        "records",
        {
            "coingecko:BTC": {
                "provider": "coingecko",
                "symbol": "BTC",
                "provider_ts": now - 5.0,
                "receipt_ts": now - 2.0,
                "last_success_ts": now - 2.0,
            },
            "yahoo_fx_metals:XAUUSD": {
                "provider": "yahoo_fx_metals",
                "symbol": "XAUUSD",
                "provider_ts": now - 5.0,
                "receipt_ts": now - 2.0,
                "last_success_ts": now - 2.0,
                "market_open": False,
            },
        },
    )

    out = system_route._read_market_integrity_ro(now)
    by_sym = {s["symbol"]: s for s in out["symbols"]}
    assert by_sym["BTC"]["status"] == "LIVE"
    assert by_sym["XAUUSD"]["market_open"] is False
    assert by_sym["XAUUSD"]["status"] == "DELAYED"
