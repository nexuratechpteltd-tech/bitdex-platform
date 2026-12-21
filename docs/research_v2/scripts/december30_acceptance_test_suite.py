#!/usr/bin/env python3
"""
BITDEX Phase 0.1 — December 30, 2026 Executable Acceptance Test Suite.
Read-only evaluation against spread_recorder.db and raw_daily/quotes_*.jsonl.
Returns ACCEPTED or NOT_ACCEPTED (never ACCEPTED before 2026-12-30T20:05:45Z).
"""

from __future__ import annotations
import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional

MATURITY_UTC = "2026-12-30T20:05:45Z"
START_UTC = "2026-12-16T20:05:45Z"
EXPECTED_INSTRUMENTS = ("AUDUSD", "EURUSD", "GBPUSD", "USDJPY", "XAUUSD")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def evaluate_acceptance(
    db_path: str = "/opt/bitdex-research-v2/data/spread_recorder/spread_recorder.db",
    raw_dir: str = "/opt/bitdex-research-v2/data/spread_recorder/raw_daily",
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    now_dt = now_utc or datetime.now(timezone.utc)
    now_str = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    maturity_dt = datetime.fromisoformat(MATURITY_UTC.replace("Z", "+00:00"))
    start_dt = datetime.fromisoformat(START_UTC.replace("Z", "+00:00"))
    elapsed_days = (now_dt - start_dt).total_seconds() / 86400.0

    failures: List[str] = []
    checks: Dict[str, Any] = {}

    # 1. Maturity timestamp & >= 14 complete days
    maturity_reached = now_dt >= maturity_dt and elapsed_days >= 14.0
    checks["maturity_and_14_days"] = {
        "now_utc": now_str,
        "maturity_utc": MATURITY_UTC,
        "elapsed_days": round(elapsed_days, 4),
        "passed": maturity_reached,
    }
    if not maturity_reached:
        failures.append("MATURITY_TIMESTAMP_NOT_REACHED")

    if not os.path.exists(db_path):
        failures.append("SQLITE_DB_MISSING")
        return {
            "decision": "NOT_ACCEPTED",
            "evaluated_at_utc": now_str,
            "failures": failures,
            "checks": checks,
        }

    # Read-only single-transaction SQLite snapshot
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    try:
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        total_raw = conn.execute("SELECT COUNT(*) FROM raw_quotes").fetchone()[0]
        total_rej = conn.execute("SELECT COUNT(*) FROM rejected_quotes").fetchone()[0]
        invalid_bid_ask = conn.execute(
            "SELECT COUNT(*) FROM raw_quotes WHERE bid <= 0 OR ask <= 0 OR bid > ask OR bid IS NULL OR ask IS NULL"
        ).fetchone()[0]

        inst_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT instrument, COUNT(*) AS cnt,
                       MIN(ts_utc) AS min_ts, MAX(ts_utc) AS max_ts,
                       SUM(CASE WHEN bid = ask THEN 1 ELSE 0 END) AS zero_spread_cnt,
                       SUM(CASE WHEN bid < ask THEN 1 ELSE 0 END) AS pos_spread_cnt,
                       MIN(spread_pips) AS min_pips,
                       MAX(spread_pips) AS max_pips,
                       AVG(spread_pips) AS mean_pips
                FROM raw_quotes
                GROUP BY instrument
                ORDER BY instrument
                """
            ).fetchall()
        ]
        day_rows = {
            r["day"]: r["cnt"]
            for r in conn.execute(
                "SELECT substr(ts_utc, 1, 10) AS day, COUNT(*) AS cnt FROM raw_quotes GROUP BY day ORDER BY day"
            ).fetchall()
        }
        manifests = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM daily_integrity_manifests ORDER BY partition_date_utc"
            ).fetchall()
        ]
        conn_events = {
            r["event_type"]: r["cnt"]
            for r in conn.execute(
                "SELECT event_type, COUNT(*) AS cnt FROM connection_events GROUP BY event_type"
            ).fetchall()
        }
        # Monotonicity check per instrument
        non_monotonic = 0
        for inst in EXPECTED_INSTRUMENTS:
            prev_ms = -1
            for r in conn.execute(
                "SELECT ts_epoch_ms FROM raw_quotes WHERE instrument = ? ORDER BY id",
                (inst,),
            ):
                ms = r[0]
                if ms < prev_ms:
                    non_monotonic += 1
                prev_ms = ms
    finally:
        conn.rollback()
        conn.close()

    # 2. Five-instrument coverage
    seen_insts = {r["instrument"] for r in inst_rows if r["cnt"] > 0}
    five_ok = set(EXPECTED_INSTRUMENTS).issubset(seen_insts)
    checks["five_instrument_coverage"] = {
        "expected": list(EXPECTED_INSTRUMENTS),
        "observed": sorted(seen_insts),
        "passed": five_ok,
    }
    if not five_ok:
        failures.append("MISSING_INSTRUMENT_COVERAGE")

    # 3. Daily continuity (weekdays / trading days)
    trading_days = sorted(day_rows.keys())
    checks["daily_data_continuity"] = {
        "days_with_quotes": trading_days,
        "day_count": len(trading_days),
        "passed": len(trading_days) >= 10,  # >=10 FX trading days in 14 calendar days
    }
    if len(trading_days) < 10:
        failures.append("INSUFFICIENT_TRADING_DAYS")

    # 4 & 5. Finalized daily manifest integrity & SHA256 matching
    today_str = now_dt.strftime("%Y-%m-%d")
    manifest_failures = []
    manifest_checked = 0
    for m in manifests:
        d = m["partition_date_utc"]
        if d < today_str:
            manifest_checked += 1
            if m.get("status") != "FINALIZED":
                manifest_failures.append(f"{d}:STATUS_{m.get('status')}")
            p = m["valid_jsonl_path"]
            if os.path.exists(p):
                actual = sha256_file(p)
                if actual != m["valid_jsonl_sha256"]:
                    manifest_failures.append(f"{d}:SHA256_MISMATCH")
            elif m["valid_jsonl_sha256"] != "FILE_NOT_PRESENT":
                manifest_failures.append(f"{d}:FILE_MISSING")
    manifest_ok = manifest_checked > 0 and len(manifest_failures) == 0
    checks["manifest_and_sha256_integrity"] = {
        "past_days_checked": manifest_checked,
        "failures": manifest_failures,
        "passed": manifest_ok,
    }
    if not manifest_ok:
        failures.append("MANIFEST_OR_SHA256_FAILED")

    # 6 & 13. JSONL vs SQLite quote count reconciliation & DB integrity
    jsonl_total = 0
    jsonl_by_day: Dict[str, int] = {}
    for p in sorted(glob.glob(os.path.join(raw_dir, "quotes_*.jsonl"))):
        day = os.path.basename(p).replace("quotes_", "").replace(".jsonl", "")
        with open(p, "rb") as f:
            cnt = sum(1 for line in f if line.strip())
        jsonl_by_day[day] = cnt
        jsonl_total += cnt

    reconcile_ok = (jsonl_total == total_raw) and (jsonl_by_day == day_rows) and (quick_check == "ok")
    checks["sqlite_jsonl_consistency"] = {
        "pragma_quick_check": quick_check,
        "sqlite_total_raw": total_raw,
        "jsonl_total": jsonl_total,
        "day_mismatch": {
            d: {"sqlite": day_rows.get(d, 0), "jsonl": jsonl_by_day.get(d, 0)}
            for d in sorted(set(day_rows) | set(jsonl_by_day))
            if day_rows.get(d, 0) != jsonl_by_day.get(d, 0)
        },
        "passed": reconcile_ok,
    }
    if not reconcile_ok:
        failures.append("SQLITE_JSONL_RECONCILIATION_FAILED")

    # 7. Bid/ask validity
    checks["bid_ask_validity"] = {"invalid_rows": invalid_bid_ask, "passed": invalid_bid_ask == 0}
    if invalid_bid_ask > 0:
        failures.append("INVALID_BID_ASK_ROWS")

    # 8. Timestamp monotonicity
    checks["timestamp_monotonicity"] = {"non_monotonic_count": non_monotonic, "passed": non_monotonic == 0}
    if non_monotonic > 0:
        failures.append("NON_MONOTONIC_TIMESTAMPS")

    # 9. Rejected quote rate < 0.1%
    denom = total_raw + total_rej
    rej_rate = (total_rej / denom) if denom > 0 else 0.0
    rej_ok = denom > 0 and rej_rate < 0.001
    checks["rejected_quote_rate"] = {
        "total_valid": total_raw,
        "total_rejected": total_rej,
        "rejected_rate": round(rej_rate, 6),
        "threshold": 0.001,
        "passed": rej_ok,
    }
    if not rej_ok:
        failures.append("REJECTED_RATE_EXCEEDED")

    # 10. Reconnection recovery
    connected_cnt = conn_events.get("CONNECTED", 0)
    reconn_ok = connected_cnt >= 1
    checks["reconnection_recovery"] = {"connection_events": conn_events, "passed": reconn_ok}
    if not reconn_ok:
        failures.append("NO_CONNECTION_EVENTS")

    # 11. Per-instrument spread distributions
    checks["spread_distributions"] = inst_rows

    decision = "ACCEPTED" if len(failures) == 0 else "NOT_ACCEPTED"
    return {
        "decision": decision,
        "evaluated_at_utc": now_str,
        "failures": failures,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="BITDEX December 30 Acceptance Test Suite")
    parser.add_argument("--db-path", default="/opt/bitdex-research-v2/data/spread_recorder/spread_recorder.db")
    parser.add_argument("--raw-dir", default="/opt/bitdex-research-v2/data/spread_recorder/raw_daily")
    parser.add_argument("--now-utc", default=None, help="Override UTC ISO timestamp for offline testing")
    args = parser.parse_args()

    now_dt = datetime.fromisoformat(args.now_utc.replace("Z", "+00:00")) if args.now_utc else None
    result = evaluate_acceptance(db_path=args.db_path, raw_dir=args.raw_dir, now_utc=now_dt)
    print(json.dumps(result, indent=2))
    return 0 if result["decision"] == "ACCEPTED" else 1


if __name__ == "__main__":
    sys.exit(main())
