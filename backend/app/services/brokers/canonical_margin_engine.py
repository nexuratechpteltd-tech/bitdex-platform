"""
BITDEX Master Command 46 — Phase 1 Corrected Canonical Multi-Currency Margin Engine.
Addresses all 4 Command 45 audit findings:
  1. Separate price_timestamp_utc and rate_timestamp_utc freshness validation (incl. USDJPY).
  2. Explicit pair-direction FX keys (e.g. 'EURUSD', 'USDJPY', 'JPYUSD') preventing inverse-rate misuse.
  3. Parameterized volume_step from instrument specifications.
  4. Decimal/string safe boundaries; dynamic 1:2000 and fixed 1% kept strictly separate.
"""

from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, Optional, Union

NumericInput = Union[Decimal, str, int]


class CanonicalMarginError(ValueError):
    """Fail-closed exception for missing, stale, or invalid margin inputs."""


@dataclass(frozen=True)
class CanonicalMarginResult:
    instrument: str
    mode: str
    account_currency: str
    volume_lots: str
    notional_usd: str
    required_margin_usd: str
    required_margin_cents: str
    policy_note: str


def _dec(val: object, name: str, allow_zero: bool = False) -> Decimal:
    if val is None or isinstance(val, bool) or isinstance(val, float):
        # Enforce Decimal/str/int at production boundary (reject raw float to avoid binary drift)
        if isinstance(val, float):
            raise CanonicalMarginError(f"FLOAT_DISALLOWED_USE_DECIMAL_OR_STR:{name}")
        raise CanonicalMarginError(f"MISSING_OR_INVALID_{name.upper()}")
    try:
        d = Decimal(str(val))
    except (InvalidOperation, ValueError) as e:
        raise CanonicalMarginError(f"INVALID_DECIMAL_{name.upper()}:{val}") from e
    if not d.is_finite() or (d < Decimal("0") if allow_zero else d <= Decimal("0")):
        raise CanonicalMarginError(f"INVALID_RANGE_{name.upper()}:{val}")
    return d


def _check_freshness(ts: Optional[datetime], now: datetime, max_age_s: float, label: str) -> None:
    if ts is None:
        raise CanonicalMarginError(f"MISSING_{label.upper()}_TIMESTAMP")
    age = (now - ts).total_seconds()
    if age < -5.0 or age > max_age_s:
        raise CanonicalMarginError(f"STALE_{label.upper()}:age={age:.1f}s")


def compute_canonical_margin(
    instrument: str,
    base_currency: str,
    quote_currency: str,
    contract_size: NumericInput,
    point_size: NumericInput,
    volume_lots: NumericInput,
    instrument_price: NumericInput,
    mode: str,
    price_timestamp_utc: Optional[datetime],
    account_currency: str = "USD",
    volume_step: NumericInput = Decimal("0.01"),
    pair_rates_to_usd: Optional[Dict[str, NumericInput]] = None,
    rate_timestamp_utc: Optional[datetime] = None,
    now_utc: Optional[datetime] = None,
    max_age_seconds: float = 120.0,
    hmr_active: bool = False,
    hmr_margin_rate: Optional[NumericInput] = None,
    opposite_direction_exists: bool = False,
    hedged_margin_rate: Optional[NumericInput] = None,
) -> CanonicalMarginResult:
    if account_currency != "USD":
        raise CanonicalMarginError(f"UNSUPPORTED_ACCOUNT_CURRENCY:{account_currency}")
    if not base_currency or not quote_currency or len(base_currency) != 3 or len(quote_currency) != 3:
        raise CanonicalMarginError(f"INVALID_PAIR:{base_currency}/{quote_currency}")

    cs = _dec(contract_size, "contract_size")
    _ = _dec(point_size, "point_size")
    vol = _dec(volume_lots, "volume_lots")
    px = _dec(instrument_price, "instrument_price")
    vstep = _dec(volume_step, "volume_step")

    if (vol / vstep) != (vol / vstep).to_integral_value():
        raise CanonicalMarginError(f"INVALID_VOLUME_STEP:{vol}_step={vstep}")

    ref_now = now_utc or datetime.now(timezone.utc)
    _check_freshness(price_timestamp_utc, ref_now, max_age_seconds, "price")

    if base_currency == "USD":
        notional_usd = vol * cs
    elif quote_currency == "USD":
        notional_usd = vol * cs * px
    else:
        # Non-USD cross: require explicit pair-direction key + rate_timestamp_utc
        _check_freshness(rate_timestamp_utc, ref_now, max_age_seconds, "conversion_rate")
        rates = pair_rates_to_usd or {}
        base_usd_pair = f"{base_currency}USD"
        usd_base_pair = f"USD{base_currency}"
        quote_usd_pair = f"{quote_currency}USD"
        usd_quote_pair = f"USD{quote_currency}"

        if base_usd_pair in rates:
            notional_usd = vol * cs * _dec(rates[base_usd_pair], base_usd_pair)
        elif usd_base_pair in rates:
            notional_usd = (vol * cs) / _dec(rates[usd_base_pair], usd_base_pair)
        elif quote_usd_pair in rates:
            notional_usd = vol * cs * px * _dec(rates[quote_usd_pair], quote_usd_pair)
        elif usd_quote_pair in rates:
            notional_usd = (vol * cs * px) / _dec(rates[usd_quote_pair], usd_quote_pair)
        else:
            raise CanonicalMarginError(f"MISSING_EXPLICIT_PAIR_RATE:{base_currency}/{quote_currency}->USD")

    if hmr_active:
        if hmr_margin_rate is None:
            raise CanonicalMarginError("HMR_ACTIVE_RATE_UNSPECIFIED")
        rate = _dec(hmr_margin_rate, "hmr_margin_rate")
        policy_note = "HMR_CONDITIONAL_RATE"
    elif opposite_direction_exists:
        if hedged_margin_rate is None:
            raise CanonicalMarginError("HEDGED_MARGIN_RATE_UNCONFIRMED")
        rate = _dec(hedged_margin_rate, "hedged_margin_rate", allow_zero=True)
        policy_note = "EXPLICIT_HEDGED_RATE"
    elif mode == "DYNAMIC_1_2000":
        rate = Decimal("1") / Decimal("2000")
        policy_note = "MATHEMATICAL_DYNAMIC_1_2000_POLICY_UNCONFIRMED"
    elif mode == "FIXED_1_0PCT":
        rate = Decimal("0.01")
        policy_note = "MATHEMATICAL_FIXED_1_0PCT_POLICY_UNCONFIRMED"
    else:
        raise CanonicalMarginError(f"UNKNOWN_MARGIN_MODE:{mode}")

    raw_margin = notional_usd * rate
    return CanonicalMarginResult(
        instrument=instrument,
        mode=mode,
        account_currency=account_currency,
        volume_lots=str(vol.quantize(vstep)),
        notional_usd=str(notional_usd.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        required_margin_usd=str(raw_margin.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        required_margin_cents=str(raw_margin.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        policy_note=policy_note,
    )
