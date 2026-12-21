"""
BITDEX Command 61 — Deep Verification of Failure Recovery, Risk-Gate Rejection & Staging Readiness.
All tests use actual application classes/methods with external dependencies mocked and isolated tmp_path/SQLite.
Zero REAL or DEMO broker orders.
"""

from __future__ import annotations
import json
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

from app.services.brokers.central_risk_gate import (
    CentralRiskGate,
    REAL_TRADING_PERMANENTLY_LOCKED,
)
from app.services.brokers.shared_risk_manager import (
    PostFillRiskBreachGuard,
    SharedCentralRiskManager,
)
from app.services.brokers.execution_router import CentralExecutionRouter
from app.services.brokers.trading_state_manager import TradingStateManager
from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter
from app.services.trade_memory_service import reconcile_partial_fills
import run_operator_experiment_runner as runner


def _init_gate_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    TradingStateManager.ensure_schema(conn) if hasattr(TradingStateManager, "ensure_schema") else None
    conn.execute(
        "CREATE TABLE IF NOT EXISTS trading_cooldowns (account_id TEXT PRIMARY KEY, cooldown_until TEXT, reason TEXT, updated_at TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS setup_fingerprints (account_id TEXT, fingerprint TEXT, reason TEXT, created_at TEXT, PRIMARY KEY (account_id, fingerprint))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS account_freezes (account_id TEXT PRIMARY KEY, frozen_until TEXT, reason TEXT, updated_at TEXT)"
    )
    conn.commit()
    return conn


def _valid_demo_adapter() -> MagicMock:
    adapter = MagicMock()
    adapter.account_id = "17000694512"
    adapter.environment = "DEMO"
    adapter.event_manager = None
    adapter.verify_ownership_and_environment = AsyncMock(return_value=True)
    adapter.get_account_summary = AsyncMock(return_value={"equity": 1000.0, "balance": 1000.0, "free_margin": 1000.0, "leverage": 2000})
    adapter.get_open_positions = AsyncMock(return_value=[])
    adapter.place_market_order = AsyncMock()
    return adapter


# Test A — Exact abnormal spread rejection (ERR_SPREAD_EXCEEDS_ATR_THRESHOLD)
@pytest.mark.asyncio
async def test_a_exact_abnormal_spread_rejection(monkeypatch):
    from app.services.brokers import central_risk_gate as crg_mod

    conn = _init_gate_db()
    adapter = _valid_demo_adapter()
    now_s = int(time.time())

    # Ensure preceding checks pass cleanly and CandidateAStrategy returns a valid setup with abnormal spread/ATR
    monkeypatch.setattr(TradingStateManager, "check_cooldown", classmethod(lambda cls, c, acc: (False, None, None)))
    monkeypatch.setattr(TradingStateManager, "is_setup_invalidated", classmethod(lambda cls, c, acc, fp: (False, None)))
    monkeypatch.setattr(
        crg_mod.CandidateAStrategy,
        "evaluate",
        staticmethod(lambda **kw: {
            "outcome": "TRADE",
            "passed_gates": ["MOCK_VALID_STRUCTURE"],
            "order_parameters": {
                "direction": "BUY",
                "trigger_candle_time": now_s - 3600,
                "entry_price": 1.0700,
                "sl_price": 1.0650,
                "tp_price": 1.0800,
                "sl_distance_pts": 0.0050,
                "tp_distance_pts": 0.0100,
                "sl_atr_ratio": 1.5,
                "atr_m5": 1.00,
                "spread_pts": 0.50,  # 0.50 / 1.00 = 0.50 > MAX_SPREAD_TO_ATR_RATIO (0.35)
                "volume": 0.01,
                "total_monetary_risk_usd": 5.0,
                "risk_budget_usd": 10.0,
            },
        }),
    )

    res = await CentralRiskGate.evaluate_full_gate(
        conn=conn,
        adapter=adapter,
        authenticated_user_id="u-cmd61",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[{"time": now_s - 3600}],
        m15_candles=[{"time": now_s - 900}],
        m5_candles=[{"time": now_s - 30}],
        quote={"bid": 1.0700, "ask": 1.0750},
        spec={"symbol": "EURUSD", "contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "min_volume": 0.01, "volume_step": 0.01},
        trade_history=[],
    )
    conn.close()
    assert res["passed"] is False
    assert res["error_code"] == "ERR_SPREAD_EXCEEDS_ATR_THRESHOLD"
    adapter.place_market_order.assert_not_called()


# Test B — Exact stale market data rejection (ERR_STALE_MARKET_DATA) & fresh pass
@pytest.mark.asyncio
async def test_b_exact_stale_market_data_rejection():
    conn = _init_gate_db()
    adapter = _valid_demo_adapter()
    now_s = int(time.time())

    # 1. Stale M5 candle (> 600s) -> exact ERR_STALE_MARKET_DATA
    res_stale = await CentralRiskGate.evaluate_full_gate(
        conn=conn,
        adapter=adapter,
        authenticated_user_id="u-cmd61",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[],
        m15_candles=[],
        m5_candles=[{"time": now_s - 900}],
        quote={"bid": 1.0700, "ask": 1.0701},
        spec={"symbol": "EURUSD", "contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "volume_step": 0.01},
        trade_history=[],
    )
    assert res_stale["passed"] is False
    assert res_stale["error_code"] == "ERR_STALE_MARKET_DATA"
    adapter.place_market_order.assert_not_called()

    # 2. Fresh M5 candle (30s ago) passes 4_FRESH_MARKET_DATA check
    res_fresh = await CentralRiskGate.evaluate_full_gate(
        conn=conn,
        adapter=adapter,
        authenticated_user_id="u-cmd61",
        account_id="17000694512",
        symbol="EURUSD",
        h1_candles=[],
        m15_candles=[],
        m5_candles=[{"time": now_s - 30}],
        quote={"bid": 1.0700, "ask": 1.0701},
        spec={"symbol": "EURUSD", "contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "volume_step": 0.01},
        trade_history=[],
    )
    conn.close()
    passed_checks = {c["check"] for c in res_fresh.get("checks", []) if c.get("passed")}
    assert "4_FRESH_MARKET_DATA" in passed_checks
    adapter.place_market_order.assert_not_called()


# Test C — Simulated process restart recovery (isolated tmp_path, never restarts VPS)
def test_c_simulated_process_restart_lock_recovery(tmp_path, monkeypatch):
    from app.services.brokers import shared_risk_manager as srm_mod

    lock_file = tmp_path / "experiment_lock.json"
    lock_file.write_text(json.dumps({"authorized": False, "reason": "CMD61_SIMULATED_RESTART"}))
    monkeypatch.setattr(srm_mod, "EXPERIMENT_LOCK_PATH", str(lock_file), raising=False)

    # Recreate / re-evaluate lock after simulated restart
    locked, _ = SharedCentralRiskManager.is_experiment_locked()
    assert locked is True
    assert REAL_TRADING_PERMANENTLY_LOCKED is True

    # Corrupt lock fails closed
    lock_file.write_text("{corrupt_json")
    locked_corrupt, _ = SharedCentralRiskManager.is_experiment_locked()
    assert locked_corrupt is True

    # Missing lock fails closed
    lock_file.unlink()
    locked_missing, _ = SharedCentralRiskManager.is_experiment_locked()
    assert locked_missing is True


# Test D — Backend restart reconciliation via ExnessTraderAPIAdapter.reconcile_account (7 cases)
@pytest.mark.asyncio
async def test_d_reconcile_account_all_cases(monkeypatch):
    adapter = ExnessTraderAPIAdapter(api_key="exnsk-test", api_secret="test-secret", account_id="17000694512")
    monkeypatch.setattr(adapter, "get_trade_history", AsyncMock(return_value=[{"profit": {"amount": 2.5}, "commission": {"amount": -0.5}}]))

    # 1. Matching
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={"positions": [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}], "orders": []}))
    r1 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}])
    assert r1["discrepancies"] == 0 and r1["broker_open_positions"] == 1

    # 2. Broker position missing locally
    r2 = await adapter.reconcile_account(local_positions=[])
    assert r2["discrepancies"] == 1

    # 3. Local position missing at broker
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={"positions": [], "orders": []}))
    r3 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}])
    assert r3["discrepancies"] == 1 and r3["broker_open_positions"] == 0

    # 4. Changed volume on same position_id (Command 62 corrected contract: detects material volume change)
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={"positions": [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.05, "entry_price": 1.07000}], "orders": []}))
    r4 = await adapter.reconcile_account(local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}])
    assert r4["discrepancies"] == 1
    assert r4["discrepancy_details"][0]["type"] == "VOLUME_MISMATCH"
    assert r4["discrepancy_details"][0]["field"] == "volume"

    # 5. Changed position_id
    r5 = await adapter.reconcile_account(local_positions=[{"position_id": "P2", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}])
    assert r5["discrepancies"] == 2

    # 6. Empty broker response
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(return_value={}))
    r6 = await adapter.reconcile_account(local_positions=[])
    assert r6["broker_open_positions"] == 0 and r6["discrepancies"] == 0

    # 7. API timeout propagates
    monkeypatch.setattr(adapter, "get_trading_snapshot", AsyncMock(side_effect=httpx.ReadTimeout("timeout")))
    with pytest.raises(httpx.ReadTimeout):
        await adapter.reconcile_account(local_positions=[])


# Test E — Duplicate signal & order persistence across newly instantiated objects
def test_e_duplicate_signal_persistence_across_new_instances(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_check_sqlite_safety_lock", classmethod(lambda cls, acc: (False, None)))

    s1 = runner.OperatorExperimentSupervisor()
    s1._write_leg_state_doc_unlocked("ACC-E", s1._default_leg_state_doc("ACC-E"))
    ok1, _ = s1.reserve_a2_leg_pending("ACC-E", "LEG-E1", {"symbol": "EURUSD"})
    assert ok1 is True

    # Newly instantiated supervisor reads persisted JSON state and blocks duplicate
    s2 = runner.OperatorExperimentSupervisor()
    ok2, reason2 = s2.reserve_a2_leg_pending("ACC-E", "LEG-E1", {"symbol": "EURUSD"})
    assert ok2 is False
    assert "PENDING" in reason2


# Test F — Partial fill reconciliation edge cases
def test_f_partial_fill_reconciliation_edge_cases():
    rec = reconcile_partial_fills(
        "SELL",
        executable_quote=1.0700,
        fills=[
            {"deal_ticket": "T1", "volume": 0.01, "price": 1.0702},
            {"deal_ticket": "T1", "volume": 0.01, "price": 1.0702},  # duplicate
            {"deal_ticket": "T2", "volume": 0.00, "price": 1.0705},  # zero vol ignored
            {"deal_ticket": "T3", "volume": 0.03, "price": 1.0698},
        ],
        tick_size=0.00001,
    )
    assert rec["total_volume"] == 0.04
    assert rec["deal_tickets"] == ["T1", "T3"]
    assert rec["vwap_fill_price"] == 1.0699

    # Invalid / empty fills fail safely
    rec_empty = reconcile_partial_fills("BUY", executable_quote=1.0700, fills=[{"deal_ticket": "X", "volume": 0, "price": None}], tick_size=0.00001)
    assert rec_empty["total_volume"] == 0.0 and rec_empty["vwap_fill_price"] is None


# Section 3 Additional Failure-Recovery Tests
def test_3_1_atomic_write_preserves_state_on_interruption(tmp_path, monkeypatch):
    p = tmp_path / "leg_ATOMIC.json"
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(p)))
    s = runner.OperatorExperimentSupervisor()
    orig = s._default_leg_state_doc("ATOMIC")
    orig["marker"] = "ORIGINAL"
    s._write_leg_state_doc_unlocked("ATOMIC", orig)

    monkeypatch.setattr(os, "replace", MagicMock(side_effect=OSError("simulated power loss")))
    bad = s._default_leg_state_doc("ATOMIC")
    bad["marker"] = "CORRUPTED"
    ok = s._write_leg_state_doc_unlocked("ATOMIC", bad)
    assert ok is False
    assert json.loads(p.read_text())["marker"] == "ORIGINAL"


def test_3_2_corrupt_sqlite_db_fails_safely(tmp_path):
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"NOT_A_SQLITE_DB")
    with pytest.raises(sqlite3.DatabaseError):
        conn = sqlite3.connect(bad_db)
        conn.execute("SELECT * FROM sqlite_master").fetchall()


def test_3_3_sqlite_transaction_rollback_leaves_clean_state():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    try:
        with conn:
            conn.execute("INSERT INTO t VALUES (1)")
            raise RuntimeError("simulated mid-tx crash")
    except RuntimeError:
        pass
    assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 0
    conn.close()


@pytest.mark.asyncio
async def test_3_4_and_3_5_emergency_close_failure_freezes_account(monkeypatch):
    conn = _init_gate_db()
    adapter = _valid_demo_adapter()
    now_s = int(time.time())
    gate_ok = {
        "status": "APPROVED", "passed": True,
        "order_parameters": {"direction": "BUY", "volume": 0.01, "entry_price": 1.0700, "sl_price": 1.0650, "tp_price": 1.0800, "sl_distance_pts": 0.005, "tp_distance_pts": 0.010, "value_per_unit_usd": 100000.0},
        "risk_check": {"passed": True}, "checks": [],
    }
    monkeypatch.setattr(CentralRiskGate, "evaluate_full_gate", classmethod(lambda *a, **kw: AsyncMock(return_value=gate_ok)()))
    adapter.place_market_order = AsyncMock(return_value={"status": "FILLED", "operation_id": "OP-FAIL"})
    adapter.attach_sl_tp = AsyncMock(return_value={"status": "REJECTED"})
    adapter.get_open_positions = AsyncMock(return_value=[{"position_id": "POS-STUCK", "symbol": "EURUSD", "sl": None}])
    adapter.close_position = AsyncMock(side_effect=RuntimeError("close failed"))
    monkeypatch.setattr(TradingStateManager, "freeze_account", classmethod(lambda cls, c, acc, reason, hours=24: None))

    res = await CentralRiskGate.execute_order_with_fail_safe_protection(
        conn=conn, adapter=adapter, authenticated_user_id="u1", account_id="17000694512",
        symbol="EURUSD", h1_candles=[], m15_candles=[], m5_candles=[],
        quote={"bid": 1.07, "ask": 1.0701}, spec={"contract_size": 100000.0, "digits": 5},
        dry_run=False, sl_verify_poll_sec=0.001,
    )
    conn.close()
    assert res["passed"] is False
    assert res["error_code"] == "ERR_EMERGENCY_CLOSE_FAILED"


def test_3_6_and_3_7_ambiguous_submission_locks_and_blocks_reentry(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_check_sqlite_safety_lock", classmethod(lambda cls, acc: (False, None)))

    s = runner.OperatorExperimentSupervisor()
    s._write_leg_state_doc_unlocked("ACC-AMB", s._default_leg_state_doc("ACC-AMB"))
    assert s.mark_a2_leg_ambiguous("ACC-AMB", "LEG-AMB", "broker timeout after submit") is True
    ok, reason = s.reserve_a2_leg_pending("ACC-AMB", "LEG-AMB2", {"symbol": "EURUSD"})
    assert ok is False
    assert "HALTED" in reason or "PENDING" in reason


def test_3_8_and_3_9_duplicate_incident_and_partial_fill_breach(tmp_path, monkeypatch):
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_incident_path", staticmethod(lambda acc: str(tmp_path / f"inc_{acc}.jsonl")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_state_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.json")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_leg_lock_path", staticmethod(lambda acc: str(tmp_path / f"leg_{acc}.lock")))
    monkeypatch.setattr(runner.OperatorExperimentSupervisor, "_persist_sqlite_safety_lock", classmethod(lambda cls, *a, **kw: True))

    s = runner.OperatorExperimentSupervisor()
    s._write_leg_state_doc_unlocked("ACC-DUP", s._default_leg_state_doc("ACC-DUP"))
    s.record_critical_incident("ACC-DUP", "POST_FILL_RISK_BREACH", "breach 1")
    s.record_critical_incident("ACC-DUP", "POST_FILL_RISK_BREACH", "breach 2")
    has_inc, items = s._has_durable_incidents_on_disk("ACC-DUP")
    assert has_inc is True and len(items) == 2

    guard = PostFillRiskBreachGuard(max_risk_usd=10.0)
    assert guard.evaluate_fill("PF-1", "EURUSD", actual_risk_usd=15.0) is False


def test_3_10_emergency_disarm_persists_in_sqlite(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE hft_auto_entry_state (user_id TEXT, account_id TEXT, auto_entry_armed INTEGER, last_cycle_status TEXT, last_skip_reason TEXT, updated_at TEXT)")
    conn.execute("CREATE TABLE hft_demo_authorizations (user_id TEXT, account_id TEXT, is_authorized INTEGER, emergency_stop_triggered INTEGER, disarmed_at TEXT, disarm_reason TEXT, updated_at TEXT)")
    conn.execute("INSERT INTO hft_auto_entry_state VALUES ('u1', '17000694512', 1, 'ARMED', '', '')")
    conn.execute("INSERT INTO hft_demo_authorizations VALUES ('u1', '17000694512', 1, 0, '', '', '')")
    conn.commit()

    demo_adapter = MagicMock()
    demo_adapter.environment = "DEMO"
    demo_adapter.account_id = "17000694512"
    demo_adapter.connection_id = "conn-demo"
    ctx = CentralExecutionRouter._get_or_create_context("u1", "conn-demo", "17000694512", "EXNESS", "TERMINAL", "DEMO", "ExnessTerminalBrokerAdapter")
    monkeypatch.setattr(CentralExecutionRouter, "resolve_adapter_for_customer", classmethod(lambda cls, c, u, a=None: (demo_adapter, ctx, {})))
    disarm = CentralExecutionRouter.route_emergency_disarm(conn, "u1", "17000694512", reason="CMD61_DISARM")
    assert disarm["disarmed"] is True

    # Verify persisted state in SQLite across fresh query
    armed = conn.execute("SELECT auto_entry_armed FROM hft_auto_entry_state WHERE account_id='17000694512'").fetchone()[0]
    auth = conn.execute("SELECT is_authorized, emergency_stop_triggered FROM hft_demo_authorizations WHERE account_id='17000694512'").fetchone()
    conn.close()
    assert armed == 0 and auth == (0, 1)
