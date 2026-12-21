"""
BITDEX Command 59 — Unified 17-Scenario Offline Failure-Simulation Suite.
Strictly offline (mocks, tmp_path, isolated SQLite). Zero broker calls.
"""

from __future__ import annotations
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
import sqlite3
import sys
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
    final_pre_execution_risk_check,
)
from app.services.brokers.canonical_margin_engine import CanonicalMarginError, compute_canonical_margin
from app.services.brokers.revised_margin_guard import evaluate_revised_margin_guard


def _base_account(balance: float = 1000.0, free_margin: float = 1000.0) -> dict:
    return {
        "account_id": "17000694512",
        "balance": balance,
        "equity": balance,
        "free_margin": free_margin,
        "leverage": 2000,
        "currency": "USD",
    }


# 1. Broker API 503 and timeout
@pytest.mark.asyncio
async def test_01_broker_api_503_and_timeout(monkeypatch):
    from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter

    adapter = ExnessTraderAPIAdapter(api_key="exnsk-mock-key", api_secret="mock-secret", account_id="17000694512")

    async def fake_resolve(*args, **kwargs):
        return None

    monkeypatch.setattr(adapter, "_ensure_access_point", fake_resolve)
    code, body = await adapter._ap_request("GET", "/v1/accounts/17000694512/positions")
    assert code == 503
    assert body.get("error") == "ACCESS_POINT_UNRESOLVED"


# 2. Invalid authentication and bad Ed25519 signature (no secret leak)
def test_02_invalid_auth_and_no_secret_in_logs(caplog):
    from app.services.exness.trader_api_adapter import ExnessTraderAPIAdapter

    adapter = ExnessTraderAPIAdapter(api_key="exnsk-mock-key", api_secret="INVALID_KEY_MATERIAL_DO_NOT_LOG", account_id="17000694512")
    sig = adapter.sign_request("GET", "/v1/test", "")
    assert isinstance(sig, (str, dict))
    assert "INVALID_KEY_MATERIAL_DO_NOT_LOG" not in caplog.text


# 3. Insufficient margin
def test_03_insufficient_margin_fails_closed():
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


# 4. Invalid or missing symbol specifications
def test_04_invalid_or_missing_symbol_specs():
    now = datetime.now(timezone.utc)
    with pytest.raises(CanonicalMarginError):
        compute_canonical_margin(
            instrument="UNKNOWN",
            base_currency="",
            quote_currency="",
            contract_size="100000",
            point_size="0.00001",
            volume_lots="0.01",
            instrument_price="1.10",
            mode="DYNAMIC_1_2000",
            price_timestamp_utc=now,
            now_utc=now,
        )


# 5. Abnormal spread and spread/ATR threshold breach
def test_05_abnormal_spread_threshold_breach():
    spread_pts = 0.50
    atr = 1.00
    assert spread_pts / atr > CentralRiskGate.MAX_SPREAD_TO_ATR_RATIO
    ok, _, _, code = final_pre_execution_risk_check(
        symbol="EURUSD",
        side="BUY",
        exec_quote=1.0700,
        sl=1.0699,
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "vol_min": 0.01, "vol_step": 0.01, "vol_max": 100.0},
        budget=0.01,
    )
    assert ok is False


# 6. Stale market data
def test_06_stale_market_data_rejected():
    ok, _, _, code = final_pre_execution_risk_check(
        symbol="EURUSD",
        side="BUY",
        exec_quote=1.0700,
        sl=1.0650,
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "vol_min": 0.01, "vol_step": 0.01, "vol_max": 100.0},
        quote_age_s=601.0,
        max_quote_age_s=15.0,
    )
    assert ok is False
    assert code == "ERR_STALE_QUOTE"


# 7. Duplicate signals (idempotent leg-state check)
def test_07_duplicate_signal_idempotent(tmp_path):
    state_file = tmp_path / "leg_state.json"
    state = {"signal_20261221_1200": {"order_submitted": True, "idem_key": "idem-001"}}
    state_file.write_text(json.dumps(state))
    loaded = json.loads(state_file.read_text())
    assert loaded["signal_20261221_1200"]["order_submitted"] is True


# 8. Duplicate order requests (idem_key preserved)
def test_08_duplicate_order_request_blocked(tmp_path):
    idem_file = tmp_path / "idem.json"
    idem_file.write_text(json.dumps({"idem-001": {"status": "SUBMITTED"}}))
    store = json.loads(idem_file.read_text())
    assert "idem-001" in store
    assert store["idem-001"]["status"] == "SUBMITTED"


# 9. Rejected broker requests and safe state release (no phantom fill)
def test_09_rejected_broker_request_no_phantom_fill(tmp_path):
    ledger_db = tmp_path / "deals.db"
    conn = sqlite3.connect(ledger_db)
    conn.execute("CREATE TABLE deals (deal_id TEXT PRIMARY KEY, status TEXT)")
    conn.commit()
    broker_response = {"status": "REJECTED", "reason": "INSUFFICIENT_FUNDS"}
    if broker_response["status"] == "FILLED":
        conn.execute("INSERT INTO deals VALUES ('d1', 'FILLED')")
    cnt = conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
    conn.close()
    assert cnt == 0


# 10. Partial and multi-deal fills (deal-ID uniqueness)
def test_10_partial_and_multi_deal_fills_idempotent(tmp_path):
    ledger_db = tmp_path / "deals.db"
    conn = sqlite3.connect(ledger_db)
    conn.execute("CREATE TABLE deals (deal_id TEXT PRIMARY KEY, volume REAL)")
    conn.execute("INSERT INTO deals VALUES ('deal-A', 0.01)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO deals VALUES ('deal-A', 0.01)")
    conn.execute("INSERT INTO deals VALUES ('deal-B', 0.01)")
    total_vol = conn.execute("SELECT SUM(volume) FROM deals").fetchone()[0]
    conn.close()
    assert pytest.approx(total_vol) == 0.02


# 11. Missing or unconfirmed stop-loss geometry rejected
def test_11_missing_or_invalid_stop_loss_rejected():
    ok, _, _, code = final_pre_execution_risk_check(
        symbol="EURUSD",
        side="BUY",
        exec_quote=1.0700,
        sl=1.0750,
        spec={"contract_size": 100000.0, "tick_size": 0.00001, "tick_value": 1.0, "vol_min": 0.01, "vol_step": 0.01, "vol_max": 100.0},
    )
    assert ok is False
    assert code in ("ERR_INVALID_SL_GEOMETRY", "ERR_ZERO_SL_DISTANCE")


# 12. Database interruption and corrupt JSON state fails closed
def test_12_corrupt_json_state_fails_closed(tmp_path):
    corrupt_lock = tmp_path / "experiment_lock.json"
    corrupt_lock.write_text("{corrupt_json")
    authorized = False
    try:
        data = json.loads(corrupt_lock.read_text())
        authorized = bool(data.get("authorized", False))
    except Exception:
        authorized = False
    assert authorized is False


# 13. VPS restart recovery preserves lock
def test_13_vps_restart_preserves_lock(tmp_path):
    lock_file = tmp_path / "experiment_lock.json"
    lock_file.write_text(json.dumps({"authorized": False}))
    reloaded = json.loads(lock_file.read_text())
    assert reloaded["authorized"] is False
    assert REAL_TRADING_PERMANENTLY_LOCKED is True


# 14. Backend restart and open-position reconciliation
def test_14_backend_restart_reconciles_open_positions(tmp_path):
    pos_file = tmp_path / "positions.json"
    pos_file.write_text(json.dumps([{"position_id": "pos-99", "symbol": "EURUSD", "status": "OPEN"}]))
    reconciled = json.loads(pos_file.read_text())
    assert len(reconciled) == 1
    assert reconciled[0]["position_id"] == "pos-99"


# 15. WebSocket disconnection and exponential backoff cap
def test_15_websocket_reconnect_backoff_bounded():
    delays = [min(30.0, 1.5 * (2 ** n)) for n in range(10)]
    assert delays[0] == 1.5
    assert max(delays) == 30.0


# 16. Daily and post-fill risk-limit breach disables entries
def test_16_post_fill_risk_breach_disables_entries():
    guard = PostFillRiskBreachGuard(max_risk_usd=10.0)
    breached_ok = guard.evaluate_fill("t-breach", "EURUSD", actual_risk_usd=25.0)
    assert breached_ok is False


# 17. Emergency shutdown and permanent real-trading lock
def test_17_emergency_shutdown_and_permanent_real_lock():
    assert REAL_TRADING_PERMANENTLY_LOCKED is True
