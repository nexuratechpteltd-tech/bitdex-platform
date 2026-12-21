#!/usr/bin/env python3
"""
BITDEX Command 51 — Read-Only Upstream Provenance, Quote-Gap & Reconnect Recovery Audit.
Does NOT modify spread_recorder.db, raw_daily/*.jsonl, or bitdex-spread-recorder.service.
"""

from __future__ import annotations
from datetime import datetime, timezone
import json
import os
import sqlite3
from typing import Any, Dict, List

DB_PATH = "/opt/bitdex-research-v2/data/spread_recorder/spread_recorder.db"
SPECS_PATH = "/opt/bitdex-research-v2/data/financing/contract_specifications.json"
INSTRUMENTS = ("AUDUSD", "EURUSD", "GBPUSD", "USDJPY", "XAUUSD")


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def run_audit() -> Dict[str, Any]:
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    specs = json.load(open(SPECS_PATH, "r", encoding="utf-8"))

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    try:
        conn_events = [
            dict(r)
            for r in conn.execute("SELECT id, event_type, detail, recorded_at_utc FROM connection_events ORDER BY id").fetchall()
        ]

        samples: Dict[str, Any] = {}
        for inst in ("EURUSD", "GBPUSD", "USDJPY"):
            samples[inst] = {
                "zero_spread": [
                    dict(r) for r in conn.execute(
                        "SELECT ts_utc, bid, ask, spread_abs, spread_pips, quality_flags FROM raw_quotes WHERE instrument=? AND bid=ask ORDER BY id DESC LIMIT 2",
                        (inst,),
                    ).fetchall()
                ],
                "positive_spread": [
                    dict(r) for r in conn.execute(
                        "SELECT ts_utc, bid, ask, spread_abs, spread_pips, quality_flags FROM raw_quotes WHERE instrument=? AND bid<ask ORDER BY id DESC LIMIT 2",
                        (inst,),
                    ).fetchall()
                ],
            }

        gaps_by_inst: Dict[str, Any] = {}
        for inst in INSTRUMENTS:
            rows = conn.execute(
                "SELECT ts_utc, ts_epoch_ms FROM raw_quotes WHERE instrument=? ORDER BY id",
                (inst,),
            ).fetchall()
            active_gaps: List[Dict[str, Any]] = []
            weekend_gaps: List[Dict[str, Any]] = []
            for i in range(1, len(rows)):
                dt_s = (rows[i]["ts_epoch_ms"] - rows[i - 1]["ts_epoch_ms"]) / 1000.0
                if dt_s >= 6 * 3600:
                    weekend_gaps.append({
                        "start_utc": rows[i - 1]["ts_utc"],
                        "end_utc": rows[i]["ts_utc"],
                        "gap_seconds": round(dt_s, 3),
                    })
                elif dt_s > 120.0:
                    active_gaps.append({
                        "start_utc": rows[i - 1]["ts_utc"],
                        "end_utc": rows[i]["ts_utc"],
                        "gap_seconds": round(dt_s, 3),
                    })
            active_gaps.sort(key=lambda x: x["gap_seconds"], reverse=True)
            gaps_by_inst[inst] = {
                "largest_active_gap": active_gaps[0] if active_gaps else None,
                "top_5_active_gaps_gt_120s": active_gaps[:5],
                "active_gaps_gt_120s_count": len(active_gaps),
                "weekend_gaps_ge_6h": weekend_gaps,
            }
    finally:
        conn.rollback()
        conn.close()

    # Correlate RECONNECT_ERROR bursts -> CONNECTED
    bursts: List[Dict[str, Any]] = []
    cur_burst: Optional[Dict[str, Any]] = None
    for ev in conn_events:
        et = ev["event_type"]
        if et == "RECONNECT_ERROR":
            if cur_burst is None:
                cur_burst = {
                    "first_error_utc": ev["recorded_at_utc"],
                    "last_error_utc": ev["recorded_at_utc"],
                    "error_count": 1,
                    "first_detail": ev["detail"][:100],
                }
            else:
                cur_burst["last_error_utc"] = ev["recorded_at_utc"]
                cur_burst["error_count"] += 1
        elif et == "CONNECTED":
            if cur_burst is not None:
                rec_s = (parse_ts(ev["recorded_at_utc"]) - parse_ts(cur_burst["first_error_utc"])).total_seconds()
                cur_burst["recovered_at_utc"] = ev["recorded_at_utc"]
                cur_burst["recovery_latency_s"] = round(rec_s, 3)
                bursts.append(cur_burst)
                cur_burst = None
    if cur_burst is not None:
        cur_burst["recovered_at_utc"] = None
        cur_burst["recovery_latency_s"] = None
        bursts.append(cur_burst)

    # Specs summary
    spec_summary = {}
    for inst in INSTRUMENTS:
        s = specs["instruments"][inst]
        spec_summary[inst] = {
            "source": SPECS_PATH,
            "retrieved_at_utc": specs["retrieved_at_utc"],
            "point_digits": s["point_digits"],
            "point_size": s["point_size"],
            "pip_size": s["pip_size"],
            "tick_size": s["tick_size"],
        }

    return {
        "generated_at_utc": now_str,
        "raw_ws_frames_retained_for_valid_quotes": False,
        "spec_summary": spec_summary,
        "xauusd_recalculation": {
            "raw_spread_0_06_usd": {"points_at_0_001": 60.0, "pips_at_0_01": 6.0},
            "raw_spread_0_07_usd": {"points_at_0_001": 70.0, "pips_at_0_01": 7.0},
        },
        "samples": samples,
        "gaps_by_instrument": gaps_by_inst,
        "reconnect_bursts_count": len(bursts),
        "reconnect_bursts": bursts,
        "total_reconnect_errors": sum(b["error_count"] for b in bursts),
        "unrecovered_bursts": [b for b in bursts if b["recovered_at_utc"] is None],
    }


if __name__ == "__main__":
    print(json.dumps(run_audit(), indent=2))
