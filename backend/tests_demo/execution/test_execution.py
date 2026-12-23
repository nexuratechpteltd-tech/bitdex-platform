"""Offline tests for execution truth (plan v2 EX-1..EX-12) against the in-process MockBroker."""
import ast
import hashlib
import json
import os
from decimal import Decimal

import pytest

from bitdex_demo.execution import (AccountNotAllowed, ExecutionGateway, Halted, MismatchClass, MockBroker, ReconcileConfig,
                                   redact, reconcile, take_snapshot)
from bitdex_demo.execution.types import BrokerPosition, BrokerTrade, Snapshot
from bitdex_demo.killswitch import FileAlerter, KillSwitchTripped
from bitdex_demo.risk import Decision, Intent, Reason, declog

T0 = 1_800_000_000.0
DEMO = "DEMO-0001"


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


class FakeGuard:
    def __init__(self, tripped=False):
        self.tripped = tripped

    def require(self, action):
        if self.tripped:
            from types import SimpleNamespace
            raise KillSwitchTripped(SimpleNamespace(reasons=("X",), tripped=True), action)


CFG = ReconcileConfig(price_tolerance_frac=Decimal("0.001"), fill_grace_s=10.0)


def approved(size="0.05", risk="50"):
    return Decision(True, Reason.APPROVED, size, risk)


def intent(inst="EURUSD", direction="LONG", price=1.1):
    return Intent("engine_a", inst, direction, T0, price, T0, 0.01)


class Rig:
    def __init__(self, tmp_path, allowed=(DEMO,), guard=None, account=DEMO):
        self.clock = Clock()
        self.broker = MockBroker(account, clock=self.clock)
        self.alerts = tmp_path / "alerts.jsonl"
        self.halt = tmp_path / "exec_mismatch.flag"
        self.dir = tmp_path / "exec"
        self.gw = ExecutionGateway(self.broker, str(self.dir), guard or FakeGuard(), allowed, CFG, str(self.halt),
                                   FileAlerter(str(self.alerts)), clock=self.clock)

    def wal(self):
        return [json.loads(x) for x in open(self.dir / "intent_log.jsonl")]

    def kinds(self):
        return [e["kind"] for e in self.wal()]


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# --------------------------------------------------------------------- happy path
def test_happy_path_submit_reconciles_clean_and_agrees(rig):
    r = rig.gw.submit(intent(), approved())
    assert r["state"] == "SUBMITTED" and r["mismatches"] == []
    assert rig.kinds() == ["INTENT", "SUBMITTED", "RECONCILE"]
    assert rig.gw.positions_agree() and not rig.gw.halted()
    assert len(rig.broker.submit_calls) == 1


def test_short_maps_to_sell(rig):
    rig.gw.submit(intent(direction="SHORT"), approved())
    assert rig.wal()[0]["data"]["side"] == "SELL" and rig.broker.positions["EURUSD"][0] == "SELL"


def test_rejected_decision_never_becomes_an_order(rig):
    with pytest.raises(ValueError):
        rig.gw.submit(intent(), Decision(False, Reason.PORTFOLIO_CAP))
    assert rig.broker.submit_calls == [] and not (rig.dir / "intent_log.jsonl").exists()


def test_invalid_size_refused(rig):
    for s in ("0", "-1", "NaN"):
        with pytest.raises(ValueError):
            rig.gw.submit(intent(), approved(size=s))
    assert rig.broker.submit_calls == []


# --------------------------------------------------------------------- EX-1 write-ahead
def test_EX1_intent_is_on_disk_before_the_broker_call(rig):
    seen = {}
    orig = rig.broker.submit_order

    def spy(coid, *a):
        seen["wal_has_it"] = any(e["data"].get("coid") == coid and e["kind"] == "INTENT" for e in rig.wal())
        return orig(coid, *a)

    rig.broker.submit_order = spy
    rig.gw.submit(intent(), approved())
    assert seen["wal_has_it"] is True


def test_EX1_client_order_ids_are_unique(rig):
    ids = set()
    for inst in ("EURUSD", "GBPUSD", "USDJPY", "XAUUSD"):
        rig.gw.submit(intent(inst), approved())
        ids.add(rig.wal()[-3]["data"]["coid"])
    assert len(ids) == 4 and all(i.startswith("BX") for i in ids)


def test_EX1_log_is_hash_chained_and_tamper_evident(rig):
    rig.gw.submit(intent(), approved())
    p = rig.dir / "intent_log.jsonl"
    p.write_text(p.read_text().replace('"size":"0.05"', '"size":"9.99"', 1))
    assert not declog.verify_log(str(p))[0]
    with pytest.raises(Halted):
        rig.gw.submit(intent("GBPUSD"), approved())
    assert rig.broker.submit_calls and len(rig.broker.submit_calls) == 1       # nothing new was sent


def test_EX1_crash_between_intent_and_broker_is_found_on_reconcile(rig):
    rig.gw._w(rig.gw._wal, "INTENT", {"coid": "BXCRASH", "strategy_id": "engine_a", "instrument": "EURUSD", "side": "BUY",
                                       "size": "0.05", "expected_price": "1.1", "intent_time": T0, "risk_usd": "50"})
    mm = rig.gw.reconcile_now()
    assert [m.kind for m in mm] == [MismatchClass.UNKNOWN_STATE] and rig.gw.halted()
    assert rig.broker.submit_calls == []                                        # recovery never resubmits


def test_EX1_crash_after_broker_accepted_is_adopted_by_query(rig):
    rig.broker.submit_order("BXLATE", "EURUSD", "BUY", "0.05", "1.1")
    rig.gw._w(rig.gw._wal, "INTENT", {"coid": "BXLATE", "strategy_id": "engine_a", "instrument": "EURUSD", "side": "BUY",
                                        "size": "0.05", "expected_price": "1.1", "intent_time": T0, "risk_usd": "50"})
    n = len(rig.broker.submit_calls)
    mm = rig.gw.reconcile_now()
    assert mm == [] and "ADOPTED" in rig.kinds() and len(rig.broker.submit_calls) == n


# --------------------------------------------------------------------- EX-3 / EX-4 each mismatch class
def _expect(rig, kind, advance=0, **fault):
    rig.broker.fault.update({k: True for k in fault})
    rig.gw.submit(intent(), approved())
    rig.clock.t += advance
    mm = rig.gw.reconcile_now() if advance else []
    got = {m.kind for m in rig.gw.reconcile_now()} if not mm else {m.kind for m in mm}
    # the submit-time reconcile already halted; look at what the log recorded as classes
    classes = {c for e in rig.wal() if e["kind"] == "RECONCILE" for c in e["data"]["classes"]}
    assert kind.value in classes | {m.kind.value for m in (mm or [])}, (classes, got)
    return classes


def test_EX3_missing_fill_after_grace(rig):
    rig.broker.fault["drop_fill"] = True
    rig.broker.fault["no_position"] = True
    rig.gw.submit(intent(), approved())
    assert not rig.gw.halted()                      # within grace: not yet a mismatch
    rig.clock.t += 11
    assert MismatchClass.MISSING_FILL in {m.kind for m in rig.gw.reconcile_now()} and rig.gw.halted()


def test_EX3_in_flight_order_is_not_a_phantom_or_orphan_within_grace(rig):
    rig.broker.fault.update(drop_fill=True, no_position=True)
    rig.gw.submit(intent(), approved())
    assert not rig.gw.halted()
    rig.clock.t += 11
    kinds = {m.kind for m in rig.gw.reconcile_now()}
    assert {MismatchClass.MISSING_FILL, MismatchClass.PHANTOM_POSITION} <= kinds


def test_EX3_duplicate_fill(rig):
    _expect(rig, MismatchClass.DUPLICATE_FILL, duplicate_fill=True)
    assert rig.gw.halted()


def test_EX3_wrong_size(rig):
    _expect(rig, MismatchClass.WRONG_SIZE, wrong_size=True)
    assert rig.gw.halted()


def test_EX3_wrong_side(rig):
    _expect(rig, MismatchClass.WRONG_SIDE, wrong_side=True)
    assert rig.gw.halted()


def test_EX3_orphan_position(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.inject_orphan("XAUUSD")
    assert MismatchClass.ORPHAN_POSITION in {m.kind for m in rig.gw.reconcile_now()} and rig.gw.halted()


def test_EX3_phantom_position(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.remove_position("EURUSD")
    assert MismatchClass.PHANTOM_POSITION in {m.kind for m in rig.gw.reconcile_now()} and rig.gw.halted()


def test_EX3_price_deviation_beyond_tolerance_but_not_within(rig):
    rig.broker.slip = Decimal("0.0005")             # 0.045% < 0.1%
    assert rig.gw.submit(intent(), approved())["mismatches"] == []
    r2 = Rig(rig.dir.parent / "b")
    os.makedirs(r2.dir.parent, exist_ok=True)
    r2.broker.slip = Decimal("0.01")                # 0.9% > 0.1%
    assert [m["kind"] for m in r2.gw.submit(intent(), approved())["mismatches"]] == ["PRICE_DEVIATION"]


@pytest.mark.parametrize("fault", ["history_error", "positions_error", "time_error"])
def test_EX3_unknown_state_on_api_error_and_no_secret_leaks(rig, fault):
    rig.gw.submit(intent(), approved())
    rig.broker.fault[fault] = True
    mm = rig.gw.reconcile_now()
    assert [m.kind for m in mm] == [MismatchClass.UNKNOWN_STATE] and rig.gw.halted()
    blob = open(rig.dir / "intent_log.jsonl").read() + open(rig.alerts).read()
    assert "SUPERSECRETVALUE" not in blob and "abcdefghijklmnopqrstuvwxyz0123456789" not in blob


def test_EX4_any_mismatch_halts_alerts_and_sends_no_corrective_order(rig):
    rig.gw.submit(intent(), approved())
    calls = len(rig.broker.submit_calls)
    rig.broker.inject_orphan("XAUUSD")
    rig.gw.reconcile_now()
    assert rig.gw.halted() and len(rig.broker.submit_calls) == calls
    assert "EXECUTION_HALT" in open(rig.alerts).read()


def test_EX4_halt_is_recorded_in_the_intent_log_with_its_classes(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.inject_orphan("XAUUSD")
    rig.gw.reconcile_now()
    halts = [e for e in rig.wal() if e["kind"] == "HALT"]
    assert len(halts) == 1 and halts[0]["data"]["mismatches"][0]["kind"] == "ORPHAN_POSITION"
    assert "ORPHAN_POSITION" in open(rig.halt).read()


def test_EX4_halt_blocks_new_intents_and_nothing_in_gateway_can_clear_it(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.inject_orphan("XAUUSD")
    rig.gw.reconcile_now()
    with pytest.raises(Halted):
        rig.gw.submit(intent("GBPUSD"), approved())
    assert not any(n for n in dir(rig.gw) if "clear" in n.lower() or "resume" in n.lower() or "unhalt" in n.lower())
    assert not rig.gw.positions_agree()
    os.remove(rig.halt)                              # human
    rig.broker.remove_position("XAUUSD")
    assert rig.gw.reconcile_now() == [] and rig.gw.positions_agree()


def test_EX4_dangling_symlink_halt_flag_still_halts(rig):
    os.symlink(str(rig.halt.parent / "nowhere"), str(rig.halt))
    with pytest.raises(Halted):
        rig.gw.submit(intent(), approved())


def test_EX4_alert_failure_does_not_unhalt(tmp_path):
    r = Rig(tmp_path)
    r.gw._alert = type("Bad", (), {"send": lambda self, p: (_ for _ in ()).throw(OSError("disk"))})()
    r.gw.submit(intent(), approved())
    r.broker.inject_orphan("XAUUSD")
    r.gw.reconcile_now()
    assert r.gw.halted()


# --------------------------------------------------------------------- EX-5 idempotency
def test_EX5_timeout_after_accept_is_adopted_by_query_with_no_second_order(rig):
    rig.broker.fault["timeout_after_accept"] = True
    r = rig.gw.submit(intent(), approved())
    assert r["state"] == "ADOPTED" and r["mismatches"] == []
    assert len(rig.broker.submit_calls) == 1 and not rig.gw.halted()
    assert rig.kinds()[:3] == ["INTENT", "SUBMIT_UNKNOWN", "ADOPTED"]


def test_EX5_timeout_lost_halts_and_never_resubmits(rig):
    rig.broker.fault["timeout_lost"] = True
    r = rig.gw.submit(intent(), approved())
    assert r["state"] == "UNKNOWN_HALTED" and rig.gw.halted()
    assert len(rig.broker.submit_calls) == 1
    rig.broker.fault.clear()
    assert len(rig.broker.submit_calls) == 1


def test_EX5_query_failure_halts_and_never_resubmits(rig):
    rig.broker.fault.update(timeout_after_accept=True, find_error=True)
    r = rig.gw.submit(intent(), approved())
    assert r["state"] == "UNKNOWN_HALTED" and len(rig.broker.submit_calls) == 1


def test_EX5_repeat_reconciles_never_submit(rig):
    rig.gw.submit(intent(), approved())
    for _ in range(5):
        rig.gw.reconcile_now()
    assert len(rig.broker.submit_calls) == 1


# --------------------------------------------------------------------- EX-6 / EX-7
def test_EX6_truncated_history_is_unknown_state(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.fault["truncated"] = True
    assert [m.kind for m in rig.gw.reconcile_now()] == [MismatchClass.UNKNOWN_STATE] and rig.gw.halted()


def test_EX7_clock_skew_boundary(tmp_path):
    r = Rig(tmp_path)
    r.broker.skew = 5.0
    assert r.gw.submit(intent(), approved())["mismatches"] == []                 # exactly at the limit is allowed
    r2 = Rig(tmp_path / "x"); os.makedirs(tmp_path / "x", exist_ok=True)
    r2 = Rig(tmp_path / "x")
    r2.broker.skew = 5.01
    assert [m["kind"] for m in r2.gw.submit(intent(), approved())["mismatches"]] == ["UNKNOWN_STATE"]
    r3 = Rig(tmp_path / "y"); os.makedirs(tmp_path / "y", exist_ok=True)
    r3 = Rig(tmp_path / "y")
    r3.broker.skew = -6.0
    assert [m["kind"] for m in r3.gw.submit(intent(), approved())["mismatches"]] == ["UNKNOWN_STATE"]


# --------------------------------------------------------------------- EX-8 account guard
def test_EX8_account_not_on_allow_list_never_reaches_the_broker(tmp_path):
    r = Rig(tmp_path, account="SOMEONE-ELSE")
    with pytest.raises(AccountNotAllowed):
        r.gw.submit(intent(), approved())
    assert r.broker.submit_calls == [] and not (r.dir / "intent_log.jsonl").exists()


@pytest.mark.parametrize("acct", ["16000629657", "17000109575"])
def test_EX8_real_and_customer_accounts_are_hard_denied_even_if_listed(tmp_path, acct):
    r = Rig(tmp_path, allowed=(acct, DEMO), account=acct)
    with pytest.raises(AccountNotAllowed):
        r.gw.submit(intent(), approved())
    assert r.broker.submit_calls == []


def test_EX8_empty_allow_list_denies_everything(tmp_path):
    r = Rig(tmp_path, allowed=())
    with pytest.raises(AccountNotAllowed):
        r.gw.submit(intent(), approved())


def test_EX8_account_lookup_failure_fails_closed(tmp_path):
    r = Rig(tmp_path)
    r.broker.account_id = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    with pytest.raises(AccountNotAllowed):
        r.gw.submit(intent(), approved())


# --------------------------------------------------------------------- kill switch integration
def test_kill_switch_blocks_before_anything_is_written(tmp_path):
    r = Rig(tmp_path, guard=FakeGuard(tripped=True))
    with pytest.raises(KillSwitchTripped):
        r.gw.submit(intent(), approved())
    assert r.broker.submit_calls == [] and not (r.dir / "intent_log.jsonl").exists()


def test_works_with_the_real_guard_and_unreadable_kill_state(tmp_path):
    from bitdex_demo.killswitch import Guard, KillSwitchReader
    r = Rig(tmp_path, guard=Guard(KillSwitchReader(str(tmp_path / "no_ks"))))
    with pytest.raises(KillSwitchTripped):
        r.gw.submit(intent(), approved())


# --------------------------------------------------------------------- EX-9 costs
def test_EX9_commission_swap_slippage_recorded_once_per_trade(rig):
    rig.broker.slip = Decimal("0.0002")
    rig.gw.submit(intent(price=1.1), approved())
    rig.gw.reconcile_now(); rig.gw.reconcile_now()
    rows = [json.loads(x)["data"] for x in open(rig.dir / "cost_log.jsonl")]
    assert len(rows) == 1
    assert Decimal(rows[0]["slippage_price"]) == Decimal("0.0002") and rows[0]["commission"] == "0.35"


def test_EX9_sell_slippage_sign_is_worse_when_price_falls(rig):
    rig.broker.slip = Decimal("-0.0002")
    rig.gw.submit(intent(direction="SHORT", price=1.1), approved())
    row = json.loads(open(rig.dir / "cost_log.jsonl").read().splitlines()[0])["data"]
    assert Decimal(row["slippage_price"]) == Decimal("0.0002")


# --------------------------------------------------------------------- EX-10 / pure reconcile
def test_EX10_reconcile_cannot_send_orders():
    b = MockBroker()
    snap = take_snapshot(b, T0)
    reconcile([], {}, snap, CFG, T0)
    assert b.submit_calls == []
    import sys
    rc = sys.modules["bitdex_demo.execution.reconcile"]
    assert "submit_order" not in open(rc.__file__).read()


def test_EX10_disagreement_is_never_resolved_automatically(rig):
    rig.gw.submit(intent(), approved())
    rig.broker.inject_orphan("XAUUSD")
    for _ in range(3):
        rig.gw.reconcile_now()
    assert rig.gw.halted() and len(rig.broker.submit_calls) == 1 and "XAUUSD" in rig.broker.positions


def test_reconcile_pure_is_deterministic_and_unknown_on_bad_numbers():
    snap = Snapshot(True, T0, T0, True, (), (BrokerTrade("t1", "c1", "EURUSD", "BUY", "abc", "1.1"),), ())
    it = [{"coid": "c1", "instrument": "EURUSD", "side": "BUY", "size": "0.05", "expected_price": "1.1", "submitted_at": T0 - 100}]
    a = reconcile(it, {"EURUSD": ("BUY", Decimal("0.05"))}, snap, CFG, T0)
    b = reconcile(it, {"EURUSD": ("BUY", Decimal("0.05"))}, snap, CFG, T0)
    assert a == b and MismatchClass.WRONG_SIZE in {m.kind for m in a}


def test_position_size_and_side_disagreement_flagged():
    snap = Snapshot(True, T0, T0, True, (), (), (BrokerPosition("EURUSD", "SELL", "0.05"),))
    assert MismatchClass.WRONG_SIDE in {m.kind for m in reconcile([], {"EURUSD": ("BUY", Decimal("0.05"))}, snap, CFG, T0)}
    snap = Snapshot(True, T0, T0, True, (), (), (BrokerPosition("EURUSD", "BUY", "0.10"),))
    assert MismatchClass.WRONG_SIZE in {m.kind for m in reconcile([], {"EURUSD": ("BUY", Decimal("0.05"))}, snap, CFG, T0)}


# --------------------------------------------------------------------- RM-8 hand-off
def test_positions_agree_goes_false_when_stale_or_never_reconciled(rig):
    assert not rig.gw.positions_agree()                  # never reconciled
    rig.gw.submit(intent(), approved())
    assert rig.gw.positions_agree()
    rig.clock.t += 121
    assert not rig.gw.positions_agree()
    assert rig.gw.tick(60) == [] and rig.gw.positions_agree()


def test_risk_manager_rejects_when_execution_disagrees(tmp_path):
    from bitdex_demo.risk import AccountState
    from bitdex_demo.risk.engine import evaluate
    from bitdex_demo.risk.config import parse_config
    cfgd = {"strategies": ["engine_a"], "instruments": {"EURUSD": {"group": "g", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01}},
            "risk_per_trade_usd": 50, "portfolio_cap_usd": 500, "group_caps_usd": {"g": 500}, "daily_loss_limit_r": 6,
            "drawdown_halt_r": 40, "price_staleness_s": 30}
    cfg = parse_config(json.dumps(cfgd).encode())
    r = Rig(tmp_path)
    r.gw.submit(intent(), approved())
    r.broker.inject_orphan("XAUUSD")
    r.gw.reconcile_now()
    day = "2027-01-15"
    from datetime import datetime, timezone
    day = datetime.fromtimestamp(T0, timezone.utc).strftime("%Y-%m-%d")
    st = AccountState(True, day, 0.0, 0.0, r.gw.positions_agree())
    d = evaluate(cfg, st, intent("EURUSD"), T0, False, True)
    assert d.reason is Reason.POSITION_STATE_DISAGREES


# --------------------------------------------------------------------- EX-11 redaction
def test_EX11_redact_scrubs_keys_and_values():
    o = redact({"api_key": "x", "note": "Bearer abcdefghijkl1234", "h": "a" * 64, "ok": "EURUSD", "n": 5,
                "nested": {"password": "p", "m": "secret=hunter2hunter2"}, "l": ["token: abc123abc123"]})
    s = json.dumps(o)
    assert "a" * 33 not in json.dumps(redact({"h": "id=" + "a" * 33}))      # 32-39 char hex is caught by the hex rule alone
    for bad in ("hunter2", "abcdefghijkl1234", "a" * 64, "abc123abc123", '"x"'):
        assert bad not in s
    assert o["ok"] == "EURUSD" and o["n"] == 5


def test_EX11_secrets_in_intent_fields_and_broker_errors_never_reach_logs(tmp_path):
    r = Rig(tmp_path)
    r.gw._w(r.gw._wal, "NOTE", {"password": "hunter2", "text": "Bearer ABCDEFGHIJKLMNOPQRSTUV"})
    r.broker.fault["history_error"] = True
    r.gw.reconcile_now()
    blob = "".join(open(p).read() for p in (r.dir / "intent_log.jsonl", r.alerts))
    assert "hunter2" not in blob and "ABCDEFGHIJKLMNOPQRSTUV" not in blob and "SUPERSECRETVALUE" not in blob


# --------------------------------------------------------------------- EX-12 / hygiene
def test_EX12_package_never_touches_the_trader_api_adapter_or_network():
    import bitdex_demo.execution as pkg
    root = os.path.dirname(pkg.__file__)
    banned = {"socket", "http", "urllib", "requests", "ssl", "smtplib", "ftplib", "subprocess", "ctypes", "sqlite3", "asyncio", "websockets", "httpx"}
    for fn in os.listdir(root):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(root, fn)).read()
        low = src.lower()
        assert "trader_api_adapter" not in low.replace("trader_api_adapter.py` is not", "") or fn == "__init__.py"
        assert "REAL_TRADING_PERMANENTLY_LOCKED" not in src
        for node in ast.walk(ast.parse(src)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                   ([node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            for m in mods:
                top = m.split(".")[0]
                assert top in set(__import__("sys").stdlib_module_names) | {"bitdex_demo"} and top not in banned, (fn, m)
                assert top != "app"


def test_only_the_gateway_calls_submit_order():
    import bitdex_demo.execution as pkg
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if fn.endswith(".py"):
            n = open(os.path.join(root, fn)).read().count(".submit_order(")
            assert (fn == "gateway.py" and n == 1) or n == 0 or fn == "mock.py", (fn, n)
