"""Offline tests for the demo-only Exness wrapper, against a fake that mimics the adapter's documented behaviour
(async methods, environment strings, silent 0.01 rounding, no refusal of a missing stop, dry-run default)."""
import asyncio
from decimal import Decimal

import pytest

from bitdex_demo.execution import BrokerError, ExecutionGateway, Halted, OrderRefused
from bitdex_demo.broker.exness_port import ExnessDemoBroker, HistorySchema
from bitdex_demo.killswitch import FileAlerter
from tests_demo.integration.test_wiring import RCFG, T0, Wiring, approved, gw_intent

ACCT = "DEMO-0001"
SCHEMA = HistorySchema(client_ref="comment", order_id="order_id", instrument="instrument", side="side", size="volume",
                       status="state", trade_id="deal_id", price="price", commission="commission", swap="swap", time="t")


class BrokerHistoryPaginationError(Exception):
    pass


class FakeAdapter:
    def __init__(self, env="DEMO", account=ACCT, clock=lambda: T0):
        self.environment, self.account_id, self.live_execution_locked = env, account, True
        self.clock = clock
        self.positions, self.orders, self.deals, self.requests = [], [], [], []
        self.n = 0
        self.fill_price = "1.1"
        self.history_error = None
        self.reject = False

    def unlock_demo_execution_for_test(self, authorized_account_id):
        if self.environment != "DEMO":
            raise PermissionError("REAL locked")
        if str(self.account_id) != str(authorized_account_id):
            raise PermissionError("mismatch")
        self.live_execution_locked = False

    async def get_latest_tick(self, symbol):
        return {"time_ms": int(self.clock() * 1000)}

    async def submit_order(self, req):
        if self.environment == "REAL":
            raise PermissionError("REAL locked")
        self.requests.append(dict(req))
        dry = bool(req.get("dry_run", True)) or bool(self.live_execution_locked)
        if dry:
            return {"status": "DRY_RUN_VERIFIED", "dry_run": True}
        if self.reject:
            return {"status": "REJECTED", "http_status": 400}
        vol = float(f"{float(req.get('volume', 0.01)):.2f}")          # the real adapter rounds silently
        self.n += 1
        side = "BUY" if "buy" in str(req["side"]).lower() else "SELL"
        pid = f"P{self.n}"
        self.positions.append({"position_id": pid, "ticket": pid, "instrument": req["symbol"], "symbol": req["symbol"],
                               "side": side, "volume": vol, "comment": str(req.get("comment"))[:32]})
        self.orders.append({"order": {"order_id": f"O{self.n}", "comment": req["comment"], "instrument": req["symbol"],
                                      "side": side, "volume": vol, "state": "filled"}, "event_time": "x"})
        self.deals.append({"deal": {"deal_id": f"D{self.n}", "comment": req["comment"], "instrument": req["symbol"],
                                    "side": side, "volume": vol, "price": self.fill_price, "commission": 0.35, "swap": 0,
                                    "t": self.clock()}, "event_time": "x"})
        return {"status": "FILLED", "operation_id": f"OP{self.n}"}

    async def close_position(self, ticket, volume=None, dry_run=True):
        self.close_requests = getattr(self, "close_requests", [])
        self.close_requests.append((ticket, volume, dry_run))
        if dry_run or self.live_execution_locked:
            return {"status": "DRY_RUN", "dry_run": True}
        if getattr(self, "close_http", 200) != 200:
            return {"status": "REJECTED", "http_status": self.close_http, "dry_run": False}
        self.positions = [p for p in self.positions if p["ticket"] != ticket]
        return {"status": "closed", "http_status": 200, "dry_run": False}

    async def get_open_positions(self):
        return list(self.positions)

    async def get_complete_order_history(self, days_back=7):
        if self.history_error:
            raise self.history_error
        return list(self.orders)

    async def get_complete_trade_history(self, days_back=7):
        if self.history_error:
            raise self.history_error
        return list(self.deals)


def make(adapter=None, schema=SCHEMA, armed=True, allowed=(ACCT,)):
    a = adapter or FakeAdapter()
    b = ExnessDemoBroker(a, allowed, history_schema=schema)
    if armed:
        b.arm_demo(ACCT)
    return a, b


# ---- construction guards ------------------------------------------------------------------------------
def test_real_environment_is_refused_at_construction():
    with pytest.raises(OrderRefused):
        ExnessDemoBroker(FakeAdapter(env="REAL"), (ACCT,))


def test_lowercase_or_unknown_environment_is_refused():
    for env in ("demo", "Demo", "", None, "LIVE"):
        with pytest.raises(OrderRefused):
            ExnessDemoBroker(FakeAdapter(env=env), (ACCT,))


def test_account_must_be_on_the_allow_list():
    with pytest.raises(OrderRefused):
        ExnessDemoBroker(FakeAdapter(), ("OTHER",))


def test_never_allow_accounts_are_refused_even_if_allow_listed():
    for acct in ("16000629657", "17000109575"):
        with pytest.raises(OrderRefused):
            ExnessDemoBroker(FakeAdapter(account=acct), (acct,))


def test_environment_changing_after_construction_is_caught_on_every_order():
    a, b = make()
    a.environment = "REAL"
    with pytest.raises(OrderRefused):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", "1.09")
    assert a.requests == []


# ---- arming / dry run ---------------------------------------------------------------------------------
def test_starts_in_dry_run_and_sends_nothing_until_armed():
    a, b = make(armed=False)
    assert not b.armed
    with pytest.raises(OrderRefused):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", "1.09")
    assert a.requests == [] and a.positions == []


def test_arming_uses_the_adapters_own_unlock_and_a_wrong_account_fails():
    a = FakeAdapter()
    b = ExnessDemoBroker(a, (ACCT,))
    with pytest.raises(PermissionError):
        b.arm_demo("SOMEONE-ELSE")
    assert not b.armed and a.live_execution_locked
    b.arm_demo(ACCT)
    assert b.armed and not a.live_execution_locked


def test_adapter_still_locked_means_no_order_and_an_error_not_a_fake_success():
    a = FakeAdapter()
    b = ExnessDemoBroker(a, (ACCT,))
    b._dry_run = False                                   # armed flag set but adapter lock never released
    with pytest.raises(BrokerError):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", "1.09")
    assert a.positions == []


# ---- order contents -----------------------------------------------------------------------------------
@pytest.mark.parametrize("stop", [None, "", "0", "-1.0", "nan"])
def test_entry_without_a_positive_stop_is_refused(stop):
    a, b = make()
    with pytest.raises(OrderRefused):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", stop)
    assert a.requests == []


@pytest.mark.parametrize("size", ["0.005", "0.055", "0", "-0.1", "abc", "0.0"])
def test_size_must_be_a_positive_multiple_of_the_lot_step(size):
    a, b = make()
    with pytest.raises(OrderRefused):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", size, "1.1", "1.09")
    assert a.requests == []


def test_client_order_id_longer_than_the_comment_limit_is_refused():
    a, b = make()
    with pytest.raises(OrderRefused):
        b.submit_order("X" * 33, "EURUSD", "BUY", "0.05", "1.1", "1.09")


def test_the_request_has_exact_fields():
    a, b = make()
    b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "SELL", "0.05", "1.1", "1.11")
    r = a.requests[-1]
    assert r == {"symbol": "EURUSD", "side": "sell", "volume": 0.05, "sl": 1.11, "comment": "BX000001-aaaaaaaaaa",
                 "idempotency_key": "BX000001-aaaaaaaaaa", "dry_run": False}


def test_rejected_order_raises_a_broker_error():
    a, b = make()
    a.reject = True
    with pytest.raises(BrokerError):
        b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", "1.09")


# ---- reads --------------------------------------------------------------------------------------------
def test_positions_are_netted_per_instrument_and_zero_net_is_dropped():
    a, b = make()
    a.positions = [{"instrument": "EURUSD", "side": "BUY", "volume": 0.05}, {"instrument": "EURUSD", "side": "SELL", "volume": 0.02},
                   {"instrument": "GBPUSD", "side": "BUY", "volume": 0.03}, {"instrument": "GBPUSD", "side": "SELL", "volume": 0.03}]
    ps = b.fetch_positions()
    assert [(p.instrument, p.side, Decimal(p.size)) for p in ps] == [("EURUSD", "BUY", Decimal("0.03"))]


def test_unreadable_position_record_raises():
    a, b = make()
    a.positions = [{"instrument": "EURUSD", "side": "LONG", "volume": 0.05}]
    with pytest.raises(BrokerError):
        b.fetch_positions()


def test_server_time_comes_from_the_tick_in_seconds():
    a, b = make()
    assert b.server_time() == pytest.approx(T0)


def test_history_without_a_verified_schema_is_cannot_tell():
    a, b = make(schema=None)
    with pytest.raises(BrokerError):
        b.fetch_history()
    with pytest.raises(BrokerError):
        b.find_order("BX000001-aaaaaaaaaa")


def test_history_pagination_failure_is_reported_as_incomplete():
    a, b = make()
    a.history_error = BrokerHistoryPaginationError("x")
    assert b.fetch_history() == ((), (), False)


def test_other_history_errors_are_broker_errors_without_the_message():
    a, b = make()
    a.history_error = RuntimeError("secret=ABCDEF0123456789ABCDEF0123456789")
    with pytest.raises(BrokerError) as e:
        b.fetch_history()
    assert "secret" not in str(e.value)


def test_find_order_open_position_then_history_then_definitely_absent():
    a, b = make()
    b.submit_order("BX000001-aaaaaaaaaa", "EURUSD", "BUY", "0.05", "1.1", "1.09")
    assert b.find_order("BX000001-aaaaaaaaaa").instrument == "EURUSD"
    a.positions.clear()                                           # closed since: found in history
    assert b.find_order("BX000001-aaaaaaaaaa").client_order_id == "BX000001-aaaaaaaaaa"
    assert b.find_order("BX999999-zzzzzzzzzz") is None


# ---- end to end with the real gateway ------------------------------------------------------------------
@pytest.fixture
def e2e(tmp_path):
    w = Wiring(tmp_path)
    a = FakeAdapter(clock=w.ec)
    b = ExnessDemoBroker(a, (ACCT,), history_schema=SCHEMA)
    b.arm_demo(ACCT)
    w.gw = ExecutionGateway(b, str(tmp_path / "exec2"), w.guard, (ACCT,), RCFG, str(w.mm_flag),
                            FileAlerter(str(tmp_path / "alerts2.jsonl")), clock=w.ec)
    return w, a, b


def test_gateway_submits_with_the_stop_and_reconciles_clean(e2e):
    w, a, b = e2e
    r = w.gw.submit(gw_intent(), approved())                       # LONG EURUSD, ref 1.1, stop distance 0.01, size 0.05
    assert r["state"] == "SUBMITTED" and r["mismatches"] == []
    req = a.requests[-1]
    assert req["sl"] == pytest.approx(1.09) and req["side"] == "buy" and req["volume"] == 0.05
    assert not w.gw.halted()


def test_a_short_sends_a_stop_above_the_entry(e2e):
    from bitdex_demo.risk import Intent
    w, a, b = e2e
    w.gw.submit(Intent("engine_a", "EURUSD", "SHORT", T0, 1.1, T0, 0.01), approved())
    assert a.requests[-1]["sl"] == pytest.approx(1.11) and a.requests[-1]["side"] == "sell"


def test_gateway_refuses_before_writing_anything_when_the_size_is_off_the_lot_step(e2e):
    from bitdex_demo.risk import Decision, Reason
    w, a, b = e2e
    with pytest.raises(OrderRefused):
        w.gw.submit(gw_intent(), Decision(True, Reason.APPROVED, "0.055", "50"))
    assert a.requests == []
    import os
    assert not os.path.exists(str(w.gw._wal))                      # nothing was written, not even an intent


def test_gateway_stop_price_must_be_positive(e2e):
    from bitdex_demo.risk import Intent
    w, a, b = e2e
    with pytest.raises(OrderRefused):
        w.gw.submit(Intent("engine_a", "EURUSD", "LONG", T0, 0.005, T0, 0.01), approved())
    assert a.requests == []


def test_silent_rounding_by_the_broker_would_halt_not_slip_through(e2e):
    w, a, b = e2e
    orig = a.submit_order

    async def rounded(req):
        req = dict(req, volume=0.04)
        return await orig(req)
    a.submit_order = rounded
    r = w.gw.submit(gw_intent(), approved())
    assert r["mismatches"] and w.gw.halted()


def test_a_lost_confirmation_is_adopted_not_resubmitted(e2e):
    w, a, b = e2e
    orig = a.submit_order

    async def lose(req):
        await orig(req)
        raise BrokerError("connection dropped after acceptance")
    a.submit_order = lose
    r = w.gw.submit(gw_intent(), approved())
    assert r["state"] == "ADOPTED" and len(a.requests) == 1 and len(a.positions) == 1


def test_an_order_that_never_arrived_halts_instead_of_resubmitting(e2e):
    w, a, b = e2e

    async def never(req):
        raise BrokerError("timed out before sending")
    a.submit_order = never
    r = w.gw.submit(gw_intent(), approved())
    assert r["state"] == "UNKNOWN_HALTED" and w.gw.halted() and a.requests == []


# ---- static properties of the new package --------------------------------------------------------------
def test_broker_package_has_no_network_modules_and_never_imports_the_adapter_or_app():
    import ast
    import os
    import sys
    import bitdex_demo.broker as pkg
    banned = {"socket", "http", "urllib", "requests", "ssl", "smtplib", "ftplib", "subprocess", "ctypes", "sqlite3",
              "websockets", "httpx", "aiohttp"}
    root = os.path.dirname(pkg.__file__)
    n_submit = 0
    for fn in os.listdir(root):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(root, fn)).read()
        assert "REAL_TRADING_PERMANENTLY_LOCKED" not in src
        n_submit += src.count(".submit_order(")
        for node in ast.walk(ast.parse(src)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                   ([node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            for m in mods:
                top = m.split(".")[0]
                assert top in set(sys.stdlib_module_names) and top not in banned, (fn, m)
                assert "trader_api_adapter" not in m and top != "app"
    assert n_submit == 1                                    # the single adapter call; reachable only via ExecutionGateway


def test_only_the_wrapper_calls_the_adapters_order_method_and_only_inside_submit_order():
    import ast
    import bitdex_demo.broker.exness_port as m
    tree = ast.parse(open(m.__file__).read())
    callers = []
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Attribute) and node.attr in ("submit_order", "close_position", "close_all_positions",
                                                                      "close_partial_position", "modify_position",
                                                                      "attach_sl_tp", "modify_order"):
                    callers.append((fn.name, node.attr))
    assert set(callers) <= {("submit_order", "submit_order"), ("close_position", "close_position")}   # no cancel / modify call exists at all


def test_gateway_itself_refuses_a_non_positive_stop_even_with_a_broker_that_would_accept(tmp_path):
    from bitdex_demo.execution import MockBroker
    from bitdex_demo.risk import Intent
    w = Wiring(tmp_path)
    with pytest.raises(OrderRefused):
        w.gw.submit(Intent("engine_a", "EURUSD", "LONG", T0, 0.005, T0, 0.01), approved())
    assert w.broker.submit_calls == []


def test_find_order_cannot_tell_when_history_is_incomplete(e2e):
    w, a, b = e2e
    a.history_error = BrokerHistoryPaginationError("x")
    with pytest.raises(BrokerError):
        b.find_order("BX999999-zzzzzzzzzz")


# ---- close path -----------------------------------------------------------------------------------------
COID = "BX000001-aaaaaaaaaa"


def opened():
    a, b = make()
    b.submit_order(COID, "EURUSD", "BUY", "0.05", "1.1", "1.09")
    return a, b


def test_close_sends_the_ticket_and_the_exact_volume_with_dry_run_off():
    a, b = opened()
    b.close_position(COID, "EURUSD", "BUY", "0.05")
    assert a.close_requests == [("P1", 0.05, False)] and a.positions == []


def test_close_refused_when_not_armed():
    a, b = make(armed=False)
    with pytest.raises(OrderRefused):
        b.close_position(COID, "EURUSD", "BUY", "0.05")
    assert not hasattr(a, "close_requests")


def test_close_refused_when_environment_is_not_demo_any_more():
    a, b = opened()
    a.environment = "REAL"
    with pytest.raises(OrderRefused):
        b.close_position(COID, "EURUSD", "BUY", "0.05")
    assert not hasattr(a, "close_requests")


@pytest.mark.parametrize("inst,side,size", [("GBPUSD", "BUY", "0.05"), ("EURUSD", "SELL", "0.05"), ("EURUSD", "BUY", "0.04"),
                                            ("EURUSD", "BUY", "0.06"), ("EURUSD", "LONG", "0.05"), ("EURUSD", "BUY", "0")])
def test_close_refused_when_the_position_does_not_match_exactly(inst, side, size):
    a, b = opened()
    with pytest.raises(OrderRefused):
        b.close_position(COID, inst, side, size)
    assert not hasattr(a, "close_requests") and len(a.positions) == 1


def test_close_refused_when_no_position_or_several_match():
    a, b = opened()
    with pytest.raises(OrderRefused):
        b.close_position("BX999999-zzzzzzzzzz", "EURUSD", "BUY", "0.05")
    a.positions.append(dict(a.positions[0], ticket="P9", position_id="P9"))
    with pytest.raises(OrderRefused):
        b.close_position(COID, "EURUSD", "BUY", "0.05")
    assert not hasattr(a, "close_requests")


def test_close_that_the_adapter_left_in_dry_run_is_an_error_not_a_success():
    a, b = opened()
    a.live_execution_locked = True
    with pytest.raises(BrokerError):
        b.close_position(COID, "EURUSD", "BUY", "0.05")
    assert len(a.positions) == 1


def test_close_with_a_bad_http_status_is_an_error():
    a, b = opened()
    a.close_http = 500
    with pytest.raises(BrokerError):
        b.close_position(COID, "EURUSD", "BUY", "0.05")


def test_gateway_close_end_to_end_clean(e2e):
    w, a, b = e2e
    w.gw.submit(gw_intent(), approved())
    coid = a.positions[0]["comment"]
    r = w.gw.close(coid, "CH_EXIT")
    assert r["state"] == "CLOSED" and r["mismatches"] == [] and not w.gw.halted()
    assert a.positions == [] and a.close_requests[0][2] is False
    kinds = [__import__("json").loads(x)["kind"] for x in open(str(w.gw._wal))]
    assert kinds.index("CLOSE_INTENT") < kinds.index("CLOSED")


def test_gateway_cannot_close_twice_or_an_unknown_order(e2e):
    w, a, b = e2e
    w.gw.submit(gw_intent(), approved())
    coid = a.positions[0]["comment"]
    w.gw.close(coid, "CH_EXIT")
    with pytest.raises(ValueError):
        w.gw.close(coid, "CH_EXIT")
    with pytest.raises(ValueError):
        w.gw.close("NOPE", "CH_EXIT")
    assert len(a.close_requests) == 1


def test_close_when_the_broker_position_is_not_there_halts_and_is_not_retried(e2e):
    w, a, b = e2e
    w.gw.submit(gw_intent(), approved())
    coid = a.positions[0]["comment"]
    a.positions.clear()                                           # someone closed it by hand
    r = w.gw.close(coid, "CH_EXIT")
    assert r["state"] == "CLOSE_REFUSED_HALTED" and w.gw.halted() and not hasattr(a, "close_requests")
