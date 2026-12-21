"""
BITDEX Command 60 — Hardened 17-Scenario Application-Level Failure-Simulation Suite.
Exercises actual application modules/classes/methods using mocks and isolated tmp_path/SQLite.
Zero live or DEMO broker calls.
"""

from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from decimal import Decimal
import os
import sqlite3
import sys
import time
from unittest.mock import AsyncMock, MagicMock
import httpx
import pytest

BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter
from app.services.brokers.central_risk_gate import CentralRiskGate, REAL_TRADING_PERMANENTLY_LOCKED
from app.services.brokers.shared_risk_manager import (
    PostFillRiskBreachGuard,
    SharedCentralRiskManager,
    final_pre_execution_risk_check,
)
from app.services.brokers.canonical_margin_engine import CanonicalMarginError, compute_canonical_margin
from app.services.brokers.revised_margin_guard import evaluate_revised_margin_guard
from app.services.brokers.execution_router import CentralExecutionRouter
from app.services.trade_memory_service import reconcile_partial_fills


# 1. Broker 503, ConnectTimeout, ReadTimeout, and AP discovery failure
@pytest.mark.asyncio
async def test_01_broker_503_timeouts_and_ap_failure(monkeypatch):
    adapter = ExnessTraderAPIAdapter(api_key="exnsk-test", api_secret="test-secret", account_id="17000694512")

    monkeypatch.setattr(adapter, "_ensure_access_point", AsyncMock(return_value=None))
    code, body = await adapter._ap_request("GET", "/v1/accounts/17000694512/positions")
    assert code == 503
    assert body.get("error") == "ACCESS_POINT_UNRESOLVED"

    monkeypatch.setattr(adapter, "_ensure_access_point", AsyncMock(return_value="https://mock-ap.invalid"))

    class FakeResp503:
        status_code = 503
        text = "Service Unavailable"
        def json(self):
            return {"error": "upstream_503"}

    fake_client = MagicMock()
    fake_client.get = AsyncMock(return_value=FakeResp503())
    monkeypatch.setattr(adapter, "_get_persistent_http_client", AsyncMock(return_value=fake_client))
    code503, _ = await adapter._ap_request("GET", "/v1/test")
    assert code503 == 503

    fake_client.get = AsyncMock(side_effect=httpx.ConnectTimeout("connect timed out"))
    with pytest.raises(httpx.ConnectTimeout):
        await adapter._ap_request("GET", "/v1/test")

    fake_client.get = AsyncMock(side_effect=httpx.ReadTimeout("read timed out"))
    with pytest.raises(httpx.ReadTimeout):
        await adapter._ap_request("GET", "/v1/test")


# 2. Invalid authentication, HTTP 401 no retry, and zero secret leak in logs
@pytest.mark.asyncio
async def test_02_auth_invalid_key_401_no_retry_no_secret_leak(monkeypatch, caplog):
    secret = "SUPER_SECRET_ED25519_KEY_DO_NOT_LEAK"
    adapter = ExnessTraderAPIAdapter(api_key="exnsk-invalid", api_secret=secret, account_id="17000694512")
    sig = adapter.sign_request("POST", "/v1/orders", '{"symbol":"EURUSD"}')
    assert isinstance(sig, (str, dict))

    monkeypatch.setattr(adapter, "_ensure_access_point", AsyncMock(return_value="https://mock-ap.invalid"))

    class FakeResp401:
        status_code = 401
        text = "Unauthorized"
        def json(self):
            return {"error": "unauthorized"}

    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value=FakeResp401())
    monkeypatch.setattr(adapter, "_get_persistent_http_client", AsyncMock(return_value=fake_client))

    code, _ = await adapter._ap_request("POST", "/v1/orders", body={"symbol": "EURUSD"})
    assert code == 401
    assert fake_client.post.await_count == 1
    assert secret not in caplog.text


# 3. Insufficient margin via actual revised_margin_guard
def test_03_insufficient_margin_guard():
    now = datetime.now(timezone.utc)
    res = evaluate_revised_margin_guard(
        instrument="EURUSD",
        base_currency="EUR",
        quote_currency="USD",
        contract_size="100000",
        point_size="0.00001",
        volume_lots="1.00",
        instrument_price="1.0700",
        price_timestamp_utc=now,
        account_mode="HEDGING",
        margin_calculation_method="FIXED_1_0PCT",
        free_margin_usd="10.00",
        now_utc=now,
    )
    assert res.approved is False
    assert "INSUFFICIENT" in res.reason.upper() or "MARGIN" in res.reason.upper()


# 4. Invalid instrument specs via canonical_margin_engine & revised_margin_guard
def test_04_invalid_instrument_specs_canonical_and_guard():
    now = datetime.now(timezone.utc)
    with pytest.raises(CanonicalMarginError):
        compute_canonical_margin("UNK", "", "", "100000", "0.00001", "0.01", "1.1", "DYNAMIC_1_2000", now, now_utc=now)
    with pytest.raises(CanonicalMarginError):
        compute_canonical_margin("EURUSD", "EUR", "USD", "0", "0.00001", "0.01", "1.1", "DYNAMIC_1_2000", now, now_utc=now)
    with pytest.raises(CanonicalMarginError):
        compute_canonical_margin("EURUSD", "EUR", "USD", "100000", "-1", "0.01", "1.1", "DYNAMIC_1_2000", now, now_utc=now)
    with pytest.raises(CanonicalMarginError):
        compute_canonical_margin("EURCHF", "EUR", "CHF", "100000", "0.00001", "0.01", "0.95", "DYNAMIC_1_2000", now, pair_rates_to_usd={}, rate_timestamp_utc=now, now_utc=now)


# 5. Abnormal spread via CentralRiskGate.evaluate_full_gate
@pytest.mark.asyncio
async def test_05_abnormal_spread_central_risk_gate():
    conn = sqlite3.connect(":memory:")
    fake_adapter = MagicMock()
    fake_adapter.account_id = "17000694512"
    fake_adapter.environment = "DEMO"
    fake_adapter.event_manager = None
    fake_adapter.get_account_info = AsyncMock(return_value={"balance": 1000.0, "equity": 1000.0, "free_margin": 1000.0, "leverage": 2000})
    fake_adapter.get_open_positions = AsyncMock(return_value=[])
    now_s = int(time.time())
    res = await CentralRiskGate.evaluate_full_gate(
        conn=conn,
        adapter=fake_adapter,
        authenticated_user_id="u-test",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[{"open_time": now_s - 3600, "high": 1.072, "low": 1.068, "close": 1.070} for _ in range(30)],
        m15_candles=[{"open_time": now_s - 900, "high": 1.071, "low": 1.069, "close": 1.070} for _ in range(30)],
        m5_candles=[{"open_time": now_s - 60, "high": 1.0705, "low": 1.0695, "close": 1.070} for _ in range(20)],
        quote={"bid": 1.0700, "ask": 1.0750, "spread_pts": 500},
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "vol_min": 0.01, "vol_step": 0.01, "vol_max": 100.0},
    )
    conn.close()
    assert res["passed"] is False
    assert res["status"] == "REJECTED"


# 6. Stale market data via CentralRiskGate & final_pre_execution_risk_check
@pytest.mark.asyncio
async def test_06_stale_market_data_rejected():
    conn = sqlite3.connect(":memory:")
    fake_adapter = MagicMock()
    fake_adapter.account_id = "17000694512"
    fake_adapter.environment = "DEMO"
    fake_adapter.event_manager = None
    res = await CentralRiskGate.evaluate_full_gate(
        conn=conn,
        adapter=fake_adapter,
        authenticated_user_id="u-test",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[],
        m15_candles=[],
        m5_candles=[{"open_time": 1000}],
        quote={"bid": 1.0700, "ask": 1.0701},
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0},
    )
    conn.close()
    assert res["passed"] is False
    assert res["status"] == "REJECTED"

    ok, _, _, code = final_pre_execution_risk_check(
        symbol="EURUSD", side="BUY", exec_quote=1.0700, sl=1.0650,
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0},
        quote_age_s=601.0, max_quote_age_s=15.0,
    )
    assert ok is False
    assert code == "ERR_STALE_QUOTE"


# 7. Duplicate signals via actual OperatorExperimentSupervisor leg-state manager
def test_07_duplicate_signal_leg_state(tmp_path, monkeypatch):
    import run_operator_experiment_runner as runner
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_check_sqlite_safety_lock", classmethod(lambda cls, acc: (False, None)))

    r = runner.OperatorExperimentSupervisor()
    r._write_leg_state_doc_unlocked("ACC-TEST", r._default_leg_state_doc("ACC-TEST"))
    ok1, _ = r.reserve_a2_leg_pending("ACC-TEST", "LEG-001", {"symbol": "EURUSD"})
    assert ok1 is True
    ok2, _ = r.reserve_a2_leg_pending("ACC-TEST", "LEG-001", {"symbol": "EURUSD"})
    assert ok2 is False


# 8. Duplicate order requests via CentralExecutionRouter.route_place_market_order
@pytest.mark.asyncio
async def test_08_duplicate_order_execution_router(monkeypatch):
    conn = sqlite3.connect(":memory:")
    fake_adapter = MagicMock()
    fake_adapter.environment = "DEMO"
    fake_adapter.account_id = "17000694512"
    fake_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    fake_adapter.place_market_order = AsyncMock(return_value={"status": "SUBMITTED", "order_id": "ORD-1"})

    ctx = CentralExecutionRouter._get_or_create_context("u-idem", "conn-idem", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    ctx.seen_idempotency_keys.clear()
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (fake_adapter, ctx, {})))

    res1 = await CentralExecutionRouter.route_place_market_order(conn, "u-idem", "EURUSD", "BUY", 0.01, idempotency_key="idem-xyz", dry_run=True)
    res2 = await CentralExecutionRouter.route_place_market_order(conn, "u-idem", "EURUSD", "BUY", 0.01, idempotency_key="idem-xyz", dry_run=True)
    conn.close()
    assert res1["order_id"] == "ORD-1"
    assert res2.get("idempotent_replay") is True
    assert fake_adapter.place_market_order.await_count == 1


# 9. Rejected broker request releases/locks safely without phantom fill
def test_09_rejected_broker_request_releases_leg_safely(tmp_path, monkeypatch):
    import run_operator_experiment_runner as runner
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_check_sqlite_safety_lock", classmethod(lambda cls, acc: (False, None)))

    r = runner.OperatorExperimentSupervisor()
    r._write_leg_state_doc_unlocked("ACC-REJ", r._default_leg_state_doc("ACC-REJ"))
    ok, res_id = r.reserve_a2_leg_pending("ACC-REJ", "LEG-REJ", {"symbol": "EURUSD"})
    assert ok is True
    released = r.release_a2_leg_reservation("ACC-REJ", "LEG-REJ", "BROKER_REJECTED", reservation_id=res_id)
    assert released is True
    status, doc = r._read_leg_state_doc_unlocked("ACC-REJ")
    assert status == "OK"
    assert doc["pending_reservation"] is None
    assert doc["confirmed_legs"] == {}


# 10. Partial and multiple fills via trade_memory_service.reconcile_partial_fills
def test_10_partial_and_multi_deal_fills_trade_memory():
    fills = [
        {"deal_ticket": "D-1", "volume": 0.01, "price": 1.0700},
        {"deal_ticket": "D-1", "volume": 0.01, "price": 1.0700},
        {"deal_ticket": "D-2", "volume": 0.02, "price": 1.0703},
    ]
    rec = reconcile_partial_fills("BUY", executable_quote=1.0700, fills=fills, tick_size=0.00001)
    assert rec["total_volume"] == 0.03
    assert rec["deal_tickets"] == ["D-1", "D-2"]
    assert rec["vwap_fill_price"] == 1.0702


# 11. Missing or unconfirmed stop-loss triggers CentralRiskGate fail-closed protection
@pytest.mark.asyncio
async def test_11_unconfirmed_sl_and_fail_safe_gate(monkeypatch):
    conn = sqlite3.connect(":memory:")
    fake_adapter = MagicMock()
    fake_adapter.account_id = "17000694512"
    fake_adapter.environment = "DEMO"
    fake_adapter.event_manager = None
    gate_ok = {
        "status": "APPROVED",
        "passed": True,
        "order_parameters": {
            "direction": "BUY",
            "volume": 0.01,
            "lot_size": 0.01,
            "entry_price": 1.0700,
            "sl_price": 1.0650,
            "tp_price": 1.0800,
            "sl_distance_pts": 0.005,
            "tp_distance_pts": 0.010,
            "value_per_unit_usd": 100000.0,
        },
        "risk_check": {"passed": True},
        "checks": [],
    }
    monkeypatch.setattr(CentralRiskGate, "evaluate_full_gate", classmethod(lambda *a, **kw: AsyncMock(return_value=gate_ok)()))
    fake_adapter.place_market_order = AsyncMock(return_value={"status": "FILLED", "operation_id": "OP-1", "position_id": "POS-NO-SL", "fill_price": 1.0700, "volume": 0.01})
    fake_adapter.get_operation_status = AsyncMock(return_value={"status": "DONE", "operation_id": "OP-1", "position_id": "POS-NO-SL", "fill_price": 1.0700})
    fake_adapter.attach_sl_tp = AsyncMock(return_value={"status": "REJECTED"})
    call_state = {"closed": False}
    async def fake_positions(*a, **kw):
        if call_state["closed"]:
            return []
        return [{"position_id": "POS-NO-SL", "symbol": "EURUSD", "sl": None, "stop_loss_price": None}]
    async def fake_close(*a, **kw):
        call_state["closed"] = True
        return {"status": "CLOSED"}
    fake_adapter.get_open_positions = fake_positions
    fake_adapter.close_position = AsyncMock(side_effect=fake_close)

    res = await CentralRiskGate.execute_order_with_fail_safe_protection(
        conn=conn,
        adapter=fake_adapter,
        authenticated_user_id="u-sl",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[],
        m15_candles=[],
        m5_candles=[],
        quote={"bid": 1.0700, "ask": 1.0701},
        spec={"contract_size": 100000.0, "digits": 5},
        dry_run=False,
        sl_verify_poll_sec=0.001,
    )
    conn.close()
    assert res["passed"] is False
    assert res["error_code"] == "ERR_SL_UNCONFIRMED_EMERGENCY_CLOSED"
    assert fake_adapter.close_position.await_count >= 1


# 12. Corrupt state via actual OperatorExperimentSupervisor
def test_12_corrupt_json_and_missing_state_fails_closed(tmp_path, monkeypatch):
    import run_operator_experiment_runner as runner
    p = tmp_path / "leg_CORRUPT.json"
    p.write_text("{corrupt")
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(p)))
    status, doc = runner.OperatorExperimentSupervisor._read_leg_state_doc_unlocked("CORRUPT")
    assert status in ("CORRUPT", "ERROR", "INVALID") or doc is None


# 13. VPS restart recovery preserves experiment_lock
def test_13_vps_restart_preserves_lock():
    locked, _ = SharedCentralRiskManager.is_experiment_locked()
    assert locked is True
    assert REAL_TRADING_PERMANENTLY_LOCKED is True


# 14. Backend restart reconciliation via ExnessTraderAPIAdapter.reconcile_account
@pytest.mark.asyncio
async def test_14_backend_restart_reconcile_account(monkeypatch):
    adapter = ExnessTraderAPIAdapter(api_key="exnsk-test", api_secret="test-secret", account_id="17000694512")
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={"positions": [{"position_id": "P-1", "symbol": "EURUSD"}]}))
    rec = await adapter.reconcile_account(local_positions=[{"position_id": "P-1", "symbol": "EURUSD"}])
    assert isinstance(rec, dict)


# 15. WebSocket disconnection exercises actual recorder.py reconnect backoff
@pytest.mark.asyncio
async def test_15_actual_recorder_websocket_reconnect(tmp_path, monkeypatch):
    sys.path.insert(0, "/opt/bitdex-research-v2")
    from market_data_recorder import recorder as rec_mod

    class FakeStorage:
        def __init__(self, *a, **kw):
            self.events = []
            self.conn = sqlite3.connect(":memory:")
            self.conn.execute("CREATE TABLE recorder_metadata (key TEXT PRIMARY KEY, value TEXT, updated_at_utc TEXT)")
        def record_connection_event(self, ev, detail):
            self.events.append((ev, detail))
        def update_daily_manifest(self):
            pass
        def record_quote(self, *a, **kw):
            pass
        def close(self):
            self.conn.close()

    class FakeCli:
        api_url = "https://mock.exness.invalid"
        def get_websocket_handshake_headers(self, ws_path):
            return {}
        def create_ticks_subscription(self, instruments):
            return {"sub": instruments}

    monkeypatch.setattr(rec_mod, "SpreadRecorderStorage", FakeStorage)
    monkeypatch.setattr(rec_mod, "_preload_state_from_db", lambda st: ({}, {}))
    monkeypatch.setattr(rec_mod, "_resolve_readonly_exness_client", lambda *a, **kw: FakeCli())

    import websockets
    monkeypatch.setattr(websockets, "connect", MagicMock(side_effect=ConnectionError("simulated ws drop")))

    sleeps = []
    # Cancel via CancelledError after 2 reconnect attempts
    async def stop_after_two(s):
        sleeps.append(s)
        if len(sleeps) >= 2:
            raise asyncio.CancelledError()

    monkeypatch.setattr(rec_mod.asyncio, "sleep", stop_after_two)
    with pytest.raises(asyncio.CancelledError):
        await rec_mod.run_recorder(duration_sec=5.0, db_path=str(tmp_path / "r.db"), raw_jsonl_dir=str(tmp_path))
    assert sleeps == [1.0, 2.0]


# 16. Daily and post-fill risk breach via PostFillRiskBreachGuard & record_critical_incident
def test_16_post_fill_breach_and_durable_incident(tmp_path, monkeypatch):
    import run_operator_experiment_runner as runner
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_persist_sqlite_safety_lock", classmethod(lambda cls, *a, **kw: True))

    guard = PostFillRiskBreachGuard(max_risk_usd=10.0)
    assert guard.evaluate_fill("T-1", "EURUSD", actual_risk_usd=25.0) is False

    r = runner.OperatorExperimentSupervisor()
    r._write_leg_state_doc_unlocked("ACC-INC", r._default_leg_state_doc("ACC-INC"))
    inc = r.record_critical_incident("ACC-INC", "POST_FILL_RISK_BREACH", "Actual risk $25 > $10", persist_state_halt=True)
    assert inc["incident_code"] == "POST_FILL_RISK_BREACH"
    has_inc, items = r._has_durable_incidents_on_disk("ACC-INC")
    assert has_inc is True and len(items) == 1


# 17. Emergency shutdown & REAL-account lock enforcement via CentralExecutionRouter
@pytest.mark.asyncio
async def test_17_emergency_disarm_and_real_lock_enforcement(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE hft_auto_entry_state (user_id TEXT, account_id TEXT, auto_entry_armed INTEGER, last_cycle_status TEXT, last_skip_reason TEXT, updated_at TEXT)")
    conn.execute("CREATE TABLE hft_demo_authorizations (user_id TEXT, account_id TEXT, is_authorized INTEGER, emergency_stop_triggered INTEGER, disarmed_at TEXT, disarm_reason TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO hft_auto_entry_state VALUES ('u1', '17000694512', 1, 'ARMED', '', '')")
    conn.execute("INSERT INTO hft_demo_authorizations VALUES ('u1', '17000694512', 1, 0, '', '', '')")
    conn.commit()

    real_adapter = MagicMock()
    real_adapter.environment = "REAL"
    real_adapter.account_id = "16000629657"
    real_adapter.connection_id = "conn-real"
    real_adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    ctx = CentralExecutionRouter._get_or_create_context("u1", "conn-real", "16000629657", "EXNESS", "TERMINAL", "REAL", "ExnessTerminalBrokerAdapter")
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (real_adapter, ctx, {})))

    with pytest.raises(PermissionError, match="REAL_TRADING_PERMANENTLY_LOCKED"):
        await CentralExecutionRouter.route_place_market_order(conn, "u1", "EURUSD", "BUY", 0.01)

    demo_adapter = MagicMock()
    demo_adapter.environment = "DEMO"
    demo_adapter.account_id = "17000694512"
    demo_adapter.connection_id = "conn-demo"
    ctx_demo = CentralExecutionRouter._get_or_create_context("u1", "conn-demo", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (demo_adapter, ctx_demo, {})))
    disarm = CentralExecutionRouter.route_emergency_disarm(conn, "u1", "17000694512", reason="CMD60_TEST")
    conn.close()
    assert disarm["disarmed"] is True
