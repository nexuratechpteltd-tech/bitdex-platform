"""
BITDEX Master Command 46 — Phase 3 Revised Command 31 Margin Guard.
Integrates canonical_margin_engine into Command 31's fail-closed guard without weakening any check.
"""

from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Dict, Optional

from app.services.brokers.canonical_margin_engine import (
    CanonicalMarginError,
    NumericInput,
    compute_canonical_margin,
)


@dataclass(frozen=True)
class RevisedMarginDecision:
    approved: bool
    required_margin_usd: Optional[str]
    notional_usd: Optional[str]
    reason: str
    margin_source: str


def evaluate_revised_margin_guard(
    instrument: str,
    base_currency: str,
    quote_currency: str,
    contract_size: NumericInput,
    point_size: NumericInput,
    volume_lots: NumericInput,
    instrument_price: NumericInput,
    price_timestamp_utc: Optional[datetime],
    account_mode: Optional[str],
    margin_calculation_method: Optional[str],
    free_margin_usd: NumericInput,
    volume_step: NumericInput = Decimal("0.01"),
    pair_rates_to_usd: Optional[Dict[str, NumericInput]] = None,
    rate_timestamp_utc: Optional[datetime] = None,
    now_utc: Optional[datetime] = None,
    broker_reported_margin_usd: Optional[NumericInput] = None,
    hmr_active: bool = False,
    hmr_margin_rate: Optional[NumericInput] = None,
    opposite_direction_exists: bool = False,
    hedged_margin_rate: Optional[NumericInput] = None,
) -> RevisedMarginDecision:
    # 1. Fail closed on unknown account_mode (BLK-01)
    if str(account_mode or "").upper() not in ("NETTING", "HEDGING"):
        return RevisedMarginDecision(False, None, None, f"ERR_UNKNOWN_ACCOUNT_MODE:{account_mode}", "UNAVAILABLE")

    # 2. Fail closed on unknown margin_calculation_method (BLK-01)
    method = str(margin_calculation_method or "").upper()
    if method not in ("DYNAMIC_1_2000", "FIXED_1_0PCT"):
        return RevisedMarginDecision(False, None, None, f"ERR_UNKNOWN_MARGIN_METHOD:{margin_calculation_method}", "UNAVAILABLE")

    try:
        res = compute_canonical_margin(
            instrument=instrument,
            base_currency=base_currency,
            quote_currency=quote_currency,
            contract_size=contract_size,
            point_size=point_size,
            volume_lots=volume_lots,
            instrument_price=instrument_price,
            mode=method,
            price_timestamp_utc=price_timestamp_utc,
            volume_step=volume_step,
            pair_rates_to_usd=pair_rates_to_usd,
            rate_timestamp_utc=rate_timestamp_utc,
            now_utc=now_utc,
            hmr_active=hmr_active,
            hmr_margin_rate=hmr_margin_rate,
            opposite_direction_exists=opposite_direction_exists,
            hedged_margin_rate=hedged_margin_rate,
        )
    except CanonicalMarginError as e:
        return RevisedMarginDecision(False, None, None, f"ERR_MARGIN_VALIDATION:{e}", "FAIL_CLOSED")

    req_margin = Decimal(res.required_margin_usd)
    source = res.policy_note
    if broker_reported_margin_usd is not None:
        b_margin = Decimal(str(broker_reported_margin_usd))
        if b_margin < Decimal("0"):
            return RevisedMarginDecision(False, None, res.notional_usd, "ERR_NEGATIVE_BROKER_MARGIN", "INVALID")
        req_margin = max(req_margin, b_margin)
        source = "MAX_BROKER_AND_CANONICAL"

    free_m = Decimal(str(free_margin_usd))
    if free_m <= Decimal("0") or req_margin > free_m:
        return RevisedMarginDecision(False, str(req_margin), res.notional_usd, "ERR_INSUFFICIENT_FREE_MARGIN", source)

    return RevisedMarginDecision(True, str(req_margin), res.notional_usd, "APPROVED", source)
