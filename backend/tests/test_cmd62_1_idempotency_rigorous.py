"""
BITDEX Command 62.1 — Rigorous Durable Idempotency Verification.
Tests all 8 concurrency, crash-window, and persistence scenarios using isolated tmp_path SQLite DBs.
Zero REAL or DEMO broker orders.
"""

from __future__ import annotations
import asyncio
import hashlib
import json
import os
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock
import pytest

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.services.brokers.execution_router import CentralExecutionRouter


def _make_adapter(place_side_effect=None, return_val=None):
    adapter = MagicMock()
    adapter.environment = "DEMO"
    adapter.account_id = "17000694512"
    adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    if place_side_effect is not None:
        adapter.place_market_order = AsyncMock(side_effect=place_side_effect)
    else:
        adapter.place_market_order = AsyncMock(return_value=return_val or {"status": "SUBMITTED", "order_id": "ORD-621"})
    return adapter


@pytest.mark.asyncio
async def test_1_concurrent_same_key_and_payload(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "c1.db")
    adapter = _make_adapter()
    ctx = CentralExecutionRouter._get_or_create_context("u1", "c1", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (adapter, ctx, {})))

    r1, r2 = await asyncio.gather(
        CentralExecutionRouter.route_place_market_order(conn, "u1", "EURUSD", "BUY", 0.01, idempotency_key="conc-same", dry_run=True),
        CentralExecutionRouter.route_place_market_order(conn, "u1", "EURUSD", "BUY", 0.01, idempotency_key="conc-same", dry_run=True),
    )
    conn.close()
    assert adapter.place_market_order.await_count == 1
    assert r1["order_id"] == "ORD-621" and r2["order_id"] == "ORD-621"
    assert r2.get("idempotent_replay") is True


@pytest.mark.asyncio
async def test_2_concurrent_same_key_conflicting_payload(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "c2.db")
    adapter = _make_adapter()
    ctx = CentralExecutionRouter._get_or_create_context("u2", "c2", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (adapter, ctx, {})))

    results = await asyncio.gather(
        CentralExecutionRouter.route_place_market_order(conn, "u2", "EURUSD", "BUY", 0.01, idempotency_key="conc-diff", dry_run=True),
        CentralExecutionRouter.route_place_market_order(conn, "u2", "EURUSD", "SELL", 0.02, idempotency_key="conc-diff", dry_run=True),
        return_exceptions=True,
    )
    conn.close()
    assert adapter.place_market_order.await_count == 1
    assert isinstance(results[1], ValueError) and "IDEMPOTENCY_KEY_CONFLICT" in str(results[1])


@pytest.mark.asyncio
async def test_3_and_4_restart_while_in_flight_and_crash_window(tmp_path, monkeypatch):
    db_path = tmp_path / "c34.db"
    conn1 = sqlite3.connect(db_path)
    adapter = _make_adapter()
    ctx = CentralExecutionRouter._get_or_create_context("u3", "c3", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (adapter, ctx, {})))

    # Simulate crash between broker submission and COMPLETED persistence:
    # place_market_order succeeds, then we simulate abrupt process death before COMPLETED commit
    # by pre-seeding the exact IN_FLIGHT state that exists in that crash window.
    ph = hashlib.sha256(json.dumps({"symbol": "EURUSD", "side": "BUY", "volume": 0.01, "sl": None, "tp": None, "comment": "BITDEX-SCALP", "dry_run": True}, sort_keys=True).encode()).hexdigest()
    with conn1:
        conn1.execute("CREATE TABLE router_idempotency_keys (user_id TEXT NOT NULL, account_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload_hash TEXT NOT NULL, status TEXT NOT NULL, response_json TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY (user_id, account_id, idempotency_key))")
        conn1.execute("INSERT INTO router_idempotency_keys VALUES ('u3', '17000694512', 'k-crash', ?, 'IN_FLIGHT', NULL, 't0', 't0')", (ph,))
    conn1.close()

    # Simulated restart with new connection: blocks blind retry
    conn2 = sqlite3.connect(db_path)
    with pytest.raises(RuntimeError, match="IDEMPOTENCY_KEY_IN_FLIGHT"):
        await CentralExecutionRouter.route_place_market_order(conn2, "u3", "EURUSD", "BUY", 0.01, idempotency_key="k-crash", dry_run=True)
    conn2.close()
    assert adapter.place_market_order.await_count == 0


@pytest.mark.asyncio
async def test_5_and_6_retry_after_failed_and_replay_after_completed(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "c56.db")
    ctx = CentralExecutionRouter._get_or_create_context("u5", "c5", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()

    fail_adapter = _make_adapter(place_side_effect=RuntimeError("broker timeout"))
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (fail_adapter, ctx, {})))
    with pytest.raises(RuntimeError, match="broker timeout"):
        await CentralExecutionRouter.route_place_market_order(conn, "u5", "EURUSD", "BUY", 0.01, idempotency_key="k-f", dry_run=True)
    with pytest.raises(RuntimeError, match="IDEMPOTENCY_KEY_FAILED"):
        await CentralExecutionRouter.route_place_market_order(conn, "u5", "EURUSD", "BUY", 0.01, idempotency_key="k-f", dry_run=True)
    assert fail_adapter.place_market_order.await_count == 1

    ok_adapter = _make_adapter(return_val={"status": "SUBMITTED", "order_id": "ORD-OK"})
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (ok_adapter, ctx, {})))
    r1 = await CentralExecutionRouter.route_place_market_order(conn, "u5", "EURUSD", "BUY", 0.01, idempotency_key="k-ok", dry_run=True)
    r2 = await CentralExecutionRouter.route_place_market_order(conn, "u5", "EURUSD", "BUY", 0.01, idempotency_key="k-ok", dry_run=True)
    conn.close()
    assert r1["order_id"] == "ORD-OK" and r2.get("idempotent_replay") is True
    assert ok_adapter.place_market_order.await_count == 1


@pytest.mark.asyncio
async def test_7_database_transaction_failure_fails_closed(tmp_path, monkeypatch):
    conn = sqlite3.connect(tmp_path / "c7.db")
    conn.close()  # Closed connection forces ProgrammingError on transaction
    adapter = _make_adapter()
    ctx = CentralExecutionRouter._get_or_create_context("u7", "c7", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (adapter, ctx, {})))

    with pytest.raises(sqlite3.ProgrammingError):
        await CentralExecutionRouter.route_place_market_order(conn, "u7", "EURUSD", "BUY", 0.01, idempotency_key="k-dberr", dry_run=True)
    assert adapter.place_market_order.await_count == 0


@pytest.mark.asyncio
async def test_8_duplicate_requests_separate_db_connections(tmp_path, monkeypatch):
    db_path = tmp_path / "c8.db"
    conn_a = sqlite3.connect(db_path)
    adapter = _make_adapter(return_val={"status": "SUBMITTED", "order_id": "ORD-SEP"})
    ctx = CentralExecutionRouter._get_or_create_context("u8", "c8", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (adapter, ctx, {})))

    r_a = await CentralExecutionRouter.route_place_market_order(conn_a, "u8", "EURUSD", "BUY", 0.01, idempotency_key="k-sep", dry_run=True)
    conn_a.close()

    conn_b = sqlite3.connect(db_path)
    ctx.seen_idempotency_keys.clear()
    r_b = await CentralExecutionRouter.route_place_market_order(conn_b, "u8", "EURUSD", "BUY", 0.01, idempotency_key="k-sep", dry_run=True)
    conn_b.close()
    assert r_a["order_id"] == "ORD-SEP" and r_b.get("idempotent_replay") is True
    assert adapter.place_market_order.await_count == 1
