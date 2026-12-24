"""Gateway close path against the mock broker: gates, write-ahead order, no retry, mismatches halt."""
import json
import os

import pytest

from bitdex_demo.execution import Halted, MockBroker, OrderRefused
from bitdex_demo.execution.broker import BrokerPort
from bitdex_demo.killswitch import KillSwitchTripped
from tests_demo.integration.test_wiring import Wiring, approved, gw_intent


@pytest.fixture
def w(tmp_path):
    return Wiring(tmp_path)


def kinds(w):
    return [json.loads(x)["kind"] for x in open(str(w.gw._wal))]


def test_close_happy_path_removes_the_position_and_reconciles_clean(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    r = w.gw.close(coid, "CH_EXIT")
    assert r["state"] == "CLOSED" and r["mismatches"] == [] and w.broker.positions == {}
    assert w.broker.close_calls == [(coid, "EURUSD", "BUY", "0.05")]
    k = kinds(w)
    assert k.index("CLOSE_INTENT") < k.index("CLOSED")           # written before the call result is recorded


def test_new_entry_is_possible_after_a_close(w):
    w.gw.submit(gw_intent(), approved())
    w.gw.close(w.broker.submit_calls[0][0], "CH_EXIT")
    r = w.gw.submit(gw_intent(), approved())
    assert r["state"] == "SUBMITTED" and r["mismatches"] == []


def test_close_of_unknown_or_already_closed_order_is_refused_without_a_broker_call(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.gw.close(coid, "CH_EXIT")
    for c in (coid, "NOPE"):
        with pytest.raises(ValueError):
            w.gw.close(c, "CH_EXIT")
    assert len(w.broker.close_calls) == 1


def test_close_is_blocked_by_a_halt_flag(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.broker.inject_orphan("XAUUSD")
    w.gw.reconcile_now()
    assert w.gw.halted()
    with pytest.raises(Halted):
        w.gw.close(coid, "CH_EXIT")
    assert w.broker.close_calls == []


def test_close_is_blocked_when_the_kill_switch_is_tripped_a_human_decides(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.dd_flag.write_text("")
    w.watcher.run_once()
    with pytest.raises(KillSwitchTripped):
        w.gw.close(coid, "CH_EXIT")
    assert w.broker.close_calls == []


def test_close_on_a_non_demo_account_is_refused(w):
    from bitdex_demo.execution import AccountNotAllowed
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.broker._account = "NOT-ALLOWED"
    with pytest.raises(AccountNotAllowed):
        w.gw.close(coid, "CH_EXIT")
    assert w.broker.close_calls == []


def test_a_timeout_on_close_halts_and_is_never_retried(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.broker.fault["close_timeout"] = True
    r = w.gw.close(coid, "CH_EXIT")
    assert r["state"] == "CLOSE_UNKNOWN_HALTED" and w.gw.halted() and len(w.broker.close_calls) == 1
    with pytest.raises(Halted):
        w.gw.close(coid, "CH_EXIT")
    assert len(w.broker.close_calls) == 1 and "CLOSE_UNKNOWN" in kinds(w)


def test_a_broker_that_says_ok_but_did_not_close_is_caught_by_reconcile(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.broker.fault["close_ignored"] = True
    r = w.gw.close(coid, "CH_EXIT")
    assert r["state"] == "CLOSED" and r["mismatches"] and w.gw.halted()


def test_a_broker_without_a_close_refuses(w):
    class NoClose(BrokerPort):
        account_id = server_time = submit_order = find_order = fetch_history = fetch_positions = lambda self, *a, **k: None
    with pytest.raises(OrderRefused):
        NoClose().close_position("c", "EURUSD", "BUY", "0.05")


def test_the_gateway_close_does_not_write_when_the_guard_refuses(w):
    w.gw.submit(gw_intent(), approved())
    coid = w.broker.submit_calls[0][0]
    w.dd_flag.write_text("")
    w.watcher.run_once()
    n = len(kinds(w))
    with pytest.raises(KillSwitchTripped):
        w.gw.close(coid, "CH_EXIT")
    assert len(kinds(w)) == n


def test_mock_close_refuses_wrong_side_or_oversize_and_supports_partial_reduction():
    from bitdex_demo.execution import BrokerError
    b = MockBroker("DEMO-0001")
    b.inject_orphan("EURUSD", "BUY", "1.0")
    with pytest.raises(BrokerError):
        b.close_position("c", "EURUSD", "SELL", "1.0")
    with pytest.raises(BrokerError):
        b.close_position("c", "EURUSD", "BUY", "2.0")
    with pytest.raises(BrokerError):
        b.close_position("c", "GBPUSD", "BUY", "1.0")
    b.close_position("c", "EURUSD", "BUY", "0.4")
    assert str(b.positions["EURUSD"][1]) == "0.6"
