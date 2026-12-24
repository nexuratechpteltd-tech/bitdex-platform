"""The demo cycle end to end with the real strategy, risk manager, gateway, kill switch and journal, against the mock broker."""
import ast
import json
import os
import sys

import pytest

from bitdex_demo.execution import MockBroker, OrderRefused
from bitdex_demo.journal import TradeJournal
from bitdex_demo.risk import RiskManager
from bitdex_demo.runner import DemoRunner
from bitdex_demo.shadow.engine_a import EngineAStrategy
from bitdex_demo.shadow.types import Bar
from tests_demo.integration.test_wiring import T0, Wiring
from tests_demo.risk.test_risk import write_cfg

DAY = 86400.0
GROUPS = {"EURUSD": "usd_quoted_fx", "GBPUSD": "usd_quoted_fx"}


def rising(inst, n, base=1.0, step=0.001):
    out = []
    for i in range(n):
        c = base + step * i
        t = T0 - (n - i) * DAY
        out.append(Bar(inst, t, DAY, c - 0.0003, c + 0.0005, c - 0.0005, c, c - 0.0003 + 0.0001))
    return out


def drop_bar(inst, last):
    return Bar(inst, last.t + DAY, DAY, last.c, last.c + 0.0005, last.c - 0.08, last.c - 0.07, last.c + 0.0001)


@pytest.fixture
def r(tmp_path):
    w = Wiring(tmp_path)
    w.rm = RiskManager(write_cfg(tmp_path, name="risk_runner.json"), str(tmp_path / "risklog_runner"), w.reader, str(w.dd_flag),
                       clock=w.ec)                                   # the risk manager follows the same clock as the bars
    j = TradeJournal(str(tmp_path / "journal.jsonl"))
    run = DemoRunner(EngineAStrategy(), w.rm, w.gw, j, GROUPS, str(tmp_path / "runner_state.json"), str(w.dd_flag), clock=w.ec)
    run.w = w
    return w, j, run


def step(run, *bars):
    """Moves the shared clock to the close of the newest bar, then runs one cycle."""
    run.w.ec.t = max(b.t_close for b in bars)
    return run.cycle(list(bars))


def feed(run, inst, n_warm=120, n_total=121, **kw):
    bars = rising(inst, n_total, **kw)
    assert run.warm(bars[:n_warm]) == 0
    return bars


def test_warm_never_trades_and_counts_skipped_bars(r):
    w, j, run = r
    bars = rising("EURUSD", 130)
    bad = Bar("EURUSD", 5.0, DAY, 2.0, 1.0, 1.5, 1.8, 2.1)             # high below low: invalid
    assert run.warm(bars + [bad]) == 1
    assert w.broker.submit_calls == [] and not os.path.exists(j._p)


def test_breakout_enters_long_with_stop_and_journals_it(r):
    w, j, run = r
    bars = feed(run, "EURUSD")
    rep = step(run, bars[120])
    assert rep["status"] == "OK" and [a["action"] for a in rep["actions"]] == ["SUBMIT"]
    coid, inst, side, size = w.broker.submit_calls[0]
    exp = w.gw.live_orders()[0]["expected_price"]
    assert inst == "EURUSD" and side == "BUY" and float(size) > 0
    assert float(w.broker.stop_prices[coid]) < float(exp)                # stop below a long entry, sent with the order
    t = j.trades()[0]
    assert t.coid == coid and t.side == "BUY" and not t.closed
    assert ("price_source", "price is the signal-bar close, not a broker fill") in t.notes
    assert float(t.stop_price) == pytest.approx(float(w.broker.stop_prices[coid]))


def test_no_second_entry_while_a_position_is_open(r):
    w, j, run = r
    bars = rising("EURUSD", 125)
    run.warm(bars[:120])
    step(run, bars[120])
    for b in bars[121:]:
        rep = step(run, b)
        assert rep["actions"] == []
    assert len(w.broker.submit_calls) == 1


def test_channel_break_closes_through_the_gateway_and_journals_the_exit(r):
    w, j, run = r
    bars = rising("EURUSD", 124)
    run.warm(bars[:120])
    for b in bars[120:]:
        step(run, b)
    nb = drop_bar("EURUSD", bars[-1])
    rep = step(run, nb)
    assert [a["action"] for a in rep["actions"]] == ["CLOSE"] and rep["actions"][0]["state"] == "CLOSED"
    assert w.broker.positions == {} and len(w.broker.close_calls) == 1
    t = j.trades()[0]
    assert t.closed and t.exit_reason == "CH_EXIT" and float(t.net_r) < 0 and float(t.exit_price) == pytest.approx(nb.c)


def test_future_duplicate_and_invalid_bars_are_rejected_and_not_traded(r):
    w, j, run = r
    bars = feed(run, "EURUSD")
    fut = Bar("EURUSD", T0, DAY, 1.2, 1.21, 1.19, 1.2, 1.2001)           # closes a day after "now"
    dup = bars[119]
    bad = Bar("EURUSD", T0 - DAY, DAY, 1.2, 1.1, 1.3, 1.2, 1.2001)
    rep = run.cycle([fut, dup, bad])
    assert sorted(x["why"] for x in rep["rejected_bars"]) == ["DUPLICATE_OR_OUT_OF_ORDER", "FUTURE_BAR", "INVALID_BAR"]
    assert w.broker.submit_calls == []


def test_a_halted_gateway_does_nothing(r):
    w, j, run = r
    bars = feed(run, "EURUSD")
    w.broker.inject_orphan("XAUUSD")
    w.gw.reconcile_now()
    assert w.gw.halted()
    rep = step(run, bars[120])
    assert rep["status"] == "HALTED" and w.broker.submit_calls == []


def test_a_tripped_kill_switch_rejects_the_entry_and_sends_nothing(r):
    w, j, run = r
    bars = feed(run, "EURUSD")
    w.dd_flag.write_text("")
    w.watcher.run_once()
    rep = step(run, bars[120])
    assert rep["actions"][0]["action"] == "REJECTED" and rep["actions"][0]["reason"] == "KILL_SWITCH_TRIPPED"
    assert w.broker.submit_calls == []


def test_a_broken_journal_makes_the_account_state_unknown_and_blocks_entries(r):
    w, j, run = r
    bars = feed(run, "EURUSD")
    open(j._p, "w").write('{"not":"a chain"}\n')
    rep = step(run, bars[120])
    assert rep["actions"][0]["reason"] == "ACCOUNT_STATE_UNKNOWN" and w.broker.submit_calls == []


def test_two_instruments_signalling_together_are_both_decided_in_one_batch(r):
    w, j, run = r
    e, g = rising("EURUSD", 121), rising("GBPUSD", 121)
    run.warm(e[:120] + g[:120])
    rep = step(run, e[120], g[120])
    assert sorted(a["instrument"] for a in rep["actions"]) == ["EURUSD", "GBPUSD"] and all(a["action"] == "SUBMIT" for a in rep["actions"])
    assert len(j.trades()) == 2


def test_a_broker_port_that_refuses_the_order_is_reported_and_nothing_is_journaled_or_halted(tmp_path):
    class Refusing(MockBroker):
        def preflight(self, *a):
            raise OrderRefused("size off the lot step")
    w = Wiring(tmp_path)
    from bitdex_demo.execution import ExecutionGateway
    from bitdex_demo.killswitch import FileAlerter
    from tests_demo.integration.test_wiring import DEMO, RCFG
    b = Refusing(DEMO, clock=w.ec)
    gw = ExecutionGateway(b, str(tmp_path / "exec3"), w.guard, (DEMO,), RCFG, str(w.mm_flag), FileAlerter(str(tmp_path / "a3.jsonl")), clock=w.ec)
    j = TradeJournal(str(tmp_path / "j3.jsonl"))
    run = DemoRunner(EngineAStrategy(), w.rm, gw, j, GROUPS, str(tmp_path / "s3.json"), str(w.dd_flag), clock=w.ec)
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    rep = run.cycle([bars[120]])
    assert rep["actions"][0]["action"] == "REFUSED" and not gw.halted() and not os.path.exists(j._p)


def test_a_close_with_an_unknown_outcome_stops_the_cycle_and_writes_no_exit(r):
    w, j, run = r
    bars = rising("EURUSD", 124)
    run.warm(bars[:120])
    for b in bars[120:]:
        step(run, b)
    nb = drop_bar("EURUSD", bars[-1])
    w.broker.fault["close_timeout"] = True
    rep = step(run, nb)
    assert rep["status"].startswith("STOPPED_ON_CLOSE_") and w.gw.halted()
    assert not j.trades()[0].closed and len(w.broker.close_calls) == 1


def test_unrealised_loss_counts_in_the_day_pnl_the_risk_manager_sees(r):
    w, j, run = r
    bars = rising("EURUSD", 122)
    run.warm(bars[:120])
    step(run, bars[120])
    live = w.gw.live_orders()
    entry = float(live[0]["expected_price"])
    st = run._account_state(bars[120].t_close, live, {"EURUSD": entry - 0.5 * abs(entry - float(live[0]["stop_price"]))})
    assert st.known and st.day_pnl_r == pytest.approx(-0.5, abs=1e-6)


def test_runner_state_survives_a_restart(r, tmp_path):
    w, j, run = r
    bars = feed(run, "EURUSD")
    step(run, bars[120])
    saved = json.load(open(str(tmp_path / "runner_state.json")))
    again = DemoRunner(EngineAStrategy(), w.rm, w.gw, j, GROUPS, str(tmp_path / "runner_state.json"), str(w.dd_flag), clock=w.ec)
    assert again._st == saved and saved["day"]


def test_runner_package_is_stdlib_only_with_no_network_modules():
    import bitdex_demo.runner as pkg
    banned = {"socket", "http", "urllib", "requests", "ssl", "subprocess", "ctypes", "sqlite3", "asyncio", "httpx"}
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if fn.endswith(".py"):
            for node in ast.walk(ast.parse(open(os.path.join(root, fn)).read())):
                mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                       ([node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
                for m in mods:
                    assert m.split(".")[0] in set(sys.stdlib_module_names) and m.split(".")[0] not in banned


# ---- extra cases found by mutation testing -------------------------------------------------------------------
def falling(inst, n, base=1.2, step=0.001):
    out = []
    for i in range(n):
        c = base - step * i
        t = T0 - (n - i) * DAY
        out.append(Bar(inst, t, DAY, c + 0.0003, c + 0.0005, c - 0.0005, c, c + 0.0003 + 0.0001))
    return out


class Stub:
    """A strategy that returns whatever the test says, to probe the runner's own guards."""
    def __init__(self, act):
        self.act = act

    def on_bar(self, view, pos):
        return self.act


def test_short_entry_journals_side_sell_with_a_stop_above_and_marks_losses_when_price_rises(r):
    w, j, run = r
    bars = falling("EURUSD", 121)
    run.warm(bars[:120])
    rep = step(run, bars[120])
    assert [a["action"] for a in rep["actions"]] == ["SUBMIT"]
    t = j.trades()[0]
    assert t.side == "SELL" and float(t.stop_price) > float(t.entry_price)
    live = w.gw.live_orders()
    st = run._account_state(bars[120].t_close, live, {"EURUSD": float(t.entry_price) + 0.5 * (float(t.stop_price) - float(t.entry_price))})
    assert st.day_pnl_r == pytest.approx(-0.5, abs=1e-6)               # price up against a short is a loss


def test_peak_and_day_start_drive_drawdown_and_day_pnl(r):
    w, j, run = r
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    step(run, bars[120])
    live = w.gw.live_orders()
    e, sd = float(live[0]["expected_price"]), abs(float(live[0]["expected_price"]) - float(live[0]["stop_price"]))
    nxt = bars[120].t_close + DAY                                           # a new UTC day: the day starts at the first call
    up = run._account_state(nxt, live, {"EURUSD": e + 1.0 * sd})            # +1R open profit: day P&L starts from here
    assert up.day_pnl_r == pytest.approx(0.0, abs=1e-9) and up.drawdown_r == pytest.approx(0.0, abs=1e-9)
    down = run._account_state(nxt, live, {"EURUSD": e + 0.5 * sd})          # +0.5R: peak was +1R
    assert down.day_pnl_r == pytest.approx(-0.5, abs=1e-6) and down.drawdown_r == pytest.approx(0.5, abs=1e-6)


def test_two_live_orders_on_one_instrument_are_skipped_not_traded(r):
    w, j, run = r
    bars = rising("EURUSD", 122)
    run.warm(bars[:120])
    step(run, bars[120])
    w.gw.submit(__import__("tests_demo.integration.test_wiring", fromlist=["gw_intent"]).gw_intent(),
                __import__("tests_demo.integration.test_wiring", fromlist=["approved"]).approved())
    assert len(w.gw.live_orders()) == 2
    n = len(w.broker.submit_calls)
    rep = step(run, bars[121])
    assert rep["actions"] == [{"instrument": "EURUSD", "action": "SKIPPED_AMBIGUOUS_POSITION"}]
    assert len(w.broker.submit_calls) == n and w.broker.close_calls == []


def test_an_enter_signal_while_a_position_is_open_is_ignored(r):
    from bitdex_demo.shadow.types import Enter
    w, j, run = r
    bars = rising("EURUSD", 122)
    run.warm(bars[:120])
    step(run, bars[120])
    run._s = Stub(Enter("LONG", 0.004, 0.0016))
    rep = step(run, bars[121])
    assert rep["actions"] == [] and len(w.broker.submit_calls) == 1


def test_an_exit_signal_with_no_position_is_ignored(r):
    from bitdex_demo.shadow.types import Exit
    w, j, run = r
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    run._s = Stub(Exit("CH_EXIT", 0.0016))
    rep = step(run, bars[120])
    assert rep["actions"] == [] and w.broker.close_calls == []


def test_an_invalid_enter_signal_is_reported_and_not_traded(r):
    from bitdex_demo.shadow.types import Enter
    w, j, run = r
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    run._s = Stub(Enter("LONG", 0.0, 0.0016))
    rep = step(run, bars[120])
    assert rep["actions"] == [{"instrument": "EURUSD", "action": "ENTER_INVALID"}] and w.broker.submit_calls == []


def test_a_fill_mismatch_at_submit_still_journals_the_live_order_then_stops(r):
    w, j, run = r
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    w.broker.fault["wrong_size"] = True
    rep = step(run, bars[120])
    assert rep["status"] == "STOPPED_ON_SUBMIT_SUBMITTED" and w.gw.halted()
    assert len(j.trades()) == 1


def test_an_unknown_submit_halts_the_cycle_and_journals_nothing(r):
    w, j, run = r
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    w.broker.fault["timeout_lost"] = True
    rep = step(run, bars[120])
    assert rep["status"] == "STOPPED_ON_SUBMIT_UNKNOWN_HALTED" and not os.path.exists(j._p)


def test_stale_execution_truth_blocks_the_entry(tmp_path):
    from bitdex_demo.execution import ExecutionGateway
    from bitdex_demo.killswitch import FileAlerter
    from tests_demo.integration.test_wiring import DEMO, RCFG
    w = Wiring(tmp_path)
    w.rm = RiskManager(write_cfg(tmp_path, name="risk_r2.json"), str(tmp_path / "rl2"), w.reader, str(w.dd_flag), clock=w.ec)
    gw = ExecutionGateway(w.broker, str(tmp_path / "exec4"), w.guard, (DEMO,), RCFG, str(w.mm_flag),
                          FileAlerter(str(tmp_path / "a4.jsonl")), clock=w.ec, max_reconcile_age_s=-1.0)   # truth is always "too old"
    j = TradeJournal(str(tmp_path / "j4.jsonl"))
    run = DemoRunner(EngineAStrategy(), w.rm, gw, j, GROUPS, str(tmp_path / "s4.json"), str(w.dd_flag), clock=w.ec)
    run.w = w
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    rep = step(run, bars[120])
    assert rep["actions"][0]["reason"] == "POSITION_STATE_DISAGREES" and w.broker.submit_calls == []


def test_a_latched_drawdown_flag_reaches_the_risk_manager_state(r):
    w, j, run = r
    seen = {}
    real = w.rm.decide_batch

    def spy(intents, state):
        seen["flag"], seen["positions"] = state.halt_flag_present, state.positions
        return real(intents, state)
    w.rm.decide_batch = spy
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    w.dd_flag.write_text("")
    step(run, bars[120])
    assert seen["flag"] is True


def test_a_position_closed_in_this_cycle_is_not_counted_in_the_entry_state(r):
    w, j, run = r
    e, g = rising("EURUSD", 124), rising("GBPUSD", 125)
    run.warm(e[:120] + g[:121])
    for b in e[120:]:
        step(run, b)
    seen = {}
    real = w.rm.decide_batch

    def spy(intents, state):
        seen["inst"] = [p.instrument for p in state.positions]
        return real(intents, state)
    w.rm.decide_batch = spy
    drop = drop_bar("EURUSD", e[-1])
    gbars = rising("GBPUSD", 125)
    # GBPUSD has history up to bar 120 only; give it bars up to the same day as the EURUSD drop, then both arrive together
    run._bars["GBPUSD"] = [b for b in gbars if b.t < drop.t - DAY]
    gnew = Bar("GBPUSD", drop.t, DAY, 1.13, 1.1335, 1.1295, 1.133, 1.1301)
    step(run, drop, gnew)
    assert "EURUSD" not in seen.get("inst", ["EURUSD"])


def test_exit_adds_its_own_price_source_note(r):
    w, j, run = r
    bars = rising("EURUSD", 124)
    run.warm(bars[:120])
    for b in bars[120:]:
        step(run, b)
    step(run, drop_bar("EURUSD", bars[-1]))
    t = j.trades()[0]
    assert [n for n in t.notes if n[0] == "price_source"].__len__() == 2


def test_bars_given_out_of_order_in_one_cycle_are_sorted_not_rejected(r):
    w, j, run = r
    bars = rising("EURUSD", 122)
    run.warm(bars[:120])
    run.w.ec.t = bars[121].t_close
    rep = run.cycle([bars[121], bars[120]])
    assert rep["rejected_bars"] == []


def test_a_tripped_kill_switch_blocks_the_strategy_close_and_leaves_the_position_for_a_human(r):
    w, j, run = r
    bars = rising("EURUSD", 124)
    run.warm(bars[:120])
    for b in bars[120:]:
        step(run, b)
    w.dd_flag.write_text("")
    w.watcher.run_once()
    rep = step(run, drop_bar("EURUSD", bars[-1]))
    assert rep["status"] == "STOPPED_CLOSE_BLOCKED" and rep["actions"][-1]["action"] == "CLOSE_BLOCKED"
    assert w.broker.close_calls == [] and not j.trades()[0].closed


def test_a_halt_flag_stays_in_force_even_when_the_broker_view_is_clean_again(r):
    w, j, run = r
    bars = rising("EURUSD", 124)
    run.warm(bars[:120])
    for b in bars[120:]:
        step(run, b)
    w.broker.inject_orphan("XAUUSD")
    w.gw.reconcile_now()
    assert w.gw.halted()
    w.broker.remove_position("XAUUSD")                     # the broker view is clean again, but only a human clears the flag
    rep = step(run, drop_bar("EURUSD", bars[-1]))
    assert rep["status"] == "HALTED" and w.broker.close_calls == []


def test_a_trip_between_the_risk_decision_and_the_order_stops_the_cycle_without_an_exception(r):
    w, j, run = r
    real = w.rm.decide_batch

    def trip_after_deciding(intents, state):
        out = real(intents, state)
        w.dd_flag.write_text("")
        w.watcher.run_once()                                # the switch trips after the approval
        return out
    w.rm.decide_batch = trip_after_deciding
    bars = rising("EURUSD", 121)
    run.warm(bars[:120])
    rep = step(run, bars[120])
    assert rep["status"] == "HALTED" and w.broker.submit_calls == []
