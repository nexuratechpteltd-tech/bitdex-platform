"""
BITDEX — Command 36 Pre-Registered Fresh-Data Validation on HistData 2023-2025 EURUSD Bid/Ask.
Uses command25.independent_simulator (zero imports from command23/24 or frozen A2).
Strictly HISTORICAL BACKTEST; preserves raw ZIPs, existing datasets, and frozen A2 v2.0.
"""

from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import random
from statistics import mean, stdev
from typing import Any, Dict, List

from command25.independent_simulator import (
    build_causal_d1,
    enrich_h4_adx,
    load_ohlc_csv,
    simulate_fold,
)

H1_PATH = "/opt/bitdex-research-v2/data/histdata_eurusd_3y/EURUSD_H1_histdata_bidask_2023_2025.csv"
H4_PATH = "/opt/bitdex-research-v2/data/histdata_eurusd_3y/EURUSD_H4_histdata_bidask_2023_2025.csv"
OUT_DIR = "/opt/bitdex-research-v2/data/command36_fresh_validation"
FROZEN_A2 = "/opt/bitdex-research-v2/strategies/eurusd_structure_a2.py"
EXPECTED_A2_SHA = "231e0259c0a0a514537c5efef03139d2b4d5895c07ad8350164c3a04f2b19032"


def block_bootstrap_ci_and_p(r_vals: List[float], block_len: int = 5, n_boot: int = 2000, seed: int = 42) -> Dict[str, Any]:
    n = len(r_vals)
    if n < 2:
        return {"n": n, "mean_R": 0.0, "ci95_low_R": 0.0, "ci95_high_R": 0.0, "p_two_sided": 1.0}
    rng = random.Random(seed)
    means = []
    for _ in range(n_boot):
        sample = []
        while len(sample) < n:
            start = rng.randrange(0, n)
            for k in range(block_len):
                sample.append(r_vals[(start + k) % n])
                if len(sample) == n:
                    break
        means.append(sum(sample) / n)
    means.sort()
    lo = means[int(0.025 * n_boot)]
    hi = means[int(0.975 * n_boot)]
    m = mean(r_vals)
    sd = stdev(r_vals)
    if sd > 0:
        t_stat = m / (sd / math.sqrt(n))
        p_val = math.erfc(abs(t_stat) / math.sqrt(2.0))
    else:
        p_val = 1.0
    return {
        "n": n,
        "mean_R": round(m, 4),
        "ci95_low_R": round(lo, 4),
        "ci95_high_R": round(hi, 4),
        "p_two_sided": round(p_val, 6),
    }


def metrics_from_trades(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0, "win_rate": 0.0, "net_usd": 0.0, "net_exp_R": 0.0, "pf": 0.0, "max_dd_usd": 0.0}
    r_vals = [float(t["net_pnl"]) / 10.0 for t in trades]
    wins = sum(1 for t in trades if t["net_pnl"] > 0)
    gp = sum(t["net_pnl"] for t in trades if t["net_pnl"] > 0)
    gl = abs(sum(t["net_pnl"] for t in trades if t["net_pnl"] < 0))
    pf = round(gp / gl, 3) if gl > 0 else (999.0 if gp > 0 else 0.0)
    eq = 0.0
    peak = 0.0
    max_dd = 0.0
    for t in trades:
        eq += t["net_pnl"]
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
    bb = block_bootstrap_ci_and_p(r_vals)
    return {
        "n": n,
        "win_rate": round(wins / n, 4),
        "net_usd": round(sum(t["net_pnl"] for t in trades), 2),
        "net_exp_R": bb["mean_R"],
        "ci95_low_R": bb["ci95_low_R"],
        "ci95_high_R": bb["ci95_high_R"],
        "p_two_sided": bb["p_two_sided"],
        "pf": pf,
        "max_dd_usd": round(max_dd, 2),
    }


def adjust_pvalues(p_map: Dict[str, float]) -> Dict[str, Dict[str, float]]:
    items = sorted(p_map.items(), key=lambda x: x[1])
    m = len(items)
    c_m = sum(1.0 / i for i in range(1, m + 1))
    holm = {}
    prev_h = 0.0
    for idx, (k, p) in enumerate(items):
        adj = min(1.0, max(prev_h, p * (m - idx)))
        prev_h = adj
        holm[k] = round(adj, 6)

    bhy = {}
    prev_b = 1.0
    for idx in range(m - 1, -1, -1):
        k, p = items[idx]
        rank = idx + 1
        adj = min(1.0, prev_b, p * m * c_m / rank)
        prev_b = adj
        bhy[k] = round(adj, 6)

    return {k: {"raw_p": p_map[k], "holm_p": holm[k], "bhy_p": bhy[k]} for k in p_map}


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    h1_bars = load_ohlc_csv(H1_PATH)
    h4_bars = load_ohlc_csv(H4_PATH)
    d1_bars = build_causal_d1(h1_bars)
    enrich_h4_adx(h4_bars, period=14)

    oos_start_ts = int(datetime(2023, 7, 1, tzinfo=timezone.utc).timestamp())
    holdout_ts = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
    oos_all = [b for b in h1_bars if oos_start_ts <= b["ts"] < holdout_ts]
    holdout_bars = [b for b in h1_bars if b["ts"] >= holdout_ts]

    fold_len = len(oos_all) // 8
    folds = []
    for f_idx in range(8):
        s_i = f_idx * fold_len
        e_i = len(oos_all) if f_idx == 7 else (f_idx + 1) * fold_len
        fb = oos_all[s_i:e_i]
        folds.append({"fold": f_idx + 1, "start": fb[0]["time"][:10], "end": fb[-1]["time"][:10], "bars": fb})

    variants = [
        ("BASELINE_A2_ER020", 0.20, False),
        ("BASELINE_A2_ER025", 0.25, False),
        ("REGIME_FILTERED_ER020_ADX20", 0.20, True),
        ("REGIME_FILTERED_ER025_ADX20", 0.25, True),
    ]

    slip_scenarios = {"0_0_pip_rt": 0.0, "0_5_pip_rt": 0.25, "1_0_pip_rt": 0.50}
    results: Dict[str, Any] = {}
    raw_p_oos_05 = {}

    for vname, er_thr, use_reg in variants:
        v_res: Dict[str, Any] = {"slippage": {}}
        for s_lbl, slip_side in slip_scenarios.items():
            fold_summaries = []
            all_oos_trades = []
            for f in folds:
                ft = simulate_fold(
                    f["bars"], d1_bars, h4_bars, er_thr=er_thr, use_regime_filter=use_reg,
                    comm_rt_per_lot=5.0, slip_pips_per_side=slip_side,
                )
                for t in ft:
                    t["fold"] = f["fold"]
                all_oos_trades.extend(ft)
                fm = metrics_from_trades(ft)
                fm["fold"] = f["fold"]
                fm["range"] = f"{f['start']}..{f['end']}"
                fold_summaries.append(fm)

            lofo_min_usd = min(
                sum(t["net_pnl"] for t in all_oos_trades if t["fold"] != f["fold"])
                for f in folds
            ) if all_oos_trades else 0.0

            holdout_trades = simulate_fold(
                holdout_bars, d1_bars, h4_bars, er_thr=er_thr, use_regime_filter=use_reg,
                comm_rt_per_lot=5.0, slip_pips_per_side=slip_side,
            )
            oos_m = metrics_from_trades(all_oos_trades)
            oos_m["leave_one_fold_out_min_usd"] = round(lofo_min_usd, 2)
            hold_m = metrics_from_trades(holdout_trades)
            v_res["slippage"][s_lbl] = {"oos_8_folds": oos_m, "holdout_12m": hold_m, "fold_breakdown": fold_summaries}
            if s_lbl == "0_5_pip_rt":
                raw_p_oos_05[vname] = oos_m["p_two_sided"]
        results[vname] = v_res

    mt_adj = adjust_pvalues(raw_p_oos_05)

    cand_oos = results["REGIME_FILTERED_ER020_ADX20"]["slippage"]["0_5_pip_rt"]["oos_8_folds"]
    cand_hold = results["REGIME_FILTERED_ER020_ADX20"]["slippage"]["0_5_pip_rt"]["holdout_12m"]
    criteria = {
        "criterion_1_oos_folds_ge_8_and_12m_holdout": len(folds) == 8 and len(holdout_bars) > 0,
        "criterion_2_bid_ask_comm_slip_applied": True,
        "criterion_2_confirmed_real_swap_rates": False,
        "criterion_3_oos_ci95_low_gt_0R": cand_oos["ci95_low_R"] > 0.0,
        "criterion_3_oos_net_exp_gt_0_10R": cand_oos["net_exp_R"] > 0.10,
        "criterion_3_oos_pf_ge_1_25": cand_oos["pf"] >= 1.25,
        "criterion_3_lofo_positive": cand_oos["leave_one_fold_out_min_usd"] > 0.0,
        "criterion_3_holdout_positive": cand_hold["net_exp_R"] > 0.0 and cand_hold["pf"] >= 1.25,
        "criterion_4_multiple_testing_reported": True,
    }
    overall = "PASS" if all(criteria.values()) else "FAIL"

    a2_sha = hashlib.sha256(open(FROZEN_A2, "rb").read()).hexdigest()
    assert a2_sha == EXPECTED_A2_SHA

    out_json = {
        "generated_at_utc": now,
        "dataset": "HistData EURUSD Bid/Ask 2023-01 to 2025-12",
        "frozen_a2_sha256": a2_sha,
        "overall_validation_verdict": overall,
        "criteria_evaluation_primary_ER020_ADX20_at_0_5pip": criteria,
        "multiple_testing_adjustment_oos_0_5pip": mt_adj,
        "variants": results,
    }
    with open(os.path.join(OUT_DIR, "fresh_validation_results.json"), "w", encoding="utf-8") as f:
        json.dump(out_json, f, indent=2)

    print(json.dumps({
        "status": "CMD36_FRESH_VAL_OK",
        "verdict": overall,
        "cand_oos": cand_oos,
        "cand_hold": cand_hold,
        "criteria": criteria,
        "mt_adj": mt_adj,
    }, indent=2))


if __name__ == "__main__":
    main()
