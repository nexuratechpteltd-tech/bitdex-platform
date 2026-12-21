"""
BITDEX Command 62 — Verification Suite for Workstreams A, B, C, D, and E.
Strictly isolated (tmp_path SQLite DBs, mocked external HTTP/broker only).
Zero REAL or DEMO broker orders.
"""

from __future__ import annotations
import json
import os
import sqlite3
import sys
from unittest.mock import AsyncMock, MagicMock
import pytest

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter
from app.services.brokers.execution_router import CentralExecutionRouter
from app.services.brokers.central_risk_gate import CentralRiskGate
from app.services.brokers.trading_state_manager import TradingStateManager
from app.services.brokers.shared_risk_manager import SharedCentralRiskManager
from app.services.brokers.micro_scalping_engine import MicroScalpingEngine
from fastapi.testclient import TestClient
from app.main import app
from app.services.auth_manager import AuthManager


# ─── WORKSTREAM A: Position-Volume & Field Reconciliation ───

@pytest.mark.asyncio
async def test_ws_a_reconcile_account_all_10_cases(monkeypatch):
    adapter = ExnessTraderAPIAdapter(api_key="exnsk-test", api_secret="test-secret", account_id="17000694512")
    monkeypatch.setattr(adapter, "get_trade_history", AsyncMock(return_value=[]))

    # 1. Identical positions
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "EURUSD", "side": "BUY", "volume": 0.01, "entry_price": 1.07000}],
        "orders": [],
    }))
    r1 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}])
    assert r1["discrepancies"] == 0 and r1["discrepancy_details"] == []

    # 2. Missing broker position
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={"positions": [], "orders": []}))
    r2 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01}])
    assert r2["discrepancies"] == 1 and r2["discrepancy_details"][0]["type"] == "MISSING_AT_BROKER"

    # 3. Unexpected broker position
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P99", "symbol": "EURUSD", "volume": 0.02}], "orders": [],
    }))
    r3 = await adapter.reconcile_account(local_positions=[])
    assert r3["discrepancies"] == 1 and r3["discrepancy_details"][0]["type"] == "UNEXPECTED_AT_BROKER"

    # 4. Same ID with different volume
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "EURUSD", "volume": 0.05}], "orders": [],
    }))
    r4 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01}])
    assert r4["discrepancies"] == 1 and r4["discrepancy_details"][0]["type"] == "VOLUME_MISMATCH"

    # 5. Volume difference within tolerance (1e-7 <= 1e-6)
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "EURUSD", "volume": 0.0100001}], "orders": [],
    }))
    r5 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01}])
    assert r5["discrepancies"] == 0

    # 6. Volume difference outside tolerance (1e-4 > 1e-6)
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "EURUSD", "volume": 0.0101}], "orders": [],
    }))
    r6 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01}])
    assert r6["discrepancies"] == 1 and r6["discrepancy_details"][0]["field"] == "volume"

    # 7. Different symbol
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "GBPUSD", "volume": 0.01}], "orders": [],
    }))
    r7 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01}])
    assert r7["discrepancies"] == 1 and r7["discrepancy_details"][0]["type"] == "SYMBOL_MISMATCH"

    # 8. Different direction
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "EURUSD", "side": "SELL", "volume": 0.01}], "orders": [],
    }))
    r8 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01}])
    assert r8["discrepancies"] == 1 and r8["discrepancy_details"][0]["type"] == "DIRECTION_MISMATCH"

    # 9. Invalid/missing position ID
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"symbol": "EURUSD", "volume": 0.01}], "orders": [],
    }))
    r9 = await adapter.reconcile_account(local_positions=[{"symbol": "EURUSD", "volume": 0.01}])
    assert r9["discrepancies"] == 2

    # 10. Multiple simultaneous discrepancies
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={
        "positions": [{"position_id": "P1", "symbol": "GBPUSD", "side": "SELL", "volume": 0.05}], "orders": [],
    }))
    r10 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01}])
    assert r10["discrepancies"] == 3


# ─── WORKSTREAM B: Durable Order Idempotency ───

@pytest.mark.asyncio
async def test_ws_b_durable_router_idempotency(tmp_path, monkeypatch):
    db_path = tmp_path / "idem_router.db"
    conn = sqlite3.connect(db_path)

    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(return_value={"status": "SUBMITTED", "order_id": "ORD-DUR-1"})

    ctx = CentralExecutionRouter._get_or_create_context("u-b", "conn-b", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (fake_adapter, ctx, {})))

    # 1. First request
    r1 = await CentralExecutionRouter.route_place_market_order(conn, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-1", dry_run=True)
    assert r1["order_id"] == "ORD-DUR-1"

    # 2. Duplicate request
    r2 = await CentralExecutionRouter.route_place_market_order(conn, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-1", dry_run=True)
    assert r2.get("idempotent_replay") is True
    assert fake_adapter.place_market_order.await_count == 1

    # 3. Simulated process restart (clear in-memory cache + new DB connection)
    ctx.seen_idempotency_keys.clear()
    conn.close()
    conn2 = sqlite3.connect(db_path)
    conn2.row_factory = sqlite3.Row
    r3 = await CentralExecutionRouter.route_place_market_order(conn2, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-1", dry_run=True)
    assert r3.get("idempotent_replay") is True
    assert fake_adapter.place_market_order.await_count == 1

    # 4. Conflicting payload on same key
    with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
        await CentralExecutionRouter.route_place_market_order(conn2, "u-b", "EURUSD", "SELL", 0.02, idempotency_key="k-1", dry_run=True)

    # 5. Concurrent IN_FLIGHT duplicate blocked
    conn2.execute(
        "INSERT INTO router_idempotency_keys VALUES ('u-b', '17000694512', 'k-inflight', ?, 'IN_FLIGHT', NULL, 'now', 'now')",
        (r1.get("_hash") or __import__("hashlib").sha256(__import__("json").dumps({"symbol": "EURUSD", "side": "BUY", "volume": 0.01, "sl": None, "tp": None, "comment": "BITDEX-SCALP", "dry_run": True}, sort_keys=True).encode()).hexdigest(),),
    )
    conn2.commit()
    with pytest.raises(RuntimeError, match="IDEMPOTENCY_KEY_IN_FLIGHT"):
        await CentralExecutionRouter.route_place_market_order(conn2, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-inflight", dry_run=True)

    # 6. Failed request blocks blind retry
    fake_adapter.place_market_order = AsyncMock(side_effect=RuntimeError("broker error"))
    with pytest.raises(RuntimeError, match="broker error"):
        await CentralExecutionRouter.route_place_market_order(conn2, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-fail", dry_run=True)
    with pytest.raises(RuntimeError, match="IDEMPOTENCY_KEY_FAILED"):
        await CentralExecutionRouter.route_place_market_order(conn2, "u-b", "EURUSD", "BUY", 0.01, idempotency_key="k-fail", dry_run=True)
    conn2.close()


# ─── WORKSTREAM C: Strategy Centre API & Frontend Route ───

def test_ws_c_strategy_centre_route_and_non_executable():
    # 1. Frontend file uses /api/v1/saas/customer/strategies
    sc_path = os.path.abspath(os.path.join(BACKEND_ROOT, "..", "dashboard", "src", "components", "StrategyCentre.tsx"))
    src = open(sc_path, "r", encoding="utf-8").read()
    assert "/api/v1/saas/customer/strategies" in src
    assert '"/api/v1/customer/strategies"' not in src

    # 2. Backend route enforces 401 unauth and 200 auth with 4 non-executable strategies
    client = TestClient(app)
    assert client.get("/api/v1/saas/customer/strategies").status_code == 401

    orig = AuthManager.get_user_from_token
    AuthManager.get_user_from_token = staticmethod(lambda tok: {"user_id": "cmd62-test", "email": "cmd62@test.local", "role": "CUSTOMER", "status": "ACTIVE"})
    try:
        r = client.get("/api/v1/saas/customer/strategies", headers={"Authorization": "Bearer ephemeral-cmd62"})
        assert r.status_code == 200
        d = r.json()
        assert d["real_trading_permanently_locked"] is True
        assert len(d["strategies"]) == 4
        assert all(s["execution_eligible"] is False for s in d["strategies"])
    finally:
        AuthManager.get_user_from_token = orig


# ─── WORKSTREAM D: Historical Regression Evidence ───

def test_ws_d_micro_scalping_rule3_precedence_documented():
    eng = MicroScalpingEngine()
    candles_m1_no_open = [{"close": 2000.0 + i, "high": 2005.0 + i, "low": 1995.0 + i} for i in range(30)]
    candles_m5 = [{"close": 2000.0 + i * 2, "high": 2010.0 + i * 2, "low": 1990.0 + i * 2} for i in range(30)]
    spec = {"digits": 2, "tick_size": 0.01, "tick_value": 1.0, "contract_size": 100.0, "min_lot": 0.05, "lot_step": 0.01}
    res = eng.evaluate_setup("XAUUSD", candles_m1_no_open, candles_m5, 2030.0, 2030.5, spec, 5000.0)
    assert res["decision"] == "NO_TRADE"
    assert "WEAK_TRIGGER_BODY" in res["reason"]


# ─── WORKSTREAM E: Real Persistence & Account Freeze Recovery ───

@pytest.mark.asyncio
async def test_ws_e_real_account_freeze_persistence_and_restart(tmp_path, monkeypatch):
    db_path = tmp_path / "freeze_state.db"
    conn1 = sqlite3.connect(db_path)
    conn1.row_factory = sqlite3.Row
    TradingStateManager.ensure_schema(conn1)
    TradingStateManager.get_or_init_account_state(conn1, "17000694512", 1000.0)

    adapter = MagicMock()
    adapter.account_id = "17000694512"
    adapter.environment = "DEMO"
    adapter.event_manager = None
    adapter.place_market_order = AsyncMock(return_value={"status": "FILLED", "operation_id": "OP-FRZ"})
    adapter.attach_sl_tp = AsyncMock(return_value={"status": "REJECTED"})
    adapter.get_open_positions = AsyncMock(return_value=[{"position_id": "POS-FRZ", "symbol": "EURUSD", "sl": None}])
    adapter.close_position = AsyncMock(side_effect=RuntimeError("close failed"))

    gate_ok = {
        "status": "APPROVED", "passed": True,
        "order_parameters": {"direction": "BUY", "volume": 0.01, "entry_price": 1.0700, "sl_price": 1.0650, "tp_price": 1.0800, "sl_distance_pts": 0.005, "tp_distance_pts": 0.010, "value_per_unit_usd": 100000.0},
        "risk_check": {"passed": True}, "checks": [],
    }
    monkeypatch.setattr(CentralRiskGate, "evaluate_full_gate", classmethod(lambda *a, **kw: AsyncMock(return_value=gate_ok)()))

    # Do NOT mock TradingStateManager.freeze_account — exercise real persistence!
    res = await CentralRiskGate.execute_order_with_fail_safe_protection(
        conn=conn1, adapter=adapter, authenticated_user_id="u-frz", account_id="17000694512",
        symbol="EURUSD", h1_candles=[], m15_candles=[], m5_candles=[],
        quote={"bid": 1.07, "ask": 1.0701}, spec={"contract_size": 100000.0, "digits": 5},
        dry_run=False, sl_verify_poll_sec=0.001,
    )
    conn1.close()
    assert res["passed"] is False and res["error_code"] == "ERR_EMERGENCY_CLOSE_FAILED"

    # Simulated restart: new connection verifies freeze persisted
    conn2 = sqlite3.connect(db_path)
    conn2.row_factory = sqlite3.Row
    in_cd, until, _ = TradingStateManager.check_cooldown(conn2, "17000694512")
    conn2.close()
    assert in_cd is True and until is not None
