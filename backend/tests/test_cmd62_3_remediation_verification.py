"""
Command 62.3 Critical Audit Finding Remediation Tests.
Covers:
- Workstream A: Position reconciliation (numeric 0/1 direction, invalid/zero/negative/non-numeric volume,
  missing symbol/direction, duplicate IDs, missing IDs, mismatches, and valid match).
- Workstream B: Durable idempotency concurrency across separate DB connections, independent execution
  contexts, conflict rejection, DB failure fail-closed, replay, and crash-after-broker-accept recovery.
- Workstream C: Isolated fixture diagnosis for test_micro_sub_dollar_rejection (missing "open" key).
"""

import asyncio
import json
import sqlite3
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.brokers.execution_router import CentralExecutionRouter, _TENANT_CONTEXTS
from app.services.brokers.micro_scalping_engine import MicroScalpingEngine
from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter


def _make_adapter(monkeypatch, positions):
    adapter = ExnessTraderAPIAdapter(
        api_key="exnsk-test",
        api_secret="test-secret",
        account_id="17000694512",
    )
    monkeypatch.setattr(adapter, "get_trade_history", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        adapter,
        "get_trading_snapshot",
        AsyncMock(return_value={"positions": positions, "orders": []}),
    )
    return adapter


# ---------------------------------------------------------------------------
# WORKSTREAM A — Position Reconciliation Corrections
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ws_a_numeric_buy_0_and_sell_1(monkeypatch):
    # Numeric 0 (BUY) and 1 (SELL) must NOT be treated as falsy/missing
    adapter = _make_adapter(
        monkeypatch,
        [
            {"position_id": "P_BUY0", "symbol": "EURUSD", "type": 0, "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_SELL1", "symbol": "GBPUSD", "direction": 1, "volume": 0.02, "entry_price": 1.25000},
        ],
    )
    res = await adapter.reconcile_account(
        local_positions=[
            {"position_id": "P_BUY0", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_SELL1", "symbol": "GBPUSD", "side": "SELL", "volume": 0.02, "entry_price": 1.25000},
        ]
    )
    assert res["discrepancies"] == 0, res["discrepancy_details"]

    # Numeric 0 vs local SELL must flag DIRECTION_MISMATCH
    res_mismatch = await adapter.reconcile_account(
        local_positions=[
            {"position_id": "P_BUY0", "symbol": "EURUSD", "direction": "SELL", "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_SELL1", "symbol": "GBPUSD", "side": "BUY", "volume": 0.02, "entry_price": 1.25000},
        ]
    )
    assert res_mismatch["discrepancies"] == 2
    assert all(d["type"] == "DIRECTION_MISMATCH" for d in res_mismatch["discrepancy_details"])


@pytest.mark.asyncio
async def test_ws_a_string_buy_sell_and_valid_match(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "side": "BUY", "volume": 0.05, "entry_price": 1.08123}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.05, "entry_price": 1.08123}]
    )
    assert res["discrepancies"] == 0
    assert res["discrepancy_details"] == []


@pytest.mark.asyncio
async def test_ws_a_missing_direction_and_missing_symbol(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [
            {"position_id": "P_NO_DIR", "symbol": "EURUSD", "volume": 0.01, "entry_price": 1.07},
            {"position_id": "P_NO_SYM", "direction": "BUY", "volume": 0.01, "entry_price": 1.07},
        ],
    )
    res = await adapter.reconcile_account(
        local_positions=[
            {"position_id": "P_NO_DIR", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07},
            {"position_id": "P_NO_SYM", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07},
        ]
    )
    types = {d["type"] for d in res["discrepancy_details"]}
    assert "MISSING_OR_INVALID_DIRECTION" in types
    assert "MISSING_SYMBOL" in types
    assert res["discrepancies"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_vol", [None, 0, 0.0, -0.01, "abc", True, float("nan")])
async def test_ws_a_invalid_zero_negative_non_numeric_volume(monkeypatch, bad_vol):
    # Even if BOTH sides have the same invalid volume, it must NOT be treated as a valid match
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": bad_vol, "entry_price": 1.07}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": bad_vol, "entry_price": 1.07}]
    )
    assert res["discrepancies"] >= 2
    types = {d["type"] for d in res["discrepancy_details"]}
    assert "INVALID_BROKER_VOLUME" in types
    assert "INVALID_LOCAL_VOLUME" in types


@pytest.mark.asyncio
async def test_ws_a_duplicate_ids_broker_and_local_and_missing_ids(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.02, "entry_price": 1.07000},
            {"symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
        ],
    )
    res = await adapter.reconcile_account(
        local_positions=[
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
            {"symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
        ]
    )
    types = [d["type"] for d in res["discrepancy_details"]]
    assert "DUPLICATE_BROKER_POSITION_ID" in types
    assert "DUPLICATE_LOCAL_POSITION_ID" in types
    assert "INVALID_BROKER_POSITION" in types
    assert "INVALID_LOCAL_POSITION" in types
    assert res["discrepancies"] == 4


@pytest.mark.asyncio
async def test_ws_a_mismatches_volume_price_side_symbol(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "GBPUSD", "direction": 1, "volume": 0.05, "entry_price": 1.25500}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": 0, "volume": 0.01, "entry_price": 1.07000}]
    )
    types = {d["type"] for d in res["discrepancy_details"]}
    assert types == {"VOLUME_MISMATCH", "SYMBOL_MISMATCH", "DIRECTION_MISMATCH", "ENTRY_PRICE_MISMATCH"}
    assert res["discrepancies"] == 4


# ---------------------------------------------------------------------------
# WORKSTREAM B — Durable Idempotency Concurrency & Crash Window
# ---------------------------------------------------------------------------


def _setup_router_mock(monkeypatch, fake_adapter, conn_id_factory=None):
    _TENANT_CONTEXTS.clear()
    call_idx = {"n": 0}

    def _resolve(conn, user_id, requested_account_id=None):
        call_idx["n"] += 1
        cid = conn_id_factory(call_idx["n"]) if conn_id_factory else "conn-fixed"
        ctx = CentralExecutionRouter._get_or_create_context(
            str(user_id), cid, "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter"
        )
        return fake_adapter, ctx, {"account_id": "17000694512"}

    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", staticmethod(_resolve))


@pytest.mark.asyncio
async def test_ws_b_concurrent_two_db_connections_same_key(tmp_path, monkeypatch):
    db_path = tmp_path / "two_conns.db"
    conn1 = sqlite3.connect(db_path)
    conn2 = sqlite3.connect(db_path)

    async def slow_order(**kwargs):
        await asyncio.sleep(0.05)
        return {"status": "SUBMITTED", "order_id": "ORD-CONC-1", "client_request_id": kwargs.get("idempotency_key")}

    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(side_effect=slow_order)
    _setup_router_mock(monkeypatch, fake_adapter)

    try:
        r1, r2 = await asyncio.gather(
            CentralExecutionRouter.route_place_market_order(
                conn1, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-2conn-1", dry_run=True
            ),
            CentralExecutionRouter.route_place_market_order(
                conn2, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-2conn-1", dry_run=True
            ),
            return_exceptions=True,
        )
        assert fake_adapter.place_market_order.await_count == 1
        assert isinstance(r1, dict) and r1["order_id"] == "ORD-CONC-1"
        assert isinstance(r2, dict) and r2["order_id"] == "ORD-CONC-1" and r2.get("idempotent_replay") is True
    finally:
        conn1.close()
        conn2.close()


@pytest.mark.asyncio
async def test_ws_b_concurrent_two_independent_contexts_same_key(tmp_path, monkeypatch):
    db_path = tmp_path / "two_ctx.db"
    conn1 = sqlite3.connect(db_path)
    conn2 = sqlite3.connect(db_path)

    async def slow_order(**kwargs):
        await asyncio.sleep(0.05)
        return {"status": "SUBMITTED", "order_id": "ORD-2CTX-1"}

    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(side_effect=slow_order)
    # Different connection_id per resolve -> two independent execution_lock instances
    _setup_router_mock(monkeypatch, fake_adapter, conn_id_factory=lambda n: f"conn-indep-{n}")

    try:
        r1, r2 = await asyncio.gather(
            CentralExecutionRouter.route_place_market_order(
                conn1, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-2ctx-1", dry_run=True
            ),
            CentralExecutionRouter.route_place_market_order(
                conn2, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-2ctx-1", dry_run=True
            ),
            return_exceptions=True,
        )
        # First acquires IN_FLIGHT in SQLite; second with independent lock hits IN_FLIGHT and fails closed
        assert fake_adapter.place_market_order.await_count == 1
        assert isinstance(r1, dict) and r1["order_id"] == "ORD-2CTX-1"
        assert isinstance(r2, RuntimeError) and "IDEMPOTENCY_KEY_IN_FLIGHT" in str(r2)
    finally:
        conn1.close()
        conn2.close()


@pytest.mark.asyncio
async def test_ws_b_conflict_db_failure_and_replay(tmp_path, monkeypatch):
    db_path = tmp_path / "states.db"
    conn = sqlite3.connect(db_path)
    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(return_value={"status": "SUBMITTED", "order_id": "ORD-1"})
    _setup_router_mock(monkeypatch, fake_adapter)

    try:
        first = await CentralExecutionRouter.route_place_market_order(
            conn, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-k1", dry_run=True
        )
        assert first["order_id"] == "ORD-1"

        # Replay completed
        replay = await CentralExecutionRouter.route_place_market_order(
            conn, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-k1", dry_run=True
        )
        assert replay.get("idempotent_replay") is True
        assert fake_adapter.place_market_order.await_count == 1

        # Different payload rejected
        with pytest.raises(ValueError, match="IDEMPOTENCY_KEY_CONFLICT"):
            await CentralExecutionRouter.route_place_market_order(
                conn, "u1", "EURUSD", "BUY", 0.02, idempotency_key="idem-k1", dry_run=True
            )
        assert fake_adapter.place_market_order.await_count == 1

        # Closed DB fails closed before broker submission
        conn.close()
        with pytest.raises(sqlite3.ProgrammingError):
            await CentralExecutionRouter.route_place_market_order(
                conn, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-closed", dry_run=True
            )
        assert fake_adapter.place_market_order.await_count == 1
    finally:
        try:
            conn.close()
        except Exception:
            pass


@pytest.mark.asyncio
async def test_ws_b_crash_after_broker_accept_before_completed_persist(tmp_path, monkeypatch):
    """
    Critical crash scenario:
    1. Broker accepts order.
    2. Process crashes before local COMPLETED persistence (simulated by closing DB inside broker response).
    3. Process restarts (new DB connection, cleared _TENANT_CONTEXTS).
    4. Existing IN_FLIGHT record is detected; no blind second broker submission occurs.
    """
    db_path = tmp_path / "crash_window.db"
    conn1 = sqlite3.connect(db_path)

    async def broker_accept_then_crash(**kwargs):
        # Broker accepted order, then local DB connection dies before COMPLETED update
        conn1.close()
        return {"status": "SUBMITTED", "order_id": "ORD-BROKER-ACCEPTED", "client_request_id": kwargs.get("idempotency_key")}

    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(side_effect=broker_accept_then_crash)
    _setup_router_mock(monkeypatch, fake_adapter)

    with pytest.raises(sqlite3.ProgrammingError):
        await CentralExecutionRouter.route_place_market_order(
            conn1, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-crash-win", dry_run=True
        )
    assert fake_adapter.place_market_order.await_count == 1

    # Simulated process restart: fresh DB connection & empty context registry
    _TENANT_CONTEXTS.clear()
    conn2 = sqlite3.connect(db_path)
    try:
        row = conn2.execute(
            "SELECT status FROM router_idempotency_keys WHERE idempotency_key = ?", ("idem-crash-win",)
        ).fetchone()
        assert row == ("IN_FLIGHT",)

        with pytest.raises(RuntimeError, match="IDEMPOTENCY_KEY_IN_FLIGHT"):
            await CentralExecutionRouter.route_place_market_order(
                conn2, "u1", "EURUSD", "BUY", 0.01, idempotency_key="idem-crash-win", dry_run=True
            )
        # Critical invariant: no blind second broker submission
        assert fake_adapter.place_market_order.await_count == 1
    finally:
        conn2.close()


# ---------------------------------------------------------------------------
# WORKSTREAM C — Isolated Diagnosis of test_micro_sub_dollar_rejection
# ---------------------------------------------------------------------------


def test_ws_c_micro_sub_dollar_rejection_fixture_diagnosis():
    engine = MicroScalpingEngine()
    contract_spec = {
        "digits": 2,
        "tick_size": 0.01,
        "tick_value": 1.0,
        "contract_size": 100.0,
        "min_lot": 0.05,
        "lot_step": 0.01,
    }
    candles_m5 = [{"close": 2000.0 + i * 2, "high": 2010.0 + i * 2, "low": 1990.0 + i * 2} for i in range(30)]

    # 1. Original incomplete fixture (no "open" key): Rule 3 rejects as WEAK_TRIGGER_BODY
    candles_m1_incomplete = [{"close": 2000.0 + i, "high": 2005.0 + i, "low": 1995.0 + i} for i in range(30)]
    res_incomplete = engine.evaluate_setup("XAUUSD", candles_m1_incomplete, candles_m5, 2030.0, 2030.5, contract_spec, 5000.0)
    assert res_incomplete["decision"] == "NO_TRADE"
    assert "WEAK_TRIGGER_BODY" in res_incomplete["reason"]

    # 2. Corrected isolated OHLC fixture (includes "open" so trigger body >= 0.4 * ATR):
    #    Passes Rule 3 and reaches SUB_DOLLAR_BUDGET_EXCEEDED as originally intended.
    candles_m1_complete = [
        {"open": 1995.0 + i, "close": 2000.0 + i, "high": 2005.0 + i, "low": 1995.0 + i}
        for i in range(29)
    ] + [{"open": 2028.0, "close": 2035.0, "high": 2036.0, "low": 2028.0}]
    res_complete = engine.evaluate_setup("XAUUSD", candles_m1_complete, candles_m5, 2035.0, 2035.02, contract_spec, 5000.0)
    assert res_complete["decision"] == "NO_TRADE"
    assert "SUB_DOLLAR_BUDGET_EXCEEDED" in res_complete["reason"]
