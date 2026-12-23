#!/usr/bin/env python3
"""T-S2 / SH-4: replay the Engine A development window through the shadow harness and compare it with the 122-trade
reference file. Development rows only (<= 2023-12-31); refuses anything later. Writes only under --out-dir.
Usage: python replay_engine_a.py --bars-dir DIR --ref TRADES.json --out-dir NEW_DIR [--proposed-limits]"""
import argparse, csv, json, os, sys
from datetime import datetime, timezone

DEV_END = "2023-12-31T23:59:59+00:00"
SYMS = ["EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD", "USDCHF", "NZDUSD", "XAUUSD", "BTCUSD", "ETHUSD"]
GROUP = {"EURUSD": "usd_quoted_fx", "GBPUSD": "usd_quoted_fx", "AUDUSD": "usd_quoted_fx", "NZDUSD": "usd_quoted_fx",
         "USDJPY": "usd_base_fx", "USDCAD": "usd_base_fx", "USDCHF": "usd_base_fx", "XAUUSD": "gold",
         "BTCUSD": "crypto", "ETHUSD": "crypto"}
CONTRACT = {"XAUUSD": 100.0, "BTCUSD": 1.0, "ETHUSD": 1.0}


def load_bars(path, sym, Bar):
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            if r["time"] > DEV_END:
                raise SystemExit("refusing: row after development end in " + path)
            t = datetime.fromisoformat(r["time"]).astimezone(timezone.utc).timestamp()
            out.append(Bar(sym, t, 86400.0, float(r["bid_open"]), float(r["bid_high"]), float(r["bid_low"]),
                           float(r["bid_close"]), float(r["ask_open"]), True, float(r["ask_high"]), float(r["ask_close"])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars-dir", required=True); ap.add_argument("--ref", required=True)
    ap.add_argument("--out-dir", required=True); ap.add_argument("--src-root", required=True)
    ap.add_argument("--strategy-file", required=True); ap.add_argument("--proposed-limits", action="store_true")
    a = ap.parse_args()
    sys.path.insert(0, a.src_root)
    from bitdex_demo.shadow import Shadow, SimClock, Bar, sha256_file
    from bitdex_demo.shadow.engine_a import EngineAStrategy, FROZEN_STRATEGY_SHA256
    from bitdex_demo.risk import RiskManager
    if os.path.exists(a.out_dir):
        raise SystemExit("out-dir must not exist")
    os.makedirs(a.out_dir)
    if sha256_file(a.strategy_file) != FROZEN_STRATEGY_SHA256:
        raise SystemExit("strategy file is not the frozen Engine A")
    bars = {s: load_bars(os.path.join(a.bars_dir, s + "_D1_dev.csv"), s, Bar) for s in SYMS}
    # contract value: USD-quoted instruments are exact; USD-base pairs use the contract size with a per-decision conversion
    inst = {}
    for s in SYMS:
        if s in CONTRACT: cv = CONTRACT[s]
        else: cv = 100000.0
        inst[s] = {"group": GROUP[s], "contract_value": cv, "lot_step": 0.01, "min_lot": 0.10 if s == "ETHUSD" else 0.01}
        if not s.endswith("USD"):          # USD-base pairs: USD per price unit = contract size / stop price (RM-2, DEV-07)
            inst[s]["usd_conversion"] = "divide_by_stop_price"
    big = 1e9
    cfg = {"strategies": ["engine_a"], "instruments": inst, "risk_per_trade_usd": 50,
           "portfolio_cap_usd": big, "group_caps_usd": {g: big for g in set(GROUP.values())},
           "daily_loss_limit_r": 6 if a.proposed_limits else big, "drawdown_halt_r": 40 if a.proposed_limits else big,
           "price_staleness_s": 30}
    cp = os.path.join(a.out_dir, "risk_config.json")
    with open(cp, "w") as f: json.dump(cfg, f)
    os.chmod(cp, 0o640)

    class Kill:
        def verdict(self):
            class V: tripped = False
            return V()
    clock = SimClock()
    kill = Kill()
    rm = RiskManager(cp, os.path.join(a.out_dir, "risk"), kill, os.path.join(a.out_dir, "halt.flag"), clock=clock)
    sh = Shadow(rm, kill, os.path.join(a.out_dir, "shadow"), EngineAStrategy(), "engine_a", a.strategy_file, clock,
                calendar=lambda inst, prev: None)
    status = sh.replay(bars)
    trades = sh.book["trades"]
    ref = json.load(open(a.ref))
    def ep(s): return datetime.fromisoformat(s).astimezone(timezone.utc).timestamp()
    R = {(t["symbol"], ep(t["entry_time"])): t for t in ref}
    M = {(t["instrument"], t["entry_t"]): t for t in trades}
    rep = {"status": status, "proposed_limits": a.proposed_limits, "n_ref": len(R), "n_shadow": len(M),
           "same_trade_set": set(R) == set(M), "missing_in_shadow": sorted(str(k) for k in set(R) - set(M)),
           "extra_in_shadow": sorted(str(k) for k in set(M) - set(R)), "mismatches": [], "lots_diff": [],
           "max_price_abs_diff": 0.0}
    for k in sorted(set(R) & set(M)):
        r, m = R[k], M[k]
        dirn = "LONG" if r["direction"] == "BUY" else "SHORT"
        d = max(abs(r["entry_price"] - m["entry_price"]), abs(r["exit_price"] - m["exit_price"]))
        rep["max_price_abs_diff"] = max(rep["max_price_abs_diff"], d)
        # the reference file stores prices rounded to 8 decimals, so a difference up to 5e-9 is rounding, not a mismatch
        bad = []
        if dirn != m["direction"]: bad.append("direction")
        if ep(r["exit_time"]) != m["exit_t"]: bad.append("exit_time")
        if d > 1e-8: bad.append("price")
        if abs(float(m["size"]) - r["lots"]) > 1e-12:
            rep["lots_diff"].append({"symbol": k[0], "entry_time": r["entry_time"], "ref_lots": r["lots"], "shadow_lots": m["size"]})
        if bad: rep["mismatches"].append({"symbol": k[0], "entry_time": r["entry_time"], "fields": bad, "price_abs_diff": d})
    rep["lots_diff_symbols"] = sorted({x["symbol"] for x in rep["lots_diff"]})
    rep["n_lots_diff"] = len(rep["lots_diff"])
    usd_quote = {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "XAUUSD", "BTCUSD", "ETHUSD"}
    rep["lots_diff_in_usd_quoted_instruments"] = [x for x in rep["lots_diff"] if x["symbol"] in usd_quote]
    rep["result"] = "PASS" if (status == "DONE" and rep["same_trade_set"] and not rep["mismatches"]
                               and not rep["lots_diff_in_usd_quoted_instruments"]) else "FAIL"
    json.dump(rep, open(os.path.join(a.out_dir, "ts2_result.json"), "w"), indent=1, sort_keys=True)
    print(json.dumps({k: rep[k] for k in ("status", "n_ref", "n_shadow", "same_trade_set", "n_lots_diff", "lots_diff_symbols", "max_price_abs_diff", "result")}))
    print("mismatches", len(rep["mismatches"]), rep["mismatches"][:5]); print("missing", rep["missing_in_shadow"][:5], "extra", rep["extra_in_shadow"][:5])

if __name__ == "__main__":
    main()
