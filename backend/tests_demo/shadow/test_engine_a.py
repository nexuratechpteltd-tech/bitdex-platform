"""Tests for the Engine A port and the harness-faithful fill rules (DEV-06). stdlib + pytest. The full 122-trade
reproduction (T-S2) needs the development bars and is run by tools/replay_engine_a.py, not here."""
import json, os
from types import SimpleNamespace

import pytest

from bitdex_demo.risk import RiskManager
from bitdex_demo.shadow import Bar, Enter, Exit, Shadow, SimClock, ClosedView, scan_source
from bitdex_demo.shadow.engine_a import EngineAStrategy, FROZEN_STRATEGY_SHA256
import bitdex_demo.shadow.engine_a as ea_mod

DAY = 86400.0
T0 = 1672617600.0
CFG = {"strategies": ["engine_a"],
       "instruments": {"EURUSD": {"group": "g", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01}},
       "risk_per_trade_usd": 50, "portfolio_cap_usd": 1e9, "group_caps_usd": {"g": 1e9},
       "daily_loss_limit_r": 1e9, "drawdown_halt_r": 1e9, "price_staleness_s": 30}


class Kill:
    def verdict(self):
        return SimpleNamespace(tripped=False, reasons=())


def bar(i, o, h, l, c, ask_o=None, ask_h=None, ask_c=None, inst="EURUSD"):
    return Bar(inst, T0 + i * DAY, DAY, o, h, l, c, o + 0.0001 if ask_o is None else ask_o, True, ask_h, ask_c)


def trend_bars(n=130, up=True):
    """A steady trend, then flat: gives warm-up, EMA20 above/below EMA100 and a fresh channel break."""
    out, p = [], 1.0
    for i in range(n):
        o = p
        c = p + (0.001 if up else -0.001)
        out.append(bar(i, o, max(o, c) + 0.0005, min(o, c) - 0.0005, c))
        p = c
    return out


def mk(tmp_path, strat, name="r"):
    d = tmp_path / name; d.mkdir(exist_ok=True)
    cp = d / "cfg.json"; cp.write_text(json.dumps(CFG)); os.chmod(cp, 0o640)
    sf = d / "s.py"; sf.write_text("# s\n")
    clock = SimClock(); k = Kill()
    rm = RiskManager(str(cp), str(d / "risk"), k, str(d / "halt"), clock=clock)
    return Shadow(rm, k, str(d / "shadow"), strat, "engine_a", str(sf), clock, calendar=lambda i, p: None)


def view_of(bars):
    return ClosedView(bars, len(bars))


def test_no_signal_before_warmup_and_not_before_channel():
    s = EngineAStrategy()
    bars = trend_bars(99)
    for n in range(1, 100):
        assert s.on_bar(view_of(bars[:n]), None) is None


def test_long_entry_after_warmup_in_an_uptrend_with_stop_2p5_atr():
    s = EngineAStrategy()
    bars = trend_bars(130, True)
    act = None
    for n in range(1, 131):
        v = view_of(bars[:n])
        a = s.on_bar(v, None)
        if a is not None:
            act = (n, a); break
    assert act is not None and isinstance(act[1], Enter) and act[1].direction == "LONG" and act[0] >= 100
    assert act[1].stop_distance == pytest.approx(2.5 * act[1].atr, rel=1e-12)


def test_short_entry_in_a_downtrend():
    s = EngineAStrategy()
    bars = trend_bars(130, False)
    acts = [s.on_bar(view_of(bars[:n]), None) for n in range(1, 131)]
    first = next(a for a in acts if a is not None)
    assert isinstance(first, Enter) and first.direction == "SHORT"


def test_exit_when_close_breaks_the_20_bar_channel_and_carries_the_signal_atr():
    s = EngineAStrategy()
    bars = trend_bars(130, True)
    drop = bar(130, bars[-1].c, bars[-1].c, bars[-1].c - 0.05, bars[-1].c - 0.05)
    allb = bars + [drop]
    pos = SimpleNamespace(direction="LONG")
    act = s.on_bar(view_of(allb), pos)
    assert isinstance(act, Exit) and act.reason == "CH_EXIT" and act.atr == pytest.approx(s.atr_of(view_of(allb)))


def test_no_exit_signal_when_flat_and_no_entry_signal_when_in_position():
    s = EngineAStrategy()
    bars = trend_bars(130, True)
    assert s.on_bar(view_of(bars), SimpleNamespace(direction="LONG")) is None


def test_incremental_state_equals_full_recompute_and_survives_a_restart():
    bars = trend_bars(140, True)
    a, b = EngineAStrategy(), EngineAStrategy()
    for n in range(1, 141):
        a.atr_of(view_of(bars[:n]))
    fresh = b.atr_of(view_of(bars))        # cold start straight at the end (restart case)
    assert a.atr_of(view_of(bars)) == fresh


def test_view_cannot_reach_the_future_through_the_strategy():
    s = EngineAStrategy()
    bars = trend_bars(120)
    v = view_of(bars[:110])
    with pytest.raises(Exception):
        v[110]
    s.on_bar(v, None)


def test_short_stop_uses_the_ask_high_when_known(tmp_path):
    class OneShort:
        def on_bar(self, view, pos):
            return Enter("SHORT", 0.0100, 0.0050) if (pos is None and len(view) == 3) else None
    sh = mk(tmp_path, OneShort())
    bars = [bar(0, 1.10, 1.101, 1.099, 1.10), bar(1, 1.10, 1.101, 1.099, 1.10), bar(2, 1.10, 1.101, 1.099, 1.10),
            # entry fills at bar 3 open: bid 1.10 - 0.0001 slip = 1.0999 ; stop = 1.0999 + 0.0100 = 1.1099
            # bid high stays below the stop but ASK high reaches it
            bar(3, 1.10, 1.105, 1.099, 1.10, ask_o=1.1001, ask_h=1.1102, ask_c=1.1002)]
    sh.replay({"EURUSD": bars})
    tr = sh.book["trades"]
    assert len(tr) == 1 and tr[0]["reason"] == "STOP" and tr[0]["direction"] == "SHORT"


def test_short_stop_falls_back_to_bid_high_without_ask_data(tmp_path):
    class OneShort:
        def on_bar(self, view, pos):
            return Enter("SHORT", 0.0100, 0.0050) if (pos is None and len(view) == 3) else None
    sh = mk(tmp_path, OneShort())
    bars = [bar(i, 1.10, 1.101, 1.099, 1.10) for i in range(3)] + [bar(3, 1.10, 1.105, 1.099, 1.10)]
    sh.replay({"EURUSD": bars})
    assert sh.book["trades"] == [] and "EURUSD" in sh.book["positions"]


def test_stop_slippage_uses_the_previous_bars_atr_and_exit_slippage_the_signal_atr(tmp_path):
    class Probe:
        def __init__(self): self.n = 0
        def atr_of(self, view): return 0.0100 if len(view) <= 3 else 0.0300     # ATR known per bar
        def on_bar(self, view, pos):
            if pos is None and len(view) == 3:
                return Enter("LONG", 0.0200, 0.0100)
            return None
    sh = mk(tmp_path, Probe())
    bars = [bar(i, 1.10, 1.101, 1.099, 1.10) for i in range(3)] + \
           [bar(3, 1.10, 1.101, 1.099, 1.10, ask_o=1.1001), bar(4, 1.10, 1.101, 1.05, 1.06)]
    sh.replay({"EURUSD": bars})
    t = sh.book["trades"][0]
    # entry at bar 3 open: ask 1.1001 + 0.02*0.01 = 1.1003 ; stop = 1.1003 - 0.02 = 1.0803
    # stop hit at bar 4: previous bar's ATR was stored after cycle 3 (0.03): price = min(1.10, 1.0803) - 0.02*0.03
    assert t["exit_price"] == pytest.approx(1.0803 - 0.02 * 0.03, abs=1e-12) and t["reason"] == "STOP"


def test_strategy_exit_slippage_uses_the_atr_given_with_the_exit(tmp_path):
    class ExitAtr:
        def on_bar(self, view, pos):
            if pos is None and len(view) == 3:
                return Enter("LONG", 0.0500, 0.0100)
            if pos is not None and len(view) == 5:
                return Exit("CH_EXIT", 0.0400)
            return None
    sh = mk(tmp_path, ExitAtr())
    bars = [bar(i, 1.10, 1.101, 1.099, 1.10) for i in range(8)]
    sh.replay({"EURUSD": bars})
    t = sh.book["trades"][0]
    assert t["exit_price"] == pytest.approx(1.10 - 0.02 * 0.0400, abs=1e-12) and t["reason"] == "CH_EXIT"


def test_calendar_returning_none_disables_gap_checks(tmp_path):
    class Never:
        def on_bar(self, view, pos): return None
    sh = mk(tmp_path, Never())
    bars = [bar(0, 1.1, 1.101, 1.099, 1.1), bar(5, 1.1, 1.101, 1.099, 1.1)]
    sh.replay({"EURUSD": bars})
    ev = [json.loads(x) for x in open(sh.log).read().split("\n") if x]
    assert not any(e["data"].get("events") for e in ev if e["kind"] == "cycle")


def test_bar_with_bad_ask_fields_is_invalid():
    assert not bar(0, 1.1, 1.101, 1.099, 1.1, ask_h=float("nan")).valid()
    assert not bar(0, 1.1, 1.101, 1.099, 1.1, ask_c=-1.0).valid()
    assert bar(0, 1.1, 1.101, 1.099, 1.1, ask_h=1.102, ask_c=1.1001).valid()


def test_frozen_hash_constant_and_the_port_passes_the_no_order_scan():
    assert FROZEN_STRATEGY_SHA256 == "ff46679d4d3c097d732b6628aeaa7a930975f672a5559d360497d3f1e30ea430"
    res = scan_source(open(ea_mod.__file__).read(), "engine_a.py")
    assert not res, res


def _with_low(bars, idx, low):
    b = bars[idx]
    bars[idx] = Bar(b.instrument, b.t, b.dt, b.o, b.h, low, b.c, b.ask_o, True, b.ask_h, b.ask_c)


def test_entry_needs_a_close_strictly_above_the_channel_high():
    bars = trend_bars(130, True)
    prior_high = max(b.h for b in bars[-55:])
    eq = bar(130, bars[-1].c, prior_high + 0.01, bars[-1].c - 0.001, prior_high)
    above = bar(130, bars[-1].c, prior_high + 0.01, bars[-1].c - 0.001, prior_high + 0.0001)
    assert EngineAStrategy().on_bar(view_of(bars + [eq]), None) is None
    assert isinstance(EngineAStrategy().on_bar(view_of(bars + [above]), None), Enter)


def test_exit_channel_window_is_exactly_the_20_bars_before_the_signal_bar():
    base = trend_bars(130, True)
    last = base[-1].c
    sig = bar(130, last, last, last - 0.0245, last - 0.0245)       # below the lows of the recent bars
    pos = SimpleNamespace(direction="LONG")
    inside = list(base); _with_low(inside, 110, 0.5)             # oldest bar of the 20-bar window
    assert EngineAStrategy().on_bar(view_of(inside + [sig]), pos) is None
    outside = list(base); _with_low(outside, 109, 0.5)           # one bar older: outside the window
    assert isinstance(EngineAStrategy().on_bar(view_of(outside + [sig]), pos), Exit)
