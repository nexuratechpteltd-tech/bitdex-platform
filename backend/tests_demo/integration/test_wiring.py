"""End-to-end wiring between modules (KS-3, KS-6, RM-7, EX-4, EX-2): the real risk manager, real execution gateway and
real kill switch, wired the way production will be. Offline, temp dirs only, mock broker."""
import json
import os
from decimal import Decimal

import pytest

from bitdex_demo.execution import ExecutionGateway, Halted, MockBroker, ReconcileConfig
from bitdex_demo.killswitch import (FileAlerter, Guard, KillSwitchOwner, KillSwitchReader, KillSwitchTripped,
                                    TriggerConfig, TriggerEvaluator, Watcher, make_reset_ticket)
from bitdex_demo.risk import Decision, Intent, Reason, RiskManager
from tests_demo.risk.test_risk import CFG, NOW, intent as risk_intent, state as risk_state, write_cfg

SECRET = b"unit-test-secret-not-a-real-one-0123456789"
T0 = 1_800_000_000.0
DEMO = "DEMO-0001"
RCFG = ReconcileConfig(price_tolerance_frac=Decimal("0.001"), fill_grace_s=10.0)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Wiring:
    def __init__(self, tmp_path):
        self.kc = Clock(1_000_000.0)                         # kill switch clock
        self.owner = KillSwitchOwner(str(tmp_path / "ks"), clock=self.kc, secret=SECRET)
        self.owner.start()
        st = self.owner.status()
        self.owner.request_reset(make_reset_ticket(SECRET, st["seq"], st["log_head"], "wiring test", now=self.kc()))
        self.reader = KillSwitchReader(str(tmp_path / "ks"), clock=self.kc, max_heartbeat_age=30.0)
        self.guard = Guard(self.reader)
        self.dd_flag = tmp_path / "drawdown_halt.flag"
        self.mm_flag = tmp_path / "exec_mismatch.flag"
        self.stop_flag = tmp_path / "manual_stop.flag"
        lock = tmp_path / "lock_src.py"; lock.write_text("REAL_TRADING_PERMANENTLY_LOCKED = True\n")
        el = tmp_path / "experiment_lock.json"; el.write_text(json.dumps({"authorized": False}))
        tcfg = TriggerConfig(lock_source_path=str(lock), experiment_lock_path=str(el),
                             holdout_token_path=str(tmp_path / "HOLDOUT_APPROVED.token"),
                             manual_stop_path=str(self.stop_flag), drawdown_halt_flag_path=str(self.dd_flag),
                             exec_mismatch_flag_path=str(self.mm_flag))
        self.watcher = Watcher(self.owner, TriggerEvaluator(tcfg, self.kc))
        # the risk manager and the gateway write the SAME flag paths the watcher reads
        self.rm = RiskManager(write_cfg(tmp_path), str(tmp_path / "risklog"), self.reader, str(self.dd_flag),
                              clock=lambda: NOW)
        self.ec = Clock(T0)
        self.broker = MockBroker(DEMO, clock=self.ec)
        self.gw = ExecutionGateway(self.broker, str(tmp_path / "exec"), self.guard, (DEMO,), RCFG, str(self.mm_flag),
                                   FileAlerter(str(tmp_path / "alerts.jsonl")), clock=self.ec)


@pytest.fixture
def w(tmp_path):
    return Wiring(tmp_path)


def gw_intent():
    return Intent("engine_a", "EURUSD", "LONG", T0, 1.1, T0, 0.01)


def approved():
    return Decision(True, Reason.APPROVED, "0.05", "50")


def test_clean_cycle_trips_nothing_and_keeps_the_heartbeat_fresh(w):
    assert w.watcher.run_once() == []
    w.kc.t += 20
    assert w.watcher.run_once() == []
    assert not w.reader.verdict().tripped and w.guard.permit("ENTRY").allowed


def test_RM7_drawdown_halt_flows_into_the_kill_switch_and_blocks_everything(w):
    d = w.rm.decide(risk_intent(), risk_state(drawdown_r=41.0))
    assert not d.approve and d.reason == Reason.DRAWDOWN_HALT and w.dd_flag.exists()
    assert not w.reader.verdict().tripped                   # not tripped until the watcher cycle runs
    assert w.watcher.run_once() == ["DRAWDOWN_HALT"]
    assert w.reader.verdict().tripped
    assert not w.guard.permit("ENTRY").allowed and not w.guard.permit("ORDER_SUBMIT").allowed
    d2 = w.rm.decide(risk_intent(), risk_state())          # healthy account state, but the switch is tripped
    assert not d2.approve and d2.reason == Reason.KILL_SWITCH_TRIPPED
    with pytest.raises(KillSwitchTripped):
        w.gw.submit(gw_intent(), approved())
    assert w.broker.submit_calls == []


def test_EX4_execution_mismatch_flows_into_the_kill_switch(w):
    w.gw.submit(gw_intent(), approved())
    calls = len(w.broker.submit_calls)
    w.broker.inject_orphan("XAUUSD")
    w.gw.reconcile_now()
    assert w.gw.halted() and w.mm_flag.exists()
    assert w.watcher.run_once() == ["EXECUTION_MISMATCH"]
    assert w.reader.verdict().tripped and not w.guard.permit("ORDER_SUBMIT").allowed
    with pytest.raises((Halted, KillSwitchTripped)):
        w.gw.submit(gw_intent(), approved())
    assert len(w.broker.submit_calls) == calls              # no corrective order and no new order


def test_manual_stop_file_trips_the_switch(w):
    w.stop_flag.write_text("")
    assert w.watcher.run_once() == ["MANUAL_STOP"]
    assert w.reader.verdict().tripped


def test_a_trip_blocks_orders_but_never_closes_positions_by_itself(w):
    w.gw.submit(gw_intent(), approved())
    w.dd_flag.write_text("")
    w.watcher.run_once()
    d = w.guard.permit("CLOSE")
    assert not d.allowed and d.human_decision_required
    assert len(w.broker.submit_calls) == 1                 # nothing was sent by the trip


def test_EX2_the_reconcile_timer_runs_when_due_and_not_before(w):
    w.gw.submit(gw_intent(), approved())                   # reconciles after the action
    n = len([e for e in open(str(w.gw._wal)) if '"RECONCILE"' in e])
    w.ec.t += 30
    assert w.gw.tick(60) == []                              # not due
    assert len([e for e in open(str(w.gw._wal)) if '"RECONCILE"' in e]) == n
    w.ec.t += 31
    w.gw.tick(60)                                           # due
    assert len([e for e in open(str(w.gw._wal)) if '"RECONCILE"' in e]) == n + 1


def test_EX2_a_mismatch_found_by_the_timer_halts_and_reaches_the_kill_switch(w):
    w.gw.submit(gw_intent(), approved())
    w.broker.inject_orphan("BTCUSD")
    w.ec.t += 61
    w.gw.tick(60)
    assert w.gw.halted()
    assert w.watcher.run_once() == ["EXECUTION_MISMATCH"]
