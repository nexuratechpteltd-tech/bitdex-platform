"""Offline tests for the shadow replay harness (plan v2 SH-1..SH-10, F-S1..F-S8, T-S1..T-S9). stdlib + pytest.
T-S2 (replay of the 122 Engine A development trades) and T-S10 (broker order history after a live run) are NOT
covered here: they need the Engine A code and data, or a live run, and are out of scope for this package."""
import ast, copy, errno, json, os
from types import SimpleNamespace

import pytest

import bitdex_demo.shadow as shadow
from bitdex_demo.risk import RiskManager, declog
from bitdex_demo.shadow import (Bar, Enter, Exit, Shadow, SimClock, ClosedView, LookAheadError, HOLDOUT_START,
                                scan_source, scan_package_dir, drift_report, can_read_result, calendars)
import bitdex_demo.shadow.engine as eng

DAY = 86400.0
T0 = 1672617600.0          # Monday 2023-01-02T00:00:00Z
CFG = {
    "strategies": ["engine_a"],
    "instruments": {
        "EURUSD": {"group": "usd_quoted_fx", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01},
        "GBPUSD": {"group": "usd_quoted_fx", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01},
    },
    "risk_per_trade_usd": 50, "portfolio_cap_usd": 150,
    "group_caps_usd": {"usd_quoted_fx": 100},
    "daily_loss_limit_r": 6, "drawdown_halt_r": 40, "price_staleness_s": 30,
}


class Kill:
    def __init__(self, tripped=False):
        self.tripped, self.after = tripped, None
        self.calls = 0

    def verdict(self):
        self.calls += 1
        if self.after is not None and self.calls > self.after:
            self.tripped = True
        return SimpleNamespace(tripped=self.tripped, reasons=())


class Breakout:
    """Enter long on a close above the prior 3 highs; exit on a close below the prior 2 lows."""
    def on_bar(self, view, pos):
        n = len(view)
        if n < 4:
            return None
        if pos is None:
            if view[-1].c > max(b.h for b in view[-4:-1]):
                return Enter("LONG", 0.0100, 0.0050)
            return None
        if view[-1].c < min(b.l for b in view[-3:-1]):
            return Exit()
        return None


def mkbars(inst, closes, t0=T0, step=DAY, start=1.10):
    out, prev = [], start
    for i, c in enumerate(closes):
        o = prev
        out.append(Bar(inst, t0 + i * step, DAY, o, max(o, c) + 0.001, min(o, c) - 0.001, c, o + 0.0001))
        prev = c
    return out


FLAT4 = [1.10] * 4
ENTRY_STOP = FLAT4 + [1.12, 1.13, 1.14, 1.15, 1.10, 1.10]     # entry signal at idx4, stopped out at idx8
ENTRY_EXIT = FLAT4 + [1.12, 1.13, 1.14, 1.15, 1.125, 1.125]   # strategy exit at idx8 (close below prior 2 lows)


def setup(tmp_path, cfg=None, kill=None, strat=None, name="run", token=None, cal=calendars.continuous_daily):
    d = tmp_path / name
    d.mkdir(exist_ok=True)
    cp = d / "risk_config.json"
    cp.write_text(json.dumps(cfg or CFG)); os.chmod(cp, 0o640)
    sf = d / "strategy.py"
    sf.write_text("# strategy source for hashing\n")
    clock = SimClock()
    k = kill or Kill()
    rm = RiskManager(str(cp), str(d / "risk"), k, str(d / "halt.flag"), clock=clock)
    sh = Shadow(rm, k, str(d / "shadow"), strat or Breakout(), "engine_a", str(sf), clock, token_path=token, calendar=cal)
    return sh, rm, k, d


def rows(sh):
    return [json.loads(x) for x in open(sh.log).read().split("\n") if x]


def cycles(sh):
    return [r["data"] for r in rows(sh) if r["kind"] == "cycle"]


# ---------------------------------------------------------------- SH-1 / T-S1 / F-S6
def test_TS1_package_has_no_order_or_network_imports():
    import bitdex_demo.shadow as pkg
    assert scan_package_dir(os.path.dirname(pkg.__file__)) == []


@pytest.mark.parametrize("src", [
    "from bitdex_demo.execution import ExecutionGateway\n",
    "import bitdex_demo.execution.gateway\n",
    "from .. import execution\n",
    "import socket\n", "import requests\n", "import urllib.request\n", "import subprocess\n",
    "import trader_api_adapter\n", "from app.services import x\n",
    "def f(b):\n    b.place_order('x')\n",
    "def f(b):\n    order_send(b)\n",
    "def f(b):\n    eval('1')\n",
])
def test_FS6_strategy_with_an_order_path_fails_the_scan(src):
    assert scan_source(src, "strat.py") != []


def test_scan_accepts_a_plain_strategy():
    assert scan_source("import math\nfrom dataclasses import dataclass\n\ndef f(x):\n    return math.sqrt(x)\n") == []


def test_scan_reports_unparseable_source():
    assert scan_source("def (:\n") != []


# ---------------------------------------------------------------- SH-2 closed bars only / T-S3
def test_closed_view_holds_no_future_bar():
    bars = mkbars("EURUSD", [1.1] * 6)
    v = ClosedView(bars, 3)
    assert len(v) == 3 and v[-1] is bars[2] and len(v[:]) == 3
    for bad in (lambda: v[3], lambda: v[5], lambda: v[-4], lambda: v[0:4], lambda: v[4:]):
        with pytest.raises(LookAheadError):
            bad()
    assert all(b is not bars[3] for b in v)


def test_closed_view_is_read_only():
    v = ClosedView(mkbars("EURUSD", [1.1] * 3), 2)
    with pytest.raises(AttributeError):
        v.x = 1


def test_TS3_strategy_that_peeks_ahead_halts_the_run_and_is_logged(tmp_path):
    class Peek:
        def on_bar(self, view, pos):
            return Enter("LONG", 0.01, 0.005) if view[len(view)].c > 0 else None
    sh, rm, k, d = setup(tmp_path, strat=Peek())
    st = sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 6)})
    assert st.startswith("HALTED:LOOKAHEAD")
    assert [r["data"]["reason"] for r in rows(sh) if r["kind"] == "halt"] == ["LOOKAHEAD"]
    assert not cycles(sh)


def test_unclosed_bar_is_rejected_and_logged(tmp_path):
    sh, *_ = setup(tmp_path)
    b = mkbars("EURUSD", [1.1])[0]
    b = Bar(b.instrument, b.t, b.dt, b.o, b.h, b.l, b.c, b.ask_o, closed=False)
    rec = sh.step([b])
    assert rec["events"][0]["event"] == "BAR_NOT_CLOSED" and not cycles(sh)


@pytest.mark.parametrize("mut", [dict(c=float("nan")), dict(h=1.0), dict(l=2.0), dict(o=-1.0), dict(ask_o=1.0, o=1.1)])
def test_invalid_bars_are_rejected(tmp_path, mut):
    sh, *_ = setup(tmp_path)
    b = mkbars("EURUSD", [1.1])[0]
    d = dict(b.__dict__); d.update(mut)
    rec = sh.step([Bar(**d)])
    assert rec["events"][0]["event"] == "BAR_INVALID"


# ---------------------------------------------------------------- fills, stops, exits (SH-2)
def test_entry_fill_uses_next_bar_ask_plus_slippage_and_stop_exit_matches_by_hand(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", ENTRY_STOP)
    assert sh.replay({"EURUSD": bars}) == "DONE"
    cs = cycles(sh)
    enter = [f for c in cs for f in c["fills"] if f["kind"] == "ENTER"]
    assert len(enter) == 1
    assert enter[0]["t"] == bars[5].t                                  # fills on the bar AFTER the signal bar
    assert enter[0]["price"] == pytest.approx(bars[5].ask_o + 0.02 * 0.005)
    stop = [f for c in cs for f in c["fills"] if f["kind"] == "STOP"][0]
    entry_px = enter[0]["price"]
    assert stop["price"] == pytest.approx(min(bars[8].o, entry_px - 0.01) - 0.02 * 0.005)
    tr = [t for c in cs for t in c["trades"]]
    assert len(tr) == 1 and tr[0]["reason"] == "STOP"
    assert tr[0]["r"] == pytest.approx((stop["price"] - entry_px) / 0.01)
    assert -1.2 < tr[0]["r"] < -0.9


def test_gap_through_the_stop_fills_at_the_open_not_the_stop(tmp_path):
    sh, *_ = setup(tmp_path)
    closes = FLAT4 + [1.12, 1.13, 1.05]            # idx6 gaps far below the stop (1.1102)
    bars = mkbars("EURUSD", closes)
    bars[6] = Bar("EURUSD", bars[6].t, DAY, 1.06, 1.0601, 1.049, 1.05, 1.0601)
    sh.replay({"EURUSD": bars})
    stop = [f for c in cycles(sh) for f in c["fills"] if f["kind"] == "STOP"][0]
    assert stop["price"] == pytest.approx(1.06 - 0.0001) and stop["price"] < 1.1102


def test_strategy_exit_fills_next_bar_open_minus_slippage(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", ENTRY_EXIT)
    sh.replay({"EURUSD": bars})
    cs = cycles(sh)
    ex = [f for c in cs for f in c["fills"] if f["kind"] == "EXIT"][0]
    assert ex["t"] == bars[9].t and ex["price"] == pytest.approx(bars[9].o - 0.0001)
    tr = [t for c in cs for t in c["trades"]][0]
    assert tr["reason"] == "STRATEGY_EXIT" and tr["r"] > 0


def test_no_second_entry_while_a_position_is_open(tmp_path):
    sh, *_ = setup(tmp_path)
    sh.replay({"EURUSD": mkbars("EURUSD", FLAT4 + [1.12, 1.13, 1.14, 1.15, 1.16, 1.17, 1.18])})
    assert sum(1 for c in cycles(sh) for f in c["fills"] if f["kind"] == "ENTER") == 1


# ---------------------------------------------------------------- strategy signals go through the risk manager
def test_entry_decision_comes_from_the_risk_manager_and_is_logged(tmp_path):
    sh, rm, *_ = setup(tmp_path)
    sh.replay({"EURUSD": mkbars("EURUSD", ENTRY_STOP)})
    dec = [d for c in cycles(sh) for d in c["decisions"] if d["action"] == "ENTER"]
    assert dec and dec[0]["risk"]["approve"] and dec[0]["risk"]["reason"] == "APPROVED"
    ok, n, bad = declog.replay_log(rm._dlog, rm.cfg)[0], None, None
    assert ok
    assert os.path.getsize(rm._dlog) > 0


def test_risk_rejection_means_no_fill(tmp_path):
    cfg = copy.deepcopy(CFG); cfg["portfolio_cap_usd"] = 50
    sh, *_ = setup(tmp_path, cfg=cfg)
    both = {"EURUSD": mkbars("EURUSD", ENTRY_STOP), "GBPUSD": mkbars("GBPUSD", ENTRY_STOP)}
    sh.replay(both)
    cs = cycles(sh)
    decs = [d for d in cs[4]["decisions"] if d["action"] == "ENTER"]          # the breakout cycle
    reasons = sorted(d["risk"]["reason"] for d in decs)
    assert reasons == ["APPROVED", "PORTFOLIO_CAP"]                    # RM-12 order: EURUSD wins on a tie
    assert [f["instrument"] for f in cs[5]["fills"] if f["kind"] == "ENTER"] == ["EURUSD"]


# ---------------------------------------------------------------- SH-3 decision log content
def test_log_carries_inputs_decisions_fills_and_both_hashes_and_the_chain_verifies(tmp_path):
    sh, rm, *_ = setup(tmp_path)
    sh.replay({"EURUSD": mkbars("EURUSD", ENTRY_STOP)})
    ok, n, head, err = declog.verify_log(sh.log)
    assert ok and n == len(ENTRY_STOP)
    c = cycles(sh)[5]
    assert c["inputs"][0]["instrument"] == "EURUSD" and "fills" in c and "decisions" in c
    assert c["strategy_sha256"] == eng.sha256_file(str(tmp_path / "run" / "strategy.py"))
    assert c["config_sha256"] == rm.cfg.sha256


def test_changed_strategy_file_changes_the_logged_hash(tmp_path):
    a = setup(tmp_path, name="a")[0]
    sf = tmp_path / "b"; sf.mkdir()
    b = setup(tmp_path, name="b")[0]
    (tmp_path / "b" / "strategy.py").write_text("# changed\n")
    b2 = Shadow(b.risk, b.kill, str(tmp_path / "b" / "shadow2"), Breakout(), "engine_a", str(tmp_path / "b" / "strategy.py"), b.clock)
    assert a.strategy_sha != b2.strategy_sha


def test_corrupt_log_refuses_to_start(tmp_path):
    sh, rm, k, d = setup(tmp_path)
    sh.replay({"EURUSD": mkbars("EURUSD", FLAT4)})
    with open(sh.log, "a") as f:
        f.write('{"bad": 1}\n')
    with pytest.raises(ValueError):
        Shadow(rm, k, str(d / "shadow"), Breakout(), "engine_a", str(d / "strategy.py"), rm._clock)


def test_a_clock_not_shared_with_the_risk_manager_is_refused(tmp_path):
    sh, rm, k, d = setup(tmp_path)
    with pytest.raises(ValueError):
        Shadow(rm, k, str(d / "s2"), Breakout(), "engine_a", str(d / "strategy.py"), SimClock())
    with pytest.raises(ValueError):
        Shadow(rm, k, str(d / "s3"), Breakout(), "engine_a", str(d / "strategy.py"), lambda: 0.0)


# ---------------------------------------------------------------- SH-4 determinism / T-S7
def test_TS7_two_runs_on_the_same_input_give_byte_identical_logs(tmp_path):
    a = setup(tmp_path, name="a")[0]; b = setup(tmp_path, name="b")[0]
    feed = {"EURUSD": mkbars("EURUSD", ENTRY_STOP + ENTRY_EXIT), "GBPUSD": mkbars("GBPUSD", ENTRY_STOP)}
    a.replay(feed); b.replay(feed)
    assert open(a.log, "rb").read() == open(b.log, "rb").read()
    assert open(a.risk._dlog, "rb").read() == open(b.risk._dlog, "rb").read()


# ---------------------------------------------------------------- SH-5 holdout / T-S4 / F-S5
def test_TS4_holdout_dates_are_refused_without_a_token_and_no_token_is_created(tmp_path):
    tok = str(tmp_path / "HOLDOUT_APPROVED.token")
    sh, *_ = setup(tmp_path, token=tok)
    bars = mkbars("EURUSD", [1.1] * 5, t0=HOLDOUT_START)
    assert sh.replay({"EURUSD": bars}) == "REFUSED_HOLDOUT"
    assert not os.path.exists(tok) and not cycles(sh)
    assert [r["data"]["reason"] for r in rows(sh) if r["kind"] == "refused"] == ["HOLDOUT_DATES_WITHOUT_TOKEN"]
    assert os.path.exists(sh.alerts)


def test_holdout_boundary_bar_that_closes_inside_the_holdout_is_refused(tmp_path):
    sh, *_ = setup(tmp_path)
    last_dev = mkbars("EURUSD", [1.1], t0=HOLDOUT_START - DAY / 2)       # opens before, closes after 2024-01-01
    assert sh.replay({"EURUSD": last_dev}) == "REFUSED_HOLDOUT"
    ok = mkbars("EURUSD", [1.1], t0=HOLDOUT_START - DAY)                  # closes exactly at the boundary: allowed
    sh2 = setup(tmp_path, name="ok")[0]
    assert sh2.replay({"EURUSD": ok}) == "DONE"


def test_holdout_is_allowed_only_when_the_token_file_exists(tmp_path):
    tok = tmp_path / "tok"; tok.write_text("x")
    sh, *_ = setup(tmp_path, token=str(tok))
    assert sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 3, t0=HOLDOUT_START)}) == "DONE"


def test_harness_source_never_writes_a_token_file():
    import bitdex_demo.shadow as pkg
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if fn.endswith(".py"):
            assert "HOLDOUT_APPROVED" not in open(os.path.join(root, fn)).read().replace("HOLDOUT_APPROVED.token exists", "")


# ---------------------------------------------------------------- SH-6 data quality / T-S5 / F-S1 / F-S2 / F-S4 / F-S8
def test_TS5_missing_bar_is_logged_alerted_and_gets_no_entry_decision(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", FLAT4 + [1.12, 1.13, 1.14])
    del bars[4]                                                     # the breakout bar never arrives
    sh.replay({"EURUSD": bars})
    ev = [e for c in cycles(sh) for e in c["events"]]
    assert [e["event"] for e in ev] == ["BAR_MISSING"]
    assert ev[0]["expected_t"] == T0 + 4 * DAY
    assert "BAR_MISSING" in open(sh.alerts).read()
    assert not any(f["kind"] == "ENTER" for c in cycles(sh) for f in c["fills"])
    assert any(d["action"] == "ENTER_SUPPRESSED_AFTER_GAP" for c in cycles(sh) for d in c["decisions"])


def test_FS1_a_feed_that_stops_for_one_symbol_does_not_stop_the_other(tmp_path):
    sh, *_ = setup(tmp_path)
    eur = mkbars("EURUSD", ENTRY_STOP)
    gbp = mkbars("GBPUSD", ENTRY_STOP)[:3] + mkbars("GBPUSD", ENTRY_STOP, t0=T0 + 6 * DAY)[3:]
    sh.replay({"EURUSD": eur, "GBPUSD": gbp})
    assert any(e["event"] == "BAR_MISSING" and e["instrument"] == "GBPUSD" for c in cycles(sh) for e in c["events"])
    assert any(f["instrument"] == "EURUSD" and f["kind"] == "ENTER" for c in cycles(sh) for f in c["fills"])


def test_FS4_weekend_is_a_gap_for_a_continuous_calendar_but_not_for_fx(tmp_path):
    def feed():
        t, out = T0, []
        for _ in range(6):
            out.append(t)
            t = calendars.fx_weekday_daily("EURUSD", t)
        return [Bar("EURUSD", x, DAY, 1.1, 1.101, 1.099, 1.1, 1.1001) for x in out]
    fx = setup(tmp_path, name="fx", cal=calendars.fx_weekday_daily)[0]
    fx.replay({"EURUSD": feed()})
    assert not [e for c in cycles(fx) for e in c["events"]]
    cont = setup(tmp_path, name="cont", cal=calendars.continuous_daily)[0]
    cont.replay({"EURUSD": feed()})
    assert [e["event"] for c in cycles(cont) for e in c["events"]] == ["BAR_MISSING"]


def test_fx_calendar_skips_saturday_and_sunday():
    fri = T0 + 4 * DAY
    assert calendars.fx_weekday_daily("X", fri) == T0 + 7 * DAY          # Friday -> Monday
    assert calendars.continuous_daily("X", fri) == fri + DAY


def test_FS8_out_of_order_bar_is_rejected_and_logged(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", [1.1] * 4)
    sh.replay({"EURUSD": bars})
    rec = sh.step([bars[1]])
    assert rec["events"][0]["event"] == "BAR_OUT_OF_ORDER"
    assert len(cycles(sh)) == 4


def test_FS2_revised_bar_keeps_the_original_decision_and_logs_the_revision(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", [1.1] * 4)
    sh.replay({"EURUSD": bars})
    b = bars[3]
    rev = Bar(b.instrument, b.t, b.dt, b.o, b.h + 0.01, b.l, b.c, b.ask_o)
    before = len(cycles(sh))
    rec = sh.step([rev])
    assert rec["events"][0]["event"] == "BAR_REVISED" and len(cycles(sh)) == before
    assert any(r["kind"] == "rejected" for r in rows(sh))


def test_duplicate_bar_is_not_decided_twice(tmp_path):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", [1.1] * 4)
    sh.replay({"EURUSD": bars})
    rec = sh.step([bars[3]])
    assert rec["events"][0]["event"] == "BAR_DUPLICATE" and len(cycles(sh)) == 4


# ---------------------------------------------------------------- SH-7 restart / heartbeat / T-S6 / F-S3
def test_TS6_restart_mid_run_gives_the_same_log_as_an_uninterrupted_run(tmp_path):
    feed = {"EURUSD": mkbars("EURUSD", ENTRY_STOP + ENTRY_EXIT), "GBPUSD": mkbars("GBPUSD", ENTRY_STOP)}
    full = setup(tmp_path, name="full")[0]
    full.replay(feed)
    part, rm, k, d = setup(tmp_path, name="part")
    half = {i: bs[:7] for i, bs in feed.items()}
    part.replay(half)                                   # "crash" here: the process object is dropped
    again = Shadow(rm, k, str(d / "shadow"), Breakout(), "engine_a", str(d / "strategy.py"), rm._clock)
    assert again.replay(feed) == "DONE"                 # the feed re-supplies history; covered cycles are not redecided
    assert open(again.log, "rb").read() == open(full.log, "rb").read()
    assert len([1 for r in rows(again) if r["kind"] == "cycle"]) == len(set(b.t_close for v in feed.values() for b in v))


def test_restart_restores_open_position_and_does_not_double_fill(tmp_path):
    sh, rm, k, d = setup(tmp_path)
    bars = mkbars("EURUSD", ENTRY_STOP)
    sh.replay({"EURUSD": bars[:7]})
    again = Shadow(rm, k, str(d / "shadow"), Breakout(), "engine_a", str(d / "strategy.py"), rm._clock)
    assert "EURUSD" in again.book["positions"]
    again.replay({"EURUSD": bars})
    assert sum(1 for c in cycles(again) for f in c["fills"] if f["kind"] == "ENTER") == 1
    assert sum(len(c["trades"]) for c in cycles(again)) == 1


def test_heartbeat_is_written_each_cycle_and_the_watchdog_detects_staleness(tmp_path):
    t = [1000.0]
    sh, rm, k, d = setup(tmp_path)
    sh._rt = lambda: t[0]
    sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 3)})
    assert not Shadow.watchdog_stale(sh.hb, 1100.0, 300.0)
    assert Shadow.watchdog_stale(sh.hb, 1400.0, 300.0)
    assert Shadow.watchdog_stale(str(d / "nope.json"), 1000.0, 300.0)
    (d / "bad.json").write_text("{")
    assert Shadow.watchdog_stale(str(d / "bad.json"), 1000.0, 300.0)


# ---------------------------------------------------------------- SH-10 kill switch / T-S8
def test_TS8_tripped_kill_switch_stops_decisions_within_one_cycle(tmp_path):
    k = Kill(); k.after = 5          # verdict() is called by the harness AND the risk manager; trip during the run
    sh, rm, _, d = setup(tmp_path, kill=k)
    st = sh.replay({"EURUSD": mkbars("EURUSD", ENTRY_STOP * 2)})
    assert st == "HALTED:KILL_SWITCH"
    n = len(cycles(sh))
    assert n < len(ENTRY_STOP * 2)
    with pytest.raises(shadow.Halt):
        sh.step(mkbars("EURUSD", [1.1], t0=T0 + 40 * DAY))
    assert len(cycles(sh)) == n
    assert any(r["kind"] == "halt" and r["data"]["reason"] == "KILL_SWITCH" for r in rows(sh))


def test_kill_switch_already_tripped_means_no_cycle_at_all(tmp_path):
    sh, *_ = setup(tmp_path, kill=Kill(tripped=True))
    assert sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 3)}) == "HALTED:KILL_SWITCH"
    assert not cycles(sh)


def test_unreadable_kill_switch_counts_as_tripped(tmp_path):
    class Broken:
        def verdict(self):
            raise RuntimeError("boom")
    sh, *_ = setup(tmp_path, kill=Broken())
    assert sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 3)}) == "HALTED:KILL_SWITCH"


def test_kill_switch_is_read_every_cycle(tmp_path):
    k = Kill()
    sh, *_ = setup(tmp_path, kill=k)
    sh.replay({"EURUSD": mkbars("EURUSD", [1.1] * 6)})
    assert k.calls >= 6


# ---------------------------------------------------------------- F-S7 / T-S9 log failure
def test_TS9_a_full_disk_halts_with_an_alert_and_never_drops_a_line_silently(tmp_path, monkeypatch):
    sh, *_ = setup(tmp_path)
    bars = mkbars("EURUSD", [1.1] * 6)
    real = declog.append
    state = {"n": 0}

    def flaky(path, kind, data):
        if path == sh.log:
            state["n"] += 1
            if state["n"] == 3:
                raise OSError(errno.ENOSPC, "No space left on device")
        return real(path, kind, data)
    monkeypatch.setattr(declog, "append", flaky)
    st = sh.replay({"EURUSD": bars})
    assert st == f"HALTED:LOG_WRITE_FAILED:{errno.ENOSPC}"
    assert sh.halted and "LOG_WRITE_FAILED" in open(sh.alerts).read()
    assert len(cycles(sh)) == 2                       # nothing after the failure was decided or logged
    with pytest.raises(shadow.Halt):
        sh.step(mkbars("EURUSD", [1.1], t0=T0 + 30 * DAY))


# ---------------------------------------------------------------- SH-8 / SH-9
def test_drift_report_signs_and_aggregates():
    r = drift_report([
        {"instrument": "EURUSD", "direction": "LONG", "sim_price": 1.1000, "observed_price": 1.1005, "atr": 0.005},
        {"instrument": "EURUSD", "direction": "SHORT", "sim_price": 1.1000, "observed_price": 1.1005, "atr": 0.005},
        {"instrument": "EURUSD", "direction": "LONG", "sim_price": 1.1, "observed_price": float("nan"), "atr": 0.005},
    ])
    assert r["n"] == 3 and r["n_invalid"] == 1
    assert r["rows"][0]["drift_atr"] == pytest.approx(0.1) and r["rows"][1]["drift_atr"] == pytest.approx(-0.1)
    assert r["mean_drift_atr"] == pytest.approx(0.0) and r["max_drift_atr"] == pytest.approx(0.1)
    assert drift_report([])["mean_drift_atr"] is None


def test_minimum_run_rule():
    assert not can_read_result(0, 29.99 * DAY) and can_read_result(0, 30 * DAY) and can_read_result(5, 5 + 31 * DAY)


# ---------------------------------------------------------------- account state fed to the risk manager
def test_peak_equity_tracks_the_best_marked_to_market_value(tmp_path):
    sh, *_ = setup(tmp_path)
    sh.replay({"EURUSD": mkbars("EURUSD", ENTRY_STOP)})
    eq = [c["equity_r"] for c in cycles(sh)]
    assert sh.book["peak_r"] == pytest.approx(max([0.0] + eq)) and sh.book["peak_r"] > 0.5


def test_drawdown_from_the_peak_reaches_the_risk_manager_and_halts_new_entries(tmp_path):
    cfg = copy.deepcopy(CFG); cfg["drawdown_halt_r"] = 1.0
    sh, rm, *_ = setup(tmp_path, cfg=cfg)
    sh.replay({"EURUSD": mkbars("EURUSD", ENTRY_STOP + [1.17])})
    last = [d for d in cycles(sh)[-1]["decisions"] if d["action"] == "ENTER"]
    assert last and last[0]["risk"]["reason"] == "DRAWDOWN_HALT"
    assert os.path.lexists(str(tmp_path / "run" / "halt.flag"))
