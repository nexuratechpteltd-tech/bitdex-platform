"""
BITDEX BLK-02 — Fast Acquire & Validate 3 Full Years (2023-01 to 2025-12, 36 Months)
of Free Historical EURUSD Bid/Ask Tick Data from HistData.com (Generic ASCII Tick).
Source timezone: EST (UTC-5, no DST) -> converted explicitly to UTC (+5 hours).
Preserves all original datasets; writes isolated output to /opt/bitdex-research-v2/data/histdata_eurusd_3y/.
"""

from __future__ import annotations
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
import re
import zipfile
import httpx

OUT_DIR = "/opt/bitdex-research-v2/data/histdata_eurusd_3y"
RAW_ZIP_DIR = os.path.join(OUT_DIR, "raw_zips")


def sha256_file(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    os.makedirs(RAW_ZIP_DIR, exist_ok=True)
    months = [(y, m) for y in (2023, 2024, 2025) for m in range(1, 13)]

    total_ticks = 0
    invalid_ticks = 0
    zero_spread_ticks = 0
    pos_spread_ticks = 0
    dup_ts_ticks = 0
    non_mono_ticks = 0
    min_utc = None
    max_utc = None
    monthly_meta = []

    m1_bars = {}
    h1_bars = {}
    h4_bars = {}

    def update_bar(bars: dict, key_ts: str, bid: float, ask: float) -> None:
        b = bars.get(key_ts)
        if b is None:
            bars[key_ts] = [bid, bid, bid, bid, ask, ask, ask, ask, 1]
        else:
            if bid > b[1]: b[1] = bid
            if bid < b[2]: b[2] = bid
            b[3] = bid
            if ask > b[5]: b[5] = ask
            if ask < b[6]: b[6] = ask
            b[7] = ask
            b[8] += 1

    # Cache EST->UTC hour strings by YYYYMMDDHH (only ~26,280 unique hours in 3 years!)
    est_hour_cache = {}

    def get_utc_hour(ymd_hh: str):
        cached = est_hour_cache.get(ymd_hh)
        if cached is not None:
            return cached
        dt_utc = datetime(int(ymd_hh[0:4]), int(ymd_hh[4:6]), int(ymd_hh[6:8]), int(ymd_hh[9:11]), tzinfo=timezone.utc) + timedelta(hours=5)
        h1_k = dt_utc.strftime("%Y-%m-%dT%H:00:00+00:00")
        h4_k = dt_utc.replace(hour=(dt_utc.hour // 4) * 4).strftime("%Y-%m-%dT%H:00:00+00:00")
        m1_prefix = dt_utc.strftime("%Y-%m-%dT%H:")
        epoch_hour_ms = int(dt_utc.timestamp()) * 1000
        res = (m1_prefix, h1_k, h4_k, epoch_hour_ms)
        est_hour_cache[ymd_hh] = res
        return res

    prev_ts_ms = -1
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for y, m in months:
            ym = f"{y}{m:02d}"
            zip_path = os.path.join(RAW_ZIP_DIR, f"DAT_ASCII_EURUSD_T_{ym}.zip")
            if not os.path.exists(zip_path) or os.path.getsize(zip_path) < 1000:
                page_url = f"https://www.histdata.com/download-free-forex-historical-data/?/ascii/tick-data-quotes/eurusd/{y}/{m}"
                r = client.get(page_url)
                r.raise_for_status()
                match = re.search(r'id="tk"\s+value="([^"]+)"', r.text) or re.search(r'name="tk"\s+value="([^"]+)"', r.text)
                if not match:
                    raise RuntimeError(f"No tk token for {ym}")
                tk = match.group(1)
                r2 = client.post(
                    "https://www.histdata.com/get.php",
                    data={"tk": tk, "date": str(y), "datemonth": ym, "platform": "ASCII", "timeframe": "T", "fxpair": "EURUSD"},
                    headers={"Referer": page_url},
                )
                r2.raise_for_status()
                if r2.content[:2] != b"PK":
                    raise RuntimeError(f"Non-ZIP response for {ym}: {len(r2.content)} bytes")
                with open(zip_path, "wb") as f:
                    f.write(r2.content)

            zip_sha = sha256_file(zip_path)
            m_ticks = 0
            with zipfile.ZipFile(zip_path, "r") as zf:
                csv_name = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
                with zf.open(csv_name, "r") as cf:
                    for raw_line in io.TextIOWrapper(cf, encoding="utf-8"):
                        line = raw_line.strip()
                        if not line:
                            continue
                        parts = line.split(",")
                        if len(parts) < 3:
                            invalid_ticks += 1
                            continue
                        ts_str, bid_s, ask_s = parts[0], parts[1], parts[2]
                        try:
                            bid = float(bid_s)
                            ask = float(ask_s)
                            if bid <= 0 or ask <= 0 or bid > ask:
                                invalid_ticks += 1
                                continue
                            m1_prefix, h1_k, h4_k, epoch_hour_ms = get_utc_hour(ts_str[:11])
                            mm = ts_str[11:13]
                            ss = int(ts_str[13:15])
                            ms = int(ts_str[15:18]) if len(ts_str) >= 18 else 0
                            ts_ms = epoch_hour_ms + (int(mm) * 60 + ss) * 1000 + ms
                        except Exception:
                            invalid_ticks += 1
                            continue

                        total_ticks += 1
                        m_ticks += 1
                        if bid == ask:
                            zero_spread_ticks += 1
                        else:
                            pos_spread_ticks += 1

                        if ts_ms == prev_ts_ms:
                            dup_ts_ticks += 1
                        elif ts_ms < prev_ts_ms:
                            non_mono_ticks += 1
                        prev_ts_ms = ts_ms

                        m1_k = f"{m1_prefix}{mm}:00+00:00"
                        if min_utc is None:
                            min_utc = f"{m1_prefix}{mm}:{ss:02d}.{ms:03d}+00:00"
                        max_utc = f"{m1_prefix}{mm}:{ss:02d}.{ms:03d}+00:00"
                        update_bar(m1_bars, m1_k, bid, ask)
                        update_bar(h1_bars, h1_k, bid, ask)
                        update_bar(h4_bars, h4_k, bid, ask)

            monthly_meta.append({"month": ym, "ticks": m_ticks, "zip_sha256": zip_sha})
            print(f"PROCESSED {ym}: {m_ticks:,} ticks", flush=True)

    def write_ohlc(fname: str, bars: dict) -> int:
        p = os.path.join(OUT_DIR, fname)
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([
                "time", "bid_open", "bid_high", "bid_low", "bid_close",
                "ask_open", "ask_high", "ask_low", "ask_close",
                "spread_open_pips", "spread_close_pips", "tick_count"
            ])
            for k in sorted(bars.keys()):
                bo, bh, bl, bc, ao, ah, al, ac, cnt = bars[k]
                w.writerow([
                    k, f"{bo:.6f}", f"{bh:.6f}", f"{bl:.6f}", f"{bc:.6f}",
                    f"{ao:.6f}", f"{ah:.6f}", f"{al:.6f}", f"{ac:.6f}",
                    round((ao - bo) * 10000.0, 2), round((ac - bc) * 10000.0, 2), cnt
                ])
        return len(bars)

    n_m1 = write_ohlc("EURUSD_M1_histdata_bidask_2023_2025.csv", m1_bars)
    n_h1 = write_ohlc("EURUSD_H1_histdata_bidask_2023_2025.csv", h1_bars)
    n_h4 = write_ohlc("EURUSD_H4_histdata_bidask_2023_2025.csv", h4_bars)

    report = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "HistData.com Generic ASCII Tick Quotes (EURUSD, 2023-01 to 2025-12)",
        "license_note": "Free for personal/academic research and backtesting; commercial redistribution prohibited.",
        "source_timezone": "EST (UTC-5 without DST) converted to UTC (+5h)",
        "months_downloaded": len(monthly_meta),
        "total_valid_ticks": total_ticks,
        "invalid_ticks": invalid_ticks,
        "positive_spread_ticks": pos_spread_ticks,
        "zero_spread_ticks": zero_spread_ticks,
        "zero_spread_pct": round(100.0 * zero_spread_ticks / total_ticks, 2) if total_ticks else 0.0,
        "same_ms_timestamp_ticks": dup_ts_ticks,
        "non_monotonic_ticks": non_mono_ticks,
        "min_utc": min_utc,
        "max_utc": max_utc,
        "bars_generated": {"M1": n_m1, "H1": n_h1, "H4": n_h4},
        "monthly_manifests": monthly_meta,
    }
    with open(os.path.join(OUT_DIR, "histdata_validation_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps({"status": "BLK02_HISTDATA_OK", "ticks": total_ticks, "M1": n_m1, "H1": n_h1, "H4": n_h4}))


if __name__ == "__main__":
    main()
