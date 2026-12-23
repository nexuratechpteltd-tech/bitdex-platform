"""Turns the closed trades of a journal into numbers and plain flags. It never recommends a parameter change from a small
sample: below MIN_TRADES_FOR_CONCLUSIONS every statement is marked as noise."""
from __future__ import annotations
from decimal import Decimal

MIN_TRADES_FOR_CONCLUSIONS = 30


def _bucket(trades, key):
    out = {}
    for t in trades:
        out.setdefault(key(t), []).append(Decimal(t.net_r))
    return {k: {"n": len(v), "net_r": float(sum(v)), "win_rate": sum(1 for x in v if x > 0) / len(v)}
            for k, v in sorted(out.items())}


def build_review(trades):
    closed = sorted((t for t in trades if t.closed), key=lambda t: (t.exit_time, t.coid))
    n = len(closed)
    open_n = sum(1 for t in trades if not t.closed)
    if n == 0:
        return {"n_closed": 0, "n_open": open_n, "enough_trades": False, "flags": ["NO_CLOSED_TRADES"]}
    r = [Decimal(t.net_r) for t in closed]
    wins, losses = [x for x in r if x > 0], [x for x in r if x <= 0]
    total = sum(r)
    cum = peak = dd = Decimal(0)
    streak = worst_streak = 0
    for x in r:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
        streak = streak + 1 if x <= 0 else 0
        worst_streak = max(worst_streak, streak)
    biggest_win = max(wins) if wins else Decimal(0)
    rev = {
        "n_closed": n, "n_open": open_n, "enough_trades": n >= MIN_TRADES_FOR_CONCLUSIONS,
        "net_r": float(total), "expectancy_r": float(total / n), "win_rate": len(wins) / n,
        "avg_win_r": float(sum(wins) / len(wins)) if wins else 0.0,
        "avg_loss_r": float(sum(losses) / len(losses)) if losses else 0.0,
        "profit_factor": float(sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else None,
        "max_drawdown_r": float(dd), "worst_losing_streak": worst_streak,
        "largest_win_share": float(biggest_win / total) if total > 0 else None,
        "by_instrument": _bucket(closed, lambda t: t.instrument),
        "by_side": _bucket(closed, lambda t: t.side),
        "by_exit_reason": _bucket(closed, lambda t: t.exit_reason or "UNKNOWN"),
        "by_strategy": _bucket(closed, lambda t: t.strategy_id),
        "lessons": [(t.coid, tag, text) for t in closed for tag, text in t.notes],
    }
    flags = []
    if not rev["enough_trades"]:
        flags.append(f"SAMPLE_TOO_SMALL: {n} closed trades; fewer than {MIN_TRADES_FOR_CONCLUSIONS} is mostly noise, change nothing yet")
    else:
        if rev["expectancy_r"] < 0:
            flags.append("NEGATIVE_EXPECTANCY: the average trade loses after costs")
        if rev["largest_win_share"] is not None and rev["largest_win_share"] > 0.4:
            flags.append("PROFIT_CONCENTRATED: one trade is more than 40% of net R")
        stops = rev["by_exit_reason"].get("STOP")
        if stops and stops["n"] / n > 0.7:
            flags.append("MOSTLY_STOPPED_OUT: more than 70% of exits are stops")
        for k, v in rev["by_instrument"].items():
            if v["n"] >= 10 and v["net_r"] < -5:
                flags.append(f"WEAK_INSTRUMENT: {k} lost {-v['net_r']:.1f}R over {v['n']} trades")
    rev["flags"] = flags
    return rev


def render_text(rev):
    if rev["n_closed"] == 0:
        return "No closed trades yet. Open trades: %d.\n" % rev["n_open"]
    L = ["DEMO TRADE REVIEW", "closed %d, open %d" % (rev["n_closed"], rev["n_open"]),
         "net %.2fR, expectancy %.3fR per trade, win rate %.0f%%" % (rev["net_r"], rev["expectancy_r"], 100 * rev["win_rate"]),
         "avg win %.2fR, avg loss %.2fR, profit factor %s" % (rev["avg_win_r"], rev["avg_loss_r"],
                                                              "n/a" if rev["profit_factor"] is None else "%.2f" % rev["profit_factor"]),
         "max drawdown %.2fR, worst losing streak %d" % (rev["max_drawdown_r"], rev["worst_losing_streak"]), ""]
    for title, key in (("By instrument", "by_instrument"), ("By side", "by_side"), ("By exit reason", "by_exit_reason")):
        L.append(title)
        for k, v in rev[key].items():
            L.append("  %-10s n=%-3d net %+.2fR win %.0f%%" % (k, v["n"], v["net_r"], 100 * v["win_rate"]))
        L.append("")
    L.append("Flags")
    L += ["  " + f for f in rev["flags"]] or ["  none"]
    if rev["lessons"]:
        L += ["", "Lessons recorded"] + ["  %s [%s] %s" % x for x in rev["lessons"]]
    return "\n".join(L) + "\n"
