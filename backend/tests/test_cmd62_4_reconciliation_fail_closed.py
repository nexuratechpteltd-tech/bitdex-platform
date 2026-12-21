"""
Command 62.4 — Fail-Closed Both-Sided Missing/Invalid Field Reconciliation Tests.
Exercises ExnessTraderAPIAdapter.reconcile_account() directly.
"""

from unittest.mock import AsyncMock

import pytest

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


@pytest.mark.asyncio
async def test_both_symbols_missing_discrepancy(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "MISSING_SYMBOL"


@pytest.mark.asyncio
async def test_both_directions_missing_discrepancy(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01, "entry_price": 1.07000}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "volume": 0.01, "entry_price": 1.07000}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "MISSING_OR_INVALID_DIRECTION"


@pytest.mark.asyncio
async def test_both_entry_prices_missing_discrepancy(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "INVALID_OR_MISSING_ENTRY_PRICE"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_symbol", [None, "", "   "])
async def test_both_symbols_empty_or_whitespace_discrepancy(monkeypatch, bad_symbol):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": bad_symbol, "direction": "BUY", "volume": 0.01, "entry_price": 1.07}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": bad_symbol, "direction": "BUY", "volume": 0.01, "entry_price": 1.07}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "MISSING_SYMBOL"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_dir", [None, "HOLD", 2, True])
async def test_both_directions_invalid_discrepancy(monkeypatch, bad_dir):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "direction": bad_dir, "volume": 0.01, "entry_price": 1.07}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": bad_dir, "volume": 0.01, "entry_price": 1.07}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "MISSING_OR_INVALID_DIRECTION"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_px", [None, "abc", float("nan"), float("inf"), float("-inf")])
async def test_both_entry_prices_nan_or_infinite_discrepancy(monkeypatch, bad_px):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": bad_px}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": bad_px}]
    )
    assert res["discrepancies"] == 1
    assert res["discrepancy_details"][0]["type"] == "INVALID_OR_MISSING_ENTRY_PRICE"


@pytest.mark.asyncio
async def test_one_side_missing_other_valid_discrepancy(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [{"position_id": "P1", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07}],
    )
    res = await adapter.reconcile_account(
        local_positions=[{"position_id": "P1", "volume": 0.01}]
    )
    types = {d["type"] for d in res["discrepancy_details"]}
    assert types == {"MISSING_SYMBOL", "MISSING_OR_INVALID_DIRECTION", "INVALID_OR_MISSING_ENTRY_PRICE"}
    assert res["discrepancies"] == 3


@pytest.mark.asyncio
async def test_valid_matching_and_numeric_buy_0_sell_1_and_duplicates(monkeypatch):
    adapter = _make_adapter(
        monkeypatch,
        [
            {"position_id": "P_BUY0", "symbol": "EURUSD", "type": 0, "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_SELL1", "symbol": "GBPUSD", "direction": 1, "volume": 0.02, "entry_price": 1.25000},
        ],
    )
    res_ok = await adapter.reconcile_account(
        local_positions=[
            {"position_id": "P_BUY0", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07000},
            {"position_id": "P_SELL1", "symbol": "GBPUSD", "side": "SELL", "volume": 0.02, "entry_price": 1.25000},
        ]
    )
    assert res_ok["discrepancies"] == 0

    adapter_dup = _make_adapter(
        monkeypatch,
        [
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": 0, "volume": 0.01, "entry_price": 1.07},
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": 0, "volume": 0.01, "entry_price": 1.07},
        ],
    )
    res_dup = await adapter_dup.reconcile_account(
        local_positions=[
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07},
            {"position_id": "P_DUP", "symbol": "EURUSD", "direction": "BUY", "volume": 0.01, "entry_price": 1.07},
        ]
    )
    types = [d["type"] for d in res_dup["discrepancy_details"]]
    assert "DUPLICATE_BROKER_POSITION_ID" in types
    assert "DUPLICATE_LOCAL_POSITION_ID" in types
    assert res_dup["discrepancies"] == 2
