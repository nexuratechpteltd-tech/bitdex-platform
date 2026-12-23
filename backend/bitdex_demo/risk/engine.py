"""Pure decision function. No I/O, no clock reads, no randomness: same inputs -> same Decision (RM-10, RM-12).
Check order is part of the contract: the kill switch is read first (RM-11)."""
from __future__ import annotations
import math
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR
from .types import Decision, Reason, reject

MAX_FUTURE_PRICE_S = 5.0


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _intent_ok(i):
    return (isinstance(i.strategy_id, str) and isinstance(i.instrument, str) and i.direction in ("LONG", "SHORT")
            and _finite(i.signal_time) and _finite(i.reference_price) and i.reference_price > 0
            and _finite(i.price_time) and _finite(i.stop_distance) and i.stop_distance > 0)


def evaluate(cfg, state, intent, now, kill_tripped, config_ok=True) -> Decision:
    # RM-11: kill switch first, always.
    if kill_tripped is not False:
        return reject(Reason.KILL_SWITCH_TRIPPED)
    # RM-9 / RM-8: config must still be the one that was loaded.
    if cfg is None:
        return reject(Reason.CONFIG_INVALID)
    if config_ok is not True:
        return reject(Reason.CONFIG_HASH_MISMATCH)
    if not _intent_ok(intent) or not _finite(now):
        return reject(Reason.INTENT_INVALID)
    if intent.strategy_id not in cfg.strategies:
        return reject(Reason.UNKNOWN_STRATEGY)
    spec = cfg.instruments.get(intent.instrument)
    if spec is None:
        return reject(Reason.UNKNOWN_INSTRUMENT)
    # RM-8 fail closed
    if state is None or state.known is not True:
        return reject(Reason.ACCOUNT_STATE_UNKNOWN)
    if not (_finite(state.day_pnl_r) and _finite(state.drawdown_r)):
        return reject(Reason.ACCOUNT_STATE_UNKNOWN)
    if state.day_utc != datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d"):
        return reject(Reason.STATE_DAY_MISMATCH)
    if state.positions_agree is not True:
        return reject(Reason.POSITION_STATE_DISAGREES)
    age = now - intent.price_time
    if age > cfg.price_staleness_s:
        return reject(Reason.PRICE_STALE)
    if age < -MAX_FUTURE_PRICE_S:
        return reject(Reason.PRICE_FROM_FUTURE)
    # RM-7 drawdown halt (latched flag survives recovery; only a human clears it)
    if state.halt_flag_present or state.drawdown_r >= cfg.drawdown_halt_r:
        return reject(Reason.DRAWDOWN_HALT)
    # RM-6 daily loss stop
    if state.day_pnl_r <= -cfg.daily_loss_limit_r:
        return reject(Reason.DAILY_LOSS_STOP)
    # RM-3 one position per instrument
    if any(p.instrument == intent.instrument for p in state.positions):
        return reject(Reason.POSITION_EXISTS)
    # RM-2 sizing, exact decimal arithmetic, rounded DOWN to the lot step
    sd = Decimal(repr(float(intent.stop_distance)))
    if spec.usd_conversion == "divide_by_stop_price":
        # USD-base pair: the quote currency is not USD, so USD per price unit is contract size / price. The price used
        # is the intended stop price (reference -/+ stop distance), as the research harness converts at the stop.
        ref = Decimal(repr(float(intent.reference_price)))
        stop_px = ref - sd if intent.direction == "LONG" else ref + sd
        if stop_px <= 0:
            return reject(Reason.INTENT_INVALID)
        loss_per_lot = sd * spec.contract_value / stop_px
    else:
        loss_per_lot = sd * spec.contract_value
    raw = cfg.risk_per_trade_usd / loss_per_lot
    lots = (raw / spec.lot_step).to_integral_value(rounding=ROUND_FLOOR) * spec.lot_step
    if lots < spec.min_lot:
        return reject(Reason.BELOW_MIN_LOT)
    risk = lots * loss_per_lot
    # RM-4 / RM-5 caps on open initial risk
    open_total = sum((Decimal(p.initial_risk_usd) for p in state.positions), Decimal(0))
    if open_total + risk > cfg.portfolio_cap_usd:
        return reject(Reason.PORTFOLIO_CAP)
    open_group = sum((Decimal(p.initial_risk_usd) for p in state.positions if p.group == spec.group), Decimal(0))
    if open_group + risk > cfg.group_caps_usd[spec.group]:
        return reject(Reason.GROUP_CAP)
    return Decision(True, Reason.APPROVED, format(lots.normalize(), "f"), format(risk.normalize(), "f"))
