"""Drift report (SH-8) and minimum-run rule (SH-9, PROPOSED threshold)."""
from __future__ import annotations
import math


def drift_report(pairs):
    """pairs: iterable of dicts {instrument, direction, sim_price, observed_price, atr}.
    Drift is measured against the side the fill is exposed to, in ATR fractions (positive = reality was worse)."""
    rows = []
    for p in pairs:
        if not all(isinstance(p.get(k), (int, float)) and math.isfinite(p[k]) for k in ("sim_price", "observed_price", "atr")) \
                or p["atr"] <= 0 or p["direction"] not in ("LONG", "SHORT", "EXIT_LONG", "EXIT_SHORT"):
            rows.append({"instrument": p.get("instrument"), "drift_atr": None, "error": "INVALID_INPUT"})
            continue
        worse = (p["observed_price"] - p["sim_price"]) if p["direction"] in ("LONG", "EXIT_SHORT") \
            else (p["sim_price"] - p["observed_price"])
        rows.append({"instrument": p["instrument"], "drift_atr": worse / p["atr"], "error": None})
    good = [r["drift_atr"] for r in rows if r["drift_atr"] is not None]
    return {"n": len(rows), "n_invalid": len(rows) - len(good),
            "mean_drift_atr": (sum(good) / len(good)) if good else None,
            "max_drift_atr": max(good) if good else None,
            "model_slippage_atr": 0.02, "rows": rows}


def can_read_result(first_t, last_t, min_days=30):
    """SH-9: the shadow result may not be read before the minimum run has elapsed. No early exit."""
    return (last_t - first_t) >= min_days * 86400.0
