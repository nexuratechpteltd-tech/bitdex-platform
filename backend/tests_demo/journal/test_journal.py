import ast
import os
import sys

import pytest

from bitdex_demo.journal import JournalError, TradeJournal, build_review, render_text, MIN_TRADES_FOR_CONCLUSIONS


@pytest.fixture
def j(tmp_path):
    return TradeJournal(str(tmp_path / "journal.jsonl"))


def buy(j, coid="C1", entry="1.1000", stop="1.0900", risk="50", inst="EURUSD", t=100.0, strat="engine_a"):
    j.record_entry(coid, strat, inst, "BUY", "0.50", entry, stop, risk, "20-bar high break with EMA20 above EMA100", t)


def sell(j, coid="S1", entry="1.1000", stop="1.1100", risk="50", inst="EURUSD", t=100.0):
    j.record_entry(coid, "engine_a", inst, "SELL", "0.50", entry, stop, risk, "mirror setup", t)


def test_long_winner_and_loser_r_multiples(j):
    buy(j, "W"); j.record_exit("W", "1.1200", 200.0, "CH_EXIT")          # +2R
    buy(j, "L", t=300.0); j.record_exit("L", "1.0900", 400.0, "STOP")     # -1R
    t = {x.coid: x for x in j.trades()}
    assert float(t["W"].gross_r) == pytest.approx(2.0) and float(t["L"].gross_r) == pytest.approx(-1.0)


def test_short_r_multiples_have_the_right_sign(j):
    sell(j, "S1"); j.record_exit("S1", "1.0900", 200.0, "CH_EXIT")        # price fell by one stop distance: +1R
    sell(j, "S2", t=300.0); j.record_exit("S2", "1.1100", 400.0, "STOP")  # -1R
    t = {x.coid: x for x in j.trades()}
    assert float(t["S1"].gross_r) == pytest.approx(1.0) and float(t["S2"].gross_r) == pytest.approx(-1.0)


def test_costs_reduce_net_r_by_cost_over_risk(j):
    buy(j, "W"); j.record_exit("W", "1.1100", 200.0, "CH_EXIT", cost_usd="5")   # gross +1R, cost 5/50 = 0.1R
    t = j.trades()[0]
    assert float(t.net_r) == pytest.approx(0.9)


def test_open_trade_has_no_result_and_is_not_closed(j):
    buy(j)
    t = j.trades()[0]
    assert not t.closed and t.net_r == ""


@pytest.mark.parametrize("kw", [dict(stop="1.1100"), dict(stop="1.1000"), dict(risk="0"), dict(entry="-1"), dict(risk="x")])
def test_bad_entries_are_refused_and_nothing_is_written(j, kw):
    with pytest.raises(JournalError):
        buy(j, **kw)
    assert not os.path.exists(j._p)


def test_short_with_stop_below_entry_is_refused(j):
    with pytest.raises(JournalError):
        sell(j, stop="1.0900")


def test_reason_is_mandatory(j):
    with pytest.raises(JournalError):
        j.record_entry("C", "engine_a", "EURUSD", "BUY", "0.1", "1.1", "1.09", "50", "", 1.0)


def test_duplicate_entry_exit_without_entry_double_exit_and_time_travel_are_refused(j):
    buy(j)
    with pytest.raises(JournalError):
        buy(j)
    with pytest.raises(JournalError):
        j.record_exit("NOPE", "1.1", 200.0, "STOP")
    with pytest.raises(JournalError):
        j.record_exit("C1", "1.1", 50.0, "STOP")                 # before the entry
    j.record_exit("C1", "1.1", 200.0, "STOP")
    with pytest.raises(JournalError):
        j.record_exit("C1", "1.1", 300.0, "STOP")


def test_notes_attach_to_the_trade_and_unknown_trade_notes_are_refused(j):
    buy(j)
    j.add_note("C1", "late_entry", "entered after a 2 ATR run; chasing", 150.0)
    assert j.trades()[0].notes == (("late_entry", "entered after a 2 ATR run; chasing"),)
    with pytest.raises(JournalError):
        j.add_note("X", "t", "t", 1.0)


def test_editing_a_line_breaks_verification_and_blocks_reading(j):
    buy(j)
    j.record_exit("C1", "1.1200", 200.0, "CH_EXIT")
    text = open(j._p).read().replace("1.1200", "1.2200")
    open(j._p, "w").write(text)
    ok, _, err = j.verify()
    assert not ok
    with pytest.raises(JournalError):
        j.trades()
    with pytest.raises(ValueError):
        buy(j, "C2")                                                    # appending to a broken chain is refused too


def test_deleting_a_line_breaks_verification(j):
    buy(j)
    buy(j, "C2", t=150.0)
    lines = open(j._p).read().split("\n")
    open(j._p, "w").write(lines[1] + "\n")
    assert not j.verify()[0]


def fill(j, results, inst="EURUSD", strat="engine_a", start=0):
    """results: list of (net R gross, exit_reason). Entry 1.1000, stop 1.0900 (distance 0.01), so exit = 1.1 + r*0.01."""
    for i, (r, why) in enumerate(results):
        c = f"{inst}-{start + i}"
        j.record_entry(c, strat, inst, "BUY", "0.1", "1.1000", "1.0900", "50", "setup", 1000.0 + 10 * (start + i))
        j.record_exit(c, format(1.1 + r * 0.01, ".4f"), 1005.0 + 10 * (start + i), why)


def test_review_metrics_match_hand_calculation(j):
    fill(j, [(2, "CH_EXIT"), (-1, "STOP"), (-1, "STOP"), (3, "CH_EXIT")])
    rev = build_review(j.trades())
    assert rev["n_closed"] == 4 and rev["net_r"] == pytest.approx(3.0)
    assert rev["expectancy_r"] == pytest.approx(0.75) and rev["win_rate"] == pytest.approx(0.5)
    assert rev["avg_win_r"] == pytest.approx(2.5) and rev["avg_loss_r"] == pytest.approx(-1.0)
    assert rev["profit_factor"] == pytest.approx(2.5)
    assert rev["max_drawdown_r"] == pytest.approx(2.0)                 # cumulative 2, 1, 0, 3: peak 2 to trough 0
    assert rev["worst_losing_streak"] == 2
    assert rev["by_exit_reason"]["STOP"]["n"] == 2


def test_small_sample_says_so_and_raises_no_strategy_flags(j):
    fill(j, [(-1, "STOP")] * 5)
    rev = build_review(j.trades())
    assert not rev["enough_trades"]
    assert len(rev["flags"]) == 1 and rev["flags"][0].startswith("SAMPLE_TOO_SMALL")


def test_enough_trades_can_raise_flags(j):
    fill(j, [(-1, "STOP")] * 24 + [(1, "CH_EXIT")] * 6)
    rev = build_review(j.trades())
    assert rev["enough_trades"] and rev["n_closed"] == MIN_TRADES_FOR_CONCLUSIONS
    names = " ".join(rev["flags"])
    assert "NEGATIVE_EXPECTANCY" in names and "MOSTLY_STOPPED_OUT" in names and "WEAK_INSTRUMENT" in names


def test_profit_concentration_flag(j):
    fill(j, [(10, "CH_EXIT")] + [(0.1, "CH_EXIT")] * 29)
    assert any(f.startswith("PROFIT_CONCENTRATED") for f in build_review(j.trades())["flags"])


def test_boundary_exactly_at_the_minimum_counts(j):
    fill(j, [(1, "CH_EXIT")] * (MIN_TRADES_FOR_CONCLUSIONS - 1))
    assert not build_review(j.trades())["enough_trades"]
    fill(j, [(1, "CH_EXIT")], start=MIN_TRADES_FOR_CONCLUSIONS)
    assert build_review(j.trades())["enough_trades"]


def test_open_trades_are_counted_but_not_scored(j):
    fill(j, [(1, "CH_EXIT")])
    buy(j, "OPEN")
    rev = build_review(j.trades())
    assert rev["n_closed"] == 1 and rev["n_open"] == 1


def test_empty_review_and_text_render(j):
    assert build_review([])["flags"] == ["NO_CLOSED_TRADES"]
    assert "No closed trades" in render_text(build_review([]))
    fill(j, [(2, "CH_EXIT"), (-1, "STOP")])
    j.add_note("EURUSD-1", "stopped_early", "stop hit by spread spike", 2000.0)
    txt = render_text(build_review(j.trades()))
    assert "DEMO TRADE REVIEW" in txt and "SAMPLE_TOO_SMALL" in txt and "stopped_early" in txt


def test_by_instrument_split(j):
    fill(j, [(1, "CH_EXIT")], inst="EURUSD")
    fill(j, [(-1, "STOP")], inst="GBPUSD")
    rev = build_review(j.trades())
    assert rev["by_instrument"]["EURUSD"]["net_r"] == pytest.approx(1.0) and rev["by_instrument"]["GBPUSD"]["net_r"] == pytest.approx(-1.0)


def test_journal_package_is_stdlib_only_and_has_no_network_modules():
    import bitdex_demo.journal as pkg
    banned = {"socket", "http", "urllib", "requests", "ssl", "subprocess", "ctypes", "sqlite3", "asyncio", "httpx"}
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if fn.endswith(".py"):
            for node in ast.walk(ast.parse(open(os.path.join(root, fn)).read())):
                mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                       ([node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
                for m in mods:
                    top = m.split(".")[0]
                    assert top in set(sys.stdlib_module_names) and top not in banned


def test_breakeven_trade_is_not_a_win_and_counts_toward_losses(j):
    fill(j, [(0, "CH_EXIT"), (2, "CH_EXIT"), (-1, "STOP")])
    rev = build_review(j.trades())
    assert rev["win_rate"] == pytest.approx(1 / 3)
    assert rev["avg_win_r"] == pytest.approx(2.0) and rev["avg_loss_r"] == pytest.approx(-0.5)


def test_profit_factor_uses_total_loss_not_the_number_of_losses(j):
    fill(j, [(6, "CH_EXIT"), (-1, "STOP"), (-3, "STOP")])
    assert build_review(j.trades())["profit_factor"] == pytest.approx(1.5)


def test_drawdown_follows_exit_time_not_the_order_of_the_ids(j):
    # ids sort as X, Y, Z but the trades EXIT in the order Y, X, Z: -1, +3, -2 (drawdown 2), not +3, -1, -2 (drawdown 3)
    for coid, r, exit_t in (("X", 3, 2000.0), ("Y", -1, 1500.0), ("Z", -2, 2500.0)):
        j.record_entry(coid, "engine_a", "EURUSD", "BUY", "0.1", "1.1000", "1.0900", "50", "setup", 1000.0)
        j.record_exit(coid, format(1.1 + r * 0.01, ".4f"), exit_t, "CH_EXIT")
    assert build_review(j.trades())["max_drawdown_r"] == pytest.approx(2.0)


def test_a_broken_chain_cannot_be_read_even_when_the_lines_still_parse(j):
    buy(j)
    j.record_exit("C1", "1.1200", 200.0, "CH_EXIT")
    text = open(j._p).read()
    assert '"exit_reason":"CH_EXIT"' in text
    open(j._p, "w").write(text.replace('"exit_reason":"CH_EXIT"', '"exit_reason":"STOP"'))
    with pytest.raises(JournalError):
        j.trades()
