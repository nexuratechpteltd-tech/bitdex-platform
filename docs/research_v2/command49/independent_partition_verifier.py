#!/usr/bin/env python3
"""
BITDEX Command 49 — Independent Read-Only Finalized-Partition Verifier.
Verifies FINALIZED partitions only (SHA256, SQLite vs JSONL count, duplicates, monotonicity, bid/ask validity)
and explicitly skips OPEN actively-appended partitions instead of treating them as finalized.
"""

from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import os
import sqlite3
from typing import Any, Dict, List

DB_PATH = "/opt/bitdex-research-v2/data/spread_recorder/spread_recorder.db"
RAW_DIR = "/opt/bitdex-research-v2/data/spread_recorder/raw_daily"
INSTRUMENTS = ("AUDUSD", "EURUSD", "GBPUSD", "USDJPY", "XAUUSD")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_verification() -> Dict[str, Any]:
    now_dt = datetime.now(timezone.utc)
    today_str = now_dt.strftime("%Y-%m-%d")

    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    try:
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        manifests = [
            dict(r)
            for r in conn.execute("SELECT * FROM daily_integrity_manifests ORDER BY partition_date_utc").fetchall()
        ]
        sql_by_day = {
            r["day"]: r["cnt"]
            for r in conn.execute(
                "SELECT substr(ts_utc, 1, 10) AS day, COUNT(*) AS cnt FROM raw_quotes GROUP BY day ORDER BY day"
            ).fetchall()
        }
        inst_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT instrument, COUNT(*) AS cnt,
                       MIN(ts_utc) AS min_ts, MAX(ts_utc) AS max_ts,
                       SUM(CASE WHEN bid = ask THEN 1 ELSE 0 END) AS zero_spread_cnt,
                       SUM(CASE WHEN bid < ask THEN 1 ELSE 0 END) AS pos_spread_cnt,
                       SUM(CASE WHEN bid <= 0 OR ask <= 0 OR bid > ask THEN 1 ELSE 0 END) AS invalid_cnt
                FROM raw_quotes
                GROUP BY instrument
                ORDER BY instrument
                """
            ).fetchall()
        ]
        conn_events = [
            dict(r)
            for r in conn.execute(
                "SELECT event_type, COUNT(*) AS cnt, MIN(recorded_at_utc) AS first_ts, MAX(recorded_at_utc) AS last_ts FROM connection_events GROUP BY event_type ORDER BY cnt DESC"
            ).fetchall()
        ]
        dup_db = conn.execute(
            "SELECT COUNT(*) FROM (SELECT ts_epoch_ms, instrument, COUNT(*) c FROM raw_quotes GROUP BY ts_epoch_ms, instrument HAVING c > 1)"
        ).fetchone()[0]
    finally:
        conn.rollback()
        conn.close()

    finalized_results: Dict[str, Any] = {}
    open_partitions: Dict[str, Any] = {}
    all_finalized_ok = True

    for m in manifests:
        d = m["partition_date_utc"]
        status = m.get("status")
        vp = m["valid_jsonl_path"]
        exp_sha = m["valid_jsonl_sha256"]
        sql_cnt = sql_by_day.get(d, 0)

        if status == "FINALIZED" and d < today_str:
            if exp_sha == "FILE_NOT_PRESENT":
                ok = (not os.path.exists(vp)) and (sql_cnt == 0)
                finalized_results[d] = {
                    "status": "FINALIZED",
                    "note": "Weekend/no-tick partition",
                    "sqlite_count": sql_cnt,
                    "jsonl_count": 0,
                    "sha256_match": True,
                    "passed": ok,
                }
                if not ok:
                    all_finalized_ok = False
                continue

            act_sha = sha256_file(vp) if os.path.exists(vp) else "MISSING"
            sha_ok = act_sha == exp_sha
            jsonl_cnt = 0
            seen_keys = set()
            jsonl_dups = 0
            invalid_jsonl = 0
            non_mono_jsonl = 0
            prev_ms_by_inst: Dict[str, int] = {}
            with open(vp, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    jsonl_cnt += 1
                    obj = json.loads(line)
                    inst = obj["instrument"]
                    ms = int(obj["ts_epoch_ms"])
                    bid = float(obj["bid"])
                    ask = float(obj["ask"])
                    if bid <= 0 or ask <= 0 or bid > ask:
                        invalid_jsonl += 1
                    key = (ms, inst)
                    if key in seen_keys:
                        jsonl_dups += 1
                    seen_keys.add(key)
                    if ms < prev_ms_by_inst.get(inst, -1):
                        non_mono_jsonl += 1
                    prev_ms_by_inst[inst] = ms

            passed = sha_ok and (sql_cnt == jsonl_cnt) and (jsonl_dups == 0) and (invalid_jsonl == 0) and (non_mono_jsonl == 0)
            if not passed:
                all_finalized_ok = False
            finalized_results[d] = {
                "status": "FINALIZED",
                "sqlite_count": sql_cnt,
                "jsonl_count": jsonl_cnt,
                "delta": jsonl_cnt - sql_cnt,
                "expected_sha256": exp_sha,
                "actual_sha256": act_sha,
                "sha256_match": sha_ok,
                "jsonl_duplicates": jsonl_dups,
                "jsonl_invalid": invalid_jsonl,
                "jsonl_non_monotonic": non_mono_jsonl,
                "passed": passed,
            }
        else:
            open_partitions[d] = {
                "status": status,
                "sqlite_snapshot_count": sql_cnt,
                "note": "SKIPPED_OPEN_CONCURRENT_APPENDS (actively written by live recorder; not finalized)",
            }

    return {
        "verified_at_utc": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pragma_quick_check": quick_check,
        "sqlite_duplicate_groups": dup_db,
        "all_finalized_partitions_passed": all_finalized_ok and quick_check == "ok" and dup_db == 0,
        "finalized_partitions": finalized_results,
        "open_partitions": open_partitions,
        "per_instrument_summary": inst_rows,
        "connection_events": conn_events,
    }


if __name__ == "__main__":
    print(json.dumps(run_verification(), indent=2))
