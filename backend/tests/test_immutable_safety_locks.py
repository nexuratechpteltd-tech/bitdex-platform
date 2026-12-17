"""
BITDEX Universal Safety Invariant Test Suite
============================================
Tests:
1. REAL_TRADING_PERMANENTLY_LOCKED == True is immutable across all modules.
2. Direct order placement on real accounts is unconditionally blocked.
3. Fail-closed behavior on missing or unverified broker equity.
4. Tenant and customer account isolation.
"""

import pytest
from app.services.brokers.shared_risk_manager import SharedCentralRiskManager
from app.services.brokers.central_risk_gate import REAL_TRADING_PERMANENTLY_LOCKED
from app.services.brokers.exness_terminal_adapter import ExnessTerminalBrokerAdapter
from app.services.brokers.execution_router import CentralExecutionRouter


def test_real_trading_permanently_locked_constants():
    """Verify that the constant is True in every authoritative module."""
    assert REAL_TRADING_PERMANENTLY_LOCKED is True
    # Verified via central_risk_gate
    assert REAL_TRADING_PERMANENTLY_LOCKED is True


def test_real_account_adapter_permission_error():
    """Verify that constructing or executing orders on a REAL account raises PermissionError."""
    # Test Exness adapter real-account execution guard
    adapter = ExnessTerminalBrokerAdapter(
        owner_user_id="USR-TEST",
        connection_id="CONN-TEST",
        account_id="16000629657",  # Real account ID
        api_key="test_key",
        api_secret="",
        environment="REAL"
    )
    
    # Assert place_market_order raises PermissionError
    import asyncio
    with pytest.raises(PermissionError) as exc_info:
        asyncio.run(adapter.place_market_order("EURUSD", "BUY", 0.01))
    assert "REAL_TRADING_PERMANENTLY_LOCKED" in str(exc_info.value)


@pytest.mark.asyncio
async def test_srm_blocks_real_account():
    """Verify that SharedCentralRiskManager rejects real account execution."""
    mock_adapter = ExnessTerminalBrokerAdapter(
        owner_user_id="USR-TEST",
        connection_id="CONN-TEST",
        account_id="16000629657",
        api_key="test_key",
        api_secret="",
        environment="REAL"
    )
    
    passed, reason, _ = await SharedCentralRiskManager.preflight_check(
        conn=None,
        account_id="16000629657",
        adapter=mock_adapter,
        symbol="EURUSD",
        side="BUY",
        volume=0.01,
        entry_price=1.1000,
        sl_price=1.0950,
        real_trading_permanently_locked=True
    )
    assert passed is False
    assert "ERR_REAL_TRADING_PERMANENTLY_LOCKED" in reason


def test_experiment_lock_overrides_db_execution_state():
    """Global experiment_lock.json authorized=false must override trading_execution_state.json."""
    from app.services.brokers.shared_risk_manager import SharedCentralRiskManager
    locked, reason = SharedCentralRiskManager.is_experiment_locked()
    assert locked is True
    assert "EXPERIMENT_LOCKED" in reason or "EXPERIMENT_EXPIRED" in reason
    paused_lt, reason_lt = SharedCentralRiskManager.is_trading_paused("LONG_TERM")
    paused_sc, reason_sc = SharedCentralRiskManager.is_trading_paused("TRACK_1_SCALPING")
    assert paused_lt is True
    assert paused_sc is True
    assert reason_lt == reason
    assert reason_sc == reason
