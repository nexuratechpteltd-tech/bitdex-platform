"""Completely independent, stdlib-only EURUSD simulator for Command 25 forensic audit.

Zero imports from command23, command24, strategies.eurusd_structure_a2, or backtesting.*.
"""
import bisect
import csv
from datetime import datetime, timedelta, timezone
import math
from typing import Any, Dict, List, Optional, Tuple


def parse_utc_ts(ts_str: str) -> int:
    s = ts_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.astimezone(timezone.utc).timestamp())


def load_ohlc_csv(path: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({
                "time": r["time"],
                "ts": parse_utc_ts(r["time"]),
                "bid_open": float(r["bid_open"]),
                "bid_high": float(r["bid_high"]),
                "bid_low": float(r["bid_low"]),
                "bid_close": float(r["bid_close"]),
                "ask_open": float(r["ask_open"]),
                "ask_high": float(r["ask_high"]),
                "ask_low": float(r["ask_low"]),
                "ask_close": float(r["ask_close"]),
            })
    return rows


def build_causal_d1(h1_bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for b in h1_bars:
        day = datetime.fromtimestamp(b["ts"], tz=timezone.utc).strftime("%Y-%m-%d")
        buckets.setdefault(day, []).append(b)
    d1: List[Dict[str, Any]] = []
    for day in sorted(buckets.keys()):
        grp = buckets[day]
        day_start_ts = int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
        d1.append({
            "day": day,
            "ts": day_start_ts,
            "close_ts": day_start_ts + 86400,
            "close": grp[-1]["bid_close"],
        })
    # EMA(50) & ER(20)
    alpha = 2.0 / 51.0
    ema = d1[0]["close"]
    for i, row in enumerate(d1):
        c = row["close"]
        if i > 0:
            ema = alpha * c + (1.0 - alpha) * ema
        row["ema50"] = ema
        if i >= 20:
            chg = abs(c - d1[i - 20]["close"])
            path = sum(abs(d1[k]["close"] - d1[k - 1]["close"]) for k in range(i - 19, i + 1))
            row["er20"] = (chg / path) if path > 0 else 0.0
        else:
            row["er20"] = 0.0
    return d1


def enrich_h4_adx(h4_bars: List[Dict[str, Any]], period: int = 14) -> None:
    n = len(h4_bars)
    tr = [0.0] * n
    pdm = [0.0] * n
    ndm = [0.0] * n
    for i in range(1, n):
        h_i, l_i = h4_bars[i]["bid_high"], h4_bars[i]["bid_low"]
        h_p, l_p, c_p = h4_bars[i - 1]["bid_high"], h4_bars[i - 1]["bid_low"], h4_bars[i - 1]["bid_close"]
        tr[i] = max(h_i - l_i, abs(h_i - c_p), abs(l_i - c_p))
        up = h_i - h_p
        dn = l_p - l_i
        pdm[i] = up if (up > dn and up > 0) else 0.0
        ndm[i] = dn if (dn > up and dn > 0) else 0.0
        h4_bars[i]["adx14"] = None
        h4_bars[i]["close_ts"] = h4_bars[i]["ts"] + 14400
    h4_bars[0]["adx14"] = None
    h4_bars[0]["close_ts"] = h4_bars[0]["ts"] + 14400

    atr_s = sum(tr[1:period + 1])
    pdm_s = sum(pdm[1:period + 1])
    ndm_s = sum(ndm[1:period + 1])
    dx_list: List[Tuple[int, float]] = []
    for i in range(period, n):
        if i > period:
            atr_s = atr_s - (atr_s / period) + tr[i]
            pdm_s = pdm_s - (pdm_s / period) + pdm[i]
            ndm_s = ndm_s - (ndm_s / period) + ndm[i]
        if atr_s <= 0:
            dx = 0.0
        else:
            pdi = 100.0 * (pdm_s / atr_s)
            ndi = 100.0 * (ndm_s / atr_s)
            dx = 100.0 * abs(pdi - ndi) / (pdi + ndi) if (pdi + ndi) > 0 else 0.0
        dx_list.append((i, dx))

    if len(dx_list) >= period:
        adx_val = sum(x[1] for x in dx_list[:period]) / period
        h4_bars[dx_list[period - 1][0]]["adx14"] = adx_val
        for idx_b, dx in dx_list[period:]:
            adx_val = ((adx_val * (period - 1)) + dx) / period
            h4_bars[idx_b]["adx14"] = adx_val


def _percentile_linear(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (q / 100.0) * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (pos - lo) * (sorted_vals[hi] - sorted_vals[lo])


def _add_months(dt: datetime, months: int) -> datetime:
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    d = min(dt.day, [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1])
    return dt.replace(year=y, month=m, day=d)


def generate_independent_folds(h1_bars: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    end_dt = datetime.fromtimestamp(h1_bars[-1]["ts"], tz=timezone.utc)
    holdout_start_dt = _add_months(end_dt, -6)
    cur_dt = datetime.fromtimestamp(h1_bars[0]["ts"], tz=timezone.utc)
    folds = []
    f_idx = 1
    while True:
        tr_end = _add_months(cur_dt, 12)
        oos_start = tr_end + timedelta(days=7)
        oos_end = _add_months(oos_start, 6)
        if oos_end > holdout_start_dt:
            break
        o0, o1 = int(oos_start.timestamp()), int(oos_end.timestamp())
        oos_bars = [b for b in h1_bars if o0 <= b["ts"] < o1]
        folds.append({
            "fold": f_idx,
            "oos_start": oos_start.strftime("%Y-%m-%d"),
            "oos_bars": oos_bars,
        })
        cur_dt = _add_months(cur_dt, 6)
        f_idx += 1
    h0 = int(holdout_start_dt.timestamp())
    holdout_bars = [b for b in h1_bars if b["ts"] >= h0]
    return folds, holdout_bars


def simulate_fold(
    oos_bars: List[Dict[str, Any]],
    d1_bars: List[Dict[str, Any]],
    h4_bars: List[Dict[str, Any]],
    er_thr: float,
    use_regime_filter: bool,
    adx_min: float = 20.0,
    cooldown_bars: int = 6,
    comm_rt_per_lot: float = 5.0,
    slip_pips_per_side: float = 0.2,
    risk_budget_usd: float = 10.0,
) -> List[Dict[str, Any]]:
    d1_close_ts = [x["close_ts"] for x in d1_bars]
    h4_close_ts = [x["close_ts"] for x in h4_bars]
    slip_px = slip_pips_per_side * 0.0001

    trades: List[Dict[str, Any]] = []
    open_pos: Optional[Dict[str, Any]] = None
    cooldown_left = 0
    last_leg_id: Optional[str] = None

    for i in range(1, len(oos_bars)):
        bar = oos_bars[i]
        # 1. Exit check on bar i
        if open_pos is not None:
            side = open_pos["side"]
            sl, tp = open_pos["sl"], open_pos["tp"]
            reason = None
            raw_exit = None
            if side == "BUY":
                if bar["bid_open"] <= sl:
                    reason, raw_exit = "SL_GAP", bar["bid_open"]
                elif bar["bid_low"] <= sl:
                    reason, raw_exit = "SL", sl
                elif bar["bid_high"] >= tp:
                    reason, raw_exit = "TP", tp
            else:
                if bar["ask_open"] >= sl:
                    reason, raw_exit = "SL_GAP", bar["ask_open"]
                elif bar["ask_high"] >= sl:
                    reason, raw_exit = "SL", sl
                elif bar["ask_low"] <= tp:
                    reason, raw_exit = "TP", tp
            if reason is not None:
                exit_px = (raw_exit - slip_px) if side == "BUY" else (raw_exit + slip_px)
                d = 1.0 if side == "BUY" else -1.0
                gross = round(d * (exit_px - open_pos["entry_price"]) * open_pos["lots"] * 100000.0, 4)
                comm = round(-comm_rt_per_lot * open_pos["lots"], 4)
                net = round(gross + comm, 4)
                trades.append({
                    "side": side,
                    "lots": open_pos["lots"],
                    "entry_time": open_pos["entry_time"],
                    "exit_time": bar["time"],
                    "entry_price": round(open_pos["entry_price"], 6),
                    "exit_price": round(exit_px, 6),
                    "planned_risk_usd": open_pos["planned_risk_usd"],
                    "gross_pnl": gross,
                    "commission": comm,
                    "net_pnl": net,
                    "exit_reason": reason,
                    "adx14_at_entry": open_pos["adx14_at_entry"],
                    "atr_pct_rank_at_entry": open_pos["atr_pct_rank_at_entry"],
                })
                open_pos = None
                if "SL" in reason:
                    cooldown_left = cooldown_bars
                continue

        # 2. Signal check on closed bar i-1, execute on bar i open
        if open_pos is None:
            if cooldown_left > 0:
                cooldown_left -= 1
                continue
            sig_idx = i - 1
            if sig_idx < 250:
                continue
            sig_bar = oos_bars[sig_idx]
            t_now = sig_bar["ts"] + 3600
            nd = bisect.bisect_right(d1_close_ts, t_now)
            nh = bisect.bisect_right(h4_close_ts, t_now)
            if nd < 60 or nh < 35:
                continue

            h4_adx = h4_bars[nh - 1]["adx14"]
            if use_regime_filter and (h4_adx is None or h4_adx < adx_min):
                continue

            # H1 ATR14 & trailing percentile rank
            win_len = 250 if use_regime_filter else 500
            h1_win = oos_bars[max(0, sig_idx - win_len):sig_idx + 1]
            ranges = [b["bid_high"] - b["bid_low"] for b in h1_win]
            cur_atr = sum(ranges[-14:]) / 14.0
            sr = sorted(ranges)
            lo_p, hi_p = (30, 85) if use_regime_filter else (20, 90)
            if not (_percentile_linear(sr, lo_p) <= cur_atr <= _percentile_linear(sr, hi_p)):
                continue
            atr_rank = round(100.0 * sum(1 for x in ranges if x <= cur_atr) / len(ranges), 2)

            d_row, d_prev = d1_bars[nd - 1], d1_bars[nd - 11]
            if d_row["er20"] < er_thr:
                continue
            bull_d1 = d_row["close"] > d_row["ema50"] and d_row["ema50"] > d_prev["ema50"]
            bear_d1 = d_row["close"] < d_row["ema50"] and d_row["ema50"] < d_prev["ema50"]
            if not (bull_d1 or bear_d1):
                continue

            h4_win = h4_bars[max(0, nh - 40):nh]
            imp_hi = max(x["bid_high"] for x in h4_win)
            imp_lo = min(x["bid_low"] for x in h4_win)
            rng = imp_hi - imp_lo
            if rng <= 0:
                continue
            last_h4_c = h4_win[-1]["bid_close"]
            c = sig_bar["bid_close"]
            leg_id = f"{'L' if bull_d1 else 'S'}_{round(imp_lo, 4)}_{round(imp_hi, 4)}"
            if leg_id == last_leg_id:
                continue

            sig = None
            if bull_d1 and last_h4_c > imp_lo:
                pb_top, pb_bot = imp_hi - 0.38 * rng, imp_hi - 0.62 * rng
                prev6_hi = max(b["bid_high"] for b in oos_bars[sig_idx - 6:sig_idx])
                if pb_bot <= c <= pb_top * 1.003 and c > prev6_hi:
                    pb_low = min(b["bid_low"] for b in oos_bars[sig_idx - 12:sig_idx + 1])
                    sl = min(pb_low - 0.5 * cur_atr, c - 1.2 * cur_atr)
                    if 0 < (c - sl) * 10000.0 <= 45.0:
                        last_leg_id = leg_id
                        sig = ("BUY", sl, c + 2.0 * (c - sl))
            elif bear_d1 and last_h4_c < imp_hi:
                pb_bot, pb_top = imp_lo + 0.38 * rng, imp_lo + 0.62 * rng
                prev6_lo = min(b["bid_low"] for b in oos_bars[sig_idx - 6:sig_idx])
                if pb_bot * 0.997 <= c <= pb_top and c < prev6_lo:
                    pb_high = max(b["bid_high"] for b in oos_bars[sig_idx - 12:sig_idx + 1])
                    sl = max(pb_high + 0.5 * cur_atr, c + 1.2 * cur_atr)
                    if 0 < (sl - c) * 10000.0 <= 45.0:
                        last_leg_id = leg_id
                        sig = ("SELL", sl, c - 2.0 * (sl - c))

            if sig is not None:
                side, sl, tp = sig
                entry_px = (bar["ask_open"] + slip_px) if side == "BUY" else (bar["bid_open"] - slip_px)
                risk_dist = abs(entry_px - sl)
                if risk_dist > 0:
                    lots = round(math.floor((risk_budget_usd / (risk_dist * 100000.0)) / 0.01 + 1e-9) * 0.01, 2)
                    if lots >= 0.01:
                        open_pos = {
                            "side": side,
                            "lots": lots,
                            "entry_time": bar["time"],
                            "entry_price": entry_px,
                            "sl": sl,
                            "tp": tp,
                            "planned_risk_usd": round(lots * risk_dist * 100000.0, 4),
                            "adx14_at_entry": round(float(h4_adx), 2) if h4_adx is not None else None,
                            "atr_pct_rank_at_entry": atr_rank,
                        }
    return trades
