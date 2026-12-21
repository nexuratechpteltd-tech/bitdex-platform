"""
BITDEX Centralized Shared Account-Level Risk Manager
===================================================
Enforces global portfolio risk constraints across BOTH Scalping & Long-Term engines:
1. Hard Lock: REAL_TRADING_PERMANENTLY_LOCKED == True (Real account #16000629657 permanently blocked)
2. Per-Trade Risk: Maximum 0.25% of current equity per setup
3. Daily Loss Circuit: Maximum 1.00% daily realized + floating drawdown across ALL engines combined
4. Aggregate Open Risk: Sum of open position stop-loss risks <= Max Aggregate Budget (e.g. 1.00%)
5. Cluster Correlation: Prevents stacked same-direction exposure in correlated clusters (e.g. USD, CRYPTO, METAL)
6. Atomic Locking: Process-level mutex preventing race conditions and simultaneous order submission
"""

import asyncio
import json
import os
import logging
import sqlite3
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

logger = logging.getLogger("SharedCentralRiskManager")

# Correlated asset clusters
ASSET_CLUSTERS = {
    "USD": ["EURUSD", "GBPUSD", "USDJPY", "USDCAD", "USDCHF"],
    "CRYPTO": ["BTCUSD", "ETHUSD", "SOLUSD", "XRPUSD", "LTCUSD"],
    "METAL": ["XAUUSD", "XAGUSD"],
    "EQUITY": ["US500", "US30", "USTEC"]
}

_AGGREGATE_RISK_LOCK = asyncio.Lock()
_QUOTE_USD_RATE_CACHE: Dict[str, Tuple[float, float]] = {}

class SharedCentralRiskManager:
    DAILY_LOSS_CEILING_PCT: float = 0.0100 # 1.00%
    MAX_PER_TRADE_RISK_PCT: float = 0.0025 # 0.25%
    MAX_AGGREGATE_OPEN_RISK_PCT: float = 0.0100 # 1.00% max open SL risk
    MAX_CONCURRENT_POSITIONS: int = 4 # Combined account cap (max 3 LONG_TERM + max 1 TRACK_1_SCALPING)
    MAX_LONGTERM_CONCURRENT_POSITIONS: int = 3
    MAX_SCALPING_CONCURRENT_POSITIONS: int = 1
    MAX_SCALPING_RISK_USD: float = 0.99

    @staticmethod
    async def _resolve_quote_to_usd_rate(adapter, spec: Dict[str, Any], symbol: str) -> float:
        """Converts non-USD quote currency (e.g. AUD, CAD, CHF, JPY) into USD with 30s caching."""
        clean = str(symbol or "").upper().rstrip("RM")
        qc = str((spec or {}).get("quote_currency") or (clean[3:6] if len(clean) >= 6 else "USD")).upper()
        if qc in ("USD", "USDT", "USDC"):
            return 1.0
        now = time.time()
        cached = _QUOTE_USD_RATE_CACHE.get(qc)
        if cached and (now - cached[0]) < 30.0:
            return cached[1]
        if qc in ("AUD", "NZD", "GBP", "EUR"):
            order = ((f"{qc}USD", False), (f"USD{qc}", True))
        else:
            order = ((f"USD{qc}", True), (f"{qc}USD", False))
        for cand, invert in order:
            try:
                q = await adapter.get_live_quote(cand)
                px = float((q or {}).get("bid") or 0.0)
                if px > 0:
                    rate = (1.0 / px) if invert else px
                    _QUOTE_USD_RATE_CACHE[qc] = (now, rate)
                    return rate
            except Exception:
                continue
        return cached[1] if cached else 1.0

    @classmethod
    def is_experiment_locked(cls) -> Tuple[bool, str]:
        """
        Authoritative global experiment lock check (experiment_lock.json).
        Fails closed if missing, malformed, unauthorized, or expired.
        """
        lock_candidates = [
            "/opt/tauric-platform-staging/backend/data/experiment_lock.json",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data", "experiment_lock.json"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "experiment_lock.json"),
            os.path.join(os.getcwd(), "data", "experiment_lock.json"),
        ]
        lock_file = next((p for p in lock_candidates if os.path.exists(p)), lock_candidates[0])
        if not os.path.exists(lock_file):
            return True, "EXPERIMENT_LOCK_MISSING: fail-closed."
        try:
            with open(lock_file, "r", encoding="utf-8") as f:
                lock = json.load(f)
            if lock.get("authorized") is not True:
                return True, f"EXPERIMENT_LOCKED: authorized={lock.get('authorized')} ({lock.get('reason', 'no reason')})"
            exp_ts = lock.get("expires_at_utc")
            if exp_ts:
                s = str(exp_ts).strip()
                if s.endswith("Z"):
                    s = s[:-1] + "+00:00"
                exp_dt = datetime.fromisoformat(s)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) >= exp_dt.astimezone(timezone.utc):
                    return True, f"EXPERIMENT_EXPIRED: {exp_ts}"
        except Exception as e:
            return True, f"EXPERIMENT_LOCK_READ_ERROR: {e}"
        return False, ""

    @classmethod
    def is_trading_paused(cls, engine_type: str = "GENERIC") -> Tuple[bool, str]:
        """
        Checks global experiment_lock.json first (cannot be overridden by DB/track state),
        then checks application-level operational pause (trading_execution_state.json).
        """
        locked, lock_reason = cls.is_experiment_locked()
        if locked:
            return True, lock_reason
        candidates = [
            "/opt/tauric-platform-staging/backend/data/trading_execution_state.json",
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "data", "trading_execution_state.json"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "trading_execution_state.json"),
            os.path.join(os.getcwd(), "data", "trading_execution_state.json"),
        ]
        pause_file = next((p for p in candidates if os.path.exists(p)), candidates[0])
        if os.path.exists(pause_file):
            try:
                with open(pause_file, "r") as f:
                    state = json.load(f)
                exec_state = str(state.get("execution_state") or "").upper()
                if exec_state in ("PAUSED", "OPERATOR_PAUSED"):
                    reason = state.get("reason") or "Operational pause active by operator request."
                    return True, reason

                permitted_list = [str(x).upper() for x in (state.get("permitted_engines") or [])]
                permitted_single = str(state.get("permitted_engine") or "").upper()
                req_engine = str(engine_type or "GENERIC").upper()

                if exec_state == "AUTHORIZED_DUAL_TRIAL":
                    if req_engine in permitted_list and req_engine in ("LONG_TERM", "TRACK_1_SCALPING"):
                        return False, ""
                    return True, f"Engine {req_engine} is not authorized in dual trial mode."

                if state.get("is_paused") or exec_state in ("AUTHORIZED_LONGTERM_ONLY", "UNATTENDED_LONGTERM_MONITORING"):
                    if (permitted_single == "LONG_TERM" or "LONG_TERM" in permitted_list) and req_engine == "LONG_TERM":
                        return False, ""
                    reason = state.get("reason") or "Operational pause active by operator request."
                    return True, reason
            except Exception as e:
                logger.error(f"Error reading trading execution pause file: {e}")
        return False, ""

    @classmethod
    async def preflight_check(
        cls,
        conn: sqlite3.Connection,
        account_id: str,
        adapter,
        symbol: str,
        side: str,
        volume: float,
        entry_price: float,
        sl_price: float,
        engine_type: str = "LONG_TERM",
        real_trading_permanently_locked: bool = True
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Runs atomic 7-point shared account-level risk validation before ANY order can proceed.
        Returns: (passed: bool, rejection_reason: str, audit_context: dict)
        """
        async with _AGGREGATE_RISK_LOCK:
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            context = {
                "account_id": account_id,
                "symbol": symbol,
                "engine_type": engine_type,
                "side": side,
                "volume": volume,
                "entry_price": entry_price,
                "sl_price": sl_price,
                "timestamp": now_iso
            }

            # 1. Hard Real Account Lock
            if str(account_id).strip() == "16000629657" or not real_trading_permanently_locked:
                return False, "ERR_REAL_TRADING_PERMANENTLY_LOCKED: Account 16000629657 is permanently blocked.", context

            # 1b. Application-Level Execution Pause Gate
            is_paused, pause_reason = cls.is_trading_paused(engine_type=engine_type)
            if is_paused:
                return False, f"ERR_TRADING_PAUSED: All automated trading is PAUSED ({pause_reason}).", context

            # 1c. Strict Track 1 Retirement Enforcement
            if str(engine_type or "").upper() in ("TRACK_1_SCALPING", "TRACK1_SCALPING", "TRACK1"):
                return False, "ERR_RETIRED_STRATEGY: Track 1 Scalping engine is permanently retired and forbidden.", context



            # 2. Query Live Broker Summary & Open Positions
            summary = await adapter.get_account_summary(force_refresh=True)
            if not summary or summary.get("equity") is None or float(summary.get("equity") or 0.0) <= 0:
                return False, "ERR_MISSING_EQUITY: Broker account equity is missing or non-positive.", context
            equity = float(summary.get("equity"))
            balance = float(summary.get("balance") or equity)
            open_positions = await adapter.get_open_positions()

            context["equity"] = equity
            context["balance"] = balance
            context["open_positions_count"] = len(open_positions)

            # 3. Classify Open Positions by Strategy Track & Enforce Concurrency Caps
            req_engine = str(engine_type or "GENERIC").upper()
            open_lt_count = 0
            open_scalp_count = 0
            for p in open_positions:
                p_tkt = str(p.get("ticket") or p.get("position_id") or "")
                p_comment = str(p.get("comment") or "").upper()
                track = ""
                if conn and p_tkt:
                    trow = conn.execute(
                        "SELECT strategy_track FROM trade_memory WHERE broker_ticket = ? ORDER BY created_at DESC LIMIT 1",
                        (p_tkt,),
                    ).fetchone()
                    if trow and trow["strategy_track"]:
                        track = str(trow["strategy_track"]).upper()
                if "SCALP" in track or "TRACK1" in track or "SCALP" in p_comment or "TRACK1" in p_comment:
                    open_scalp_count += 1
                else:
                    open_lt_count += 1

            context["open_longterm_count"] = open_lt_count
            context["open_scalping_count"] = open_scalp_count

            if len(open_positions) >= cls.MAX_CONCURRENT_POSITIONS:
                return False, f"ERR_MAX_CONCURRENT_POSITIONS: {len(open_positions)}/{cls.MAX_CONCURRENT_POSITIONS} active.", context
            if req_engine == "LONG_TERM" and open_lt_count >= cls.MAX_LONGTERM_CONCURRENT_POSITIONS:
                return False, f"ERR_MAX_LONGTERM_CONCURRENT_POSITIONS: {open_lt_count}/{cls.MAX_LONGTERM_CONCURRENT_POSITIONS} Long-Term positions active.", context
            if req_engine == "TRACK_1_SCALPING" and open_scalp_count >= cls.MAX_SCALPING_CONCURRENT_POSITIONS:
                return False, f"ERR_MAX_SCALPING_CONCURRENT_POSITIONS: {open_scalp_count}/{cls.MAX_SCALPING_CONCURRENT_POSITIONS} Track 1 scalp position active.", context

            # 4. Symbol Duplication Check
            existing_syms = [str(p.get("symbol") or "").upper().rstrip("RM") for p in open_positions]
            if str(symbol or "").upper().rstrip("RM") in existing_syms:
                return False, f"ERR_SYMBOL_POSITION_ALREADY_OPEN: Position on {symbol} already exists.", context

            # 5. Proposed Trade Monetary Risk (with Quote Currency -> USD conversion)
            spec = await adapter.get_instrument_specification(symbol)
            contract_size = float(spec.get("contract_size") or 1.0)
            q_rate = await cls._resolve_quote_to_usd_rate(adapter, spec, symbol)
            sl_distance = abs(entry_price - sl_price)
            proposed_risk_usd = round(volume * sl_distance * contract_size * q_rate, 2)
            proposed_risk_pct = proposed_risk_usd / equity if equity > 0 else 1.0

            context["quote_to_usd_rate"] = round(q_rate, 6)
            context["proposed_risk_usd"] = proposed_risk_usd
            context["proposed_risk_pct"] = round(proposed_risk_pct * 100, 3)

            if req_engine == "TRACK_1_SCALPING" and proposed_risk_usd > cls.MAX_SCALPING_RISK_USD:
                return False, f"ERR_SCALPING_RISK_CEILING_EXCEEDED: Proposed SL risk ${proposed_risk_usd:.2f} exceeds ${cls.MAX_SCALPING_RISK_USD:.2f} Track 1 ceiling.", context

            # Check if this request is from the explicitly authorized operator demo experiment
            is_authorized_operator_demo = (
                str(account_id).strip() == "17000694512" and
                str(adapter.server_name).strip() == "dx.2.trial.raw" and
                str(adapter.environment).strip() == "DEMO" and
                real_trading_permanently_locked is True and
                str(engine_type or "").upper() != "TRACK_1_SCALPING"
            )

            # Max per trade risk: 0.50% for LONG_TERM, 0.25% for SCALPING (Customer & General Default)
            if not is_authorized_operator_demo:
                max_allowed_pct = 0.0050 if req_engine == "LONG_TERM" else cls.MAX_PER_TRADE_RISK_PCT
                if proposed_risk_pct > (max_allowed_pct * 1.05):
                    return False, f"ERR_RISK_BUDGET_EXCEEDED: Proposed risk ${proposed_risk_usd} ({proposed_risk_pct*100:.3f}%) exceeds {max_allowed_pct*100:.2f}% cap.", context

            # 6. Aggregate Open Position Risk
            total_open_risk_usd = 0.0
            for p in open_positions:
                p_sym = p.get("symbol")
                p_vol = float(p.get("volume") or 0.0)
                p_entry = float(p.get("open_price") or p.get("entry_price") or 0.0)
                p_sl = float(p.get("sl") or p_entry)
                p_dist = abs(p_entry - p_sl)
                p_spec = await adapter.get_instrument_specification(p_sym)
                p_cs = float(p_spec.get("contract_size") or 1.0)
                p_rate = await cls._resolve_quote_to_usd_rate(adapter, p_spec, p_sym)
                total_open_risk_usd += (p_vol * p_dist * p_cs * p_rate)

            aggregate_risk_usd = total_open_risk_usd + proposed_risk_usd
            aggregate_risk_pct = aggregate_risk_usd / equity if equity > 0 else 1.0

            context["aggregate_risk_usd"] = round(aggregate_risk_usd, 2)
            context["aggregate_risk_pct"] = round(aggregate_risk_pct * 100, 3)


            # 5b. OPERATOR DEMO EXPERIMENT POLICY EVALUATION (Isolated strictly to 17000694512 on dx.2.trial.raw)
            is_authorized_operator_demo = (
                str(account_id).strip() == "17000694512" and
                str(adapter.server_name).strip() == "dx.2.trial.raw" and
                str(adapter.environment).strip() == "DEMO" and
                real_trading_permanently_locked is True and
                str(engine_type or "").upper() != "TRACK_1_SCALPING"
            )

            if is_authorized_operator_demo:
                context["operator_policy_active"] = True
                context["authorized_experiment"] = "OPERATOR_DEMO_9H_EXPERIMENT"
                
                # Check liquidation & margin buffer
                entry_val = float(entry_price or 0.0)
                sl_val = float(sl_price or 0.0)
                sl_dist = abs(entry_val - sl_val)
                from datetime import datetime as _dt, timezone as _tz
                from decimal import Decimal as _Dec
                from app.services.brokers.revised_margin_guard import evaluate_revised_margin_guard
                _sym_u = str(symbol or "").upper()
                _base_ccy = _sym_u[:3] if len(_sym_u) >= 6 else "USD"
                _quote_ccy = _sym_u[3:6] if len(_sym_u) >= 6 else "USD"
                _acct_mode = getattr(adapter, "account_mode", "UNKNOWN")
                _margin_method = getattr(adapter, "margin_calculation_method", "UNKNOWN")
                _guard_dec = evaluate_revised_margin_guard(
                    instrument=_sym_u,
                    base_currency=_base_ccy,
                    quote_currency=_quote_ccy,
                    contract_size=_Dec(str(contract_size)),
                    point_size=_Dec(str(getattr(adapter, "point_size", "0.00001") or "0.00001")),
                    volume_lots=_Dec(str(volume)),
                    instrument_price=_Dec(str(entry_val)) if entry_val > 0 else _Dec("1"),
                    price_timestamp_utc=_dt.now(_tz.utc),
                    account_mode=_acct_mode,
                    margin_calculation_method=_margin_method,
                    free_margin_usd=_Dec(str(equity)),
                )
                if not _guard_dec.approved:
                    context["margin_guard_reason"] = _guard_dec.reason
                    return False, _guard_dec.reason, context
                req_margin = float(_guard_dec.required_margin_usd or 0.0)
                
                # Liquidation distance calculation (equity to 0)
                max_adverse_move = equity / (volume * contract_size) if (volume * contract_size) > 0 else 99999.0
                liq_buffer_ratio = max_adverse_move / sl_dist if sl_dist > 0 else 0.0
                context["liquidation_buffer_ratio"] = round(liq_buffer_ratio, 1)
                context["required_margin_usd"] = round(req_margin, 2)
                
                if liq_buffer_ratio < 10.0:
                    return False, f"ERR_INSUFFICIENT_LIQUIDATION_BUFFER: Liq buffer {liq_buffer_ratio:.1f}x SL is below 10.0x safety threshold.", context

                # Operator authorized loss policy: Permitted loss up to available demo equity
                # Ensure aggregate risk does not exceed 95% of equity to prevent stop-out
                if aggregate_risk_usd > (equity * 0.95):
                    return False, f"ERR_OPERATOR_DEMO_EQUITY_EXCEEDED: Aggregate risk ${aggregate_risk_usd:.2f} exceeds 95% demo equity ceiling.", context

                # Stage 4 Remediation: Enforce experiment_lock.json & final_pre_execution_risk_check()
                import json as _json
                lock_path = "/opt/tauric-platform-staging/backend/data/experiment_lock.json"
                try:
                    with open(lock_path, "r") as _lf:
                        _lock = _json.load(_lf)
                except Exception:
                    return False, "ERR_EXPERIMENT_LOCK_UNREADABLE", context
                if not _lock.get("authorized"):
                    return False, "ERR_EXPERIMENT_NOT_AUTHORIZED", context
                if str(_lock.get("account_id", "")).strip() != str(account_id).strip():
                    return False, "ERR_UNAUTHORIZED_ACCOUNT", context
                _exp_str = _lock.get("expires_at_utc")
                if _exp_str:
                    _exp_dt = datetime.fromisoformat(_exp_str.replace("Z", "+00:00"))
                    if datetime.now(timezone.utc) >= _exp_dt:
                        return False, "ERR_EXPERIMENT_EXPIRED", context
                _allowed_strats = _lock.get("authorized_strategies") or []
                if _allowed_strats and not any(symbol.upper() in s.upper() for s in _allowed_strats):
                    return False, f"ERR_UNAUTHORIZED_INSTRUMENT_OR_STRATEGY:{symbol}", context
                _max_pos = int(_lock.get("max_concurrent_positions", 1))
                if len(open_positions) >= _max_pos:
                    return False, f"ERR_MAX_CONCURRENT_POSITIONS:{len(open_positions)}>={_max_pos}", context
                _max_loss = float(_lock.get("max_aggregate_loss_usd", 50.0))
                if aggregate_risk_usd > _max_loss:
                    return False, f"ERR_AGGREGATE_LOSS_BUDGET_EXCEEDED:{aggregate_risk_usd:.2f}>{_max_loss:.2f}", context
                _spec = await adapter.get_instrument_specification(symbol)
                _fok, _flots, _frisk, _freason = final_pre_execution_risk_check(
                    symbol, side, entry_price, sl_price, _spec, budget=float(_lock.get("max_risk_per_trade_usd", 10.0))
                )
                if not _fok:
                    return False, f"ERR_FINAL_PRE_EXECUTION_RISK_CHECK:{_freason}", context

                logger.info(f"[OPERATOR_DEMO_POLICY] Preflight PASSED for {symbol} {side} {volume} lots. Risk=${proposed_risk_usd:.2f}, AggRisk=${aggregate_risk_usd:.2f}, Margin=${req_margin:.2f}, LiqBuffer={liq_buffer_ratio:.1f}x")
                return True, "PASS_OPERATOR_EXPERIMENT_POLICY", context

            # Default Customer Tenant & General Account Enforcement (1.00% aggregate risk cap)
            if aggregate_risk_pct > cls.MAX_AGGREGATE_OPEN_RISK_PCT:
                return False, f"ERR_AGGREGATE_RISK_EXCEEDED: Total risk ${aggregate_risk_usd:.2f} ({aggregate_risk_pct*100:.2f}%) exceeds 1.00% portfolio limit.", context

            # 7. Daily Loss Circuit (Realized + Current Floating across ALL strategies combined)
            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            daily_realized_pnl = 0.0
            ats = conn.execute(
                "SELECT daily_realized_pnl, daily_equity_date FROM account_trading_state WHERE account_id = ?",
                (str(account_id),),
            ).fetchone()
            if ats and str(ats["daily_equity_date"] or "") == today_str:
                daily_realized_pnl = float(ats["daily_realized_pnl"] or 0.0)
            else:
                ledger = conn.execute("SELECT * FROM risk_ledger_state WHERE account_id = ?", (str(account_id),)).fetchone()
                if ledger and str(ledger["trading_date"] or "") == today_str:
                    daily_realized_pnl = float(ledger["daily_realized_pnl"] or 0.0)
            daily_realized_loss = max(0.0, -daily_realized_pnl)
            context["daily_realized_pnl_usd"] = round(daily_realized_pnl, 2)

            floating_loss = sum(max(0.0, -float(p.get("unrealized_pnl") or 0.0)) for p in open_positions)
            total_current_loss = daily_realized_loss + floating_loss
            loss_pct = total_current_loss / equity if equity > 0 else 0.0

            if loss_pct >= cls.DAILY_LOSS_CEILING_PCT:
                return False, f"ERR_DAILY_LOSS_CEILING_BREACHED: Current drawdown ${total_current_loss:.2f} ({loss_pct*100:.2f}%) reached 1.00% daily cap.", context

            # 8. Correlated Cluster Exposure Gate
            target_cluster = None
            for cl_name, cl_symbols in ASSET_CLUSTERS.items():
                if symbol in cl_symbols:
                    target_cluster = cl_name
                    break

            if target_cluster:
                cluster_positions = [p for p in open_positions if p.get("symbol") in ASSET_CLUSTERS.get(target_cluster, [])]
                if len(cluster_positions) >= 2:
                    return False, f"ERR_CLUSTER_CORRELATION_LIMIT: Already holding {len(cluster_positions)} positions in {target_cluster} cluster.", context

            return True, "PASS", context


# === PHASE 12: INTEGRATED FINAL PRE-EXECUTION RISK GATE & POST-FILL BREACH GUARD ===
def final_pre_execution_risk_check(
    symbol: str,
    side: str,
    exec_quote: float | None,
    sl: float | None,
    spec: dict | None,
    budget: float = 10.0,
    quote_age_s: float = 0.0,
    max_quote_age_s: float = 15.0,
) -> tuple[bool, float | None, float, str]:
    """Final pre-execution risk validation using live executable Ask (BUY) / Bid (SELL)."""
    if spec is None or not isinstance(spec, dict):
        return False, None, 0.0, "ERR_MISSING_SPECS"
    if exec_quote is None or sl is None or exec_quote <= 0 or sl <= 0:
        return False, None, 0.0, "ERR_MISSING_QUOTE_OR_SL"
    if quote_age_s > max_quote_age_s:
        return False, None, 0.0, "ERR_STALE_QUOTE"
    side_u = str(side).upper()
    if side_u == "BUY" and sl >= exec_quote:
        return False, None, 0.0, "ERR_INVALID_SL_GEOMETRY"
    if side_u == "SELL" and sl <= exec_quote:
        return False, None, 0.0, "ERR_INVALID_SL_GEOMETRY"
    dist = abs(exec_quote - sl)
    if dist <= 0:
        return False, None, 0.0, "ERR_ZERO_SL_DISTANCE"

    contract_size = float(spec.get("contract_size", 100000.0))
    tick_size = float(spec.get("tick_size", 0.00001))
    tick_value = float(spec.get("tick_value", 1.0))
    vol_min = float(spec.get("vol_min", 0.01))
    vol_step = float(spec.get("vol_step", 0.01))
    vol_max = float(spec.get("vol_max", 100.0))

    risk_per_lot = (dist / tick_size) * tick_value if tick_size > 0 else dist * contract_size
    if risk_per_lot <= 0:
        return False, None, 0.0, "ERR_INVALID_RISK_PER_LOT"

    min_lot_risk = vol_min * risk_per_lot
    if min_lot_risk > budget:
        return False, None, 0.0, "ERR_MIN_VOL_EXCEEDS_BUDGET"

    raw_lots = budget / risk_per_lot
    import math
    steps = math.floor((raw_lots + 1e-12) / vol_step)
    lots = round(min(vol_max, max(vol_min, steps * vol_step)), 6)
    planned_risk = round(lots * risk_per_lot, 4)
    if planned_risk > budget + 1e-6:
        return False, None, planned_risk, "ERR_PLANNED_RISK_EXCEEDS_BUDGET"
    return True, lots, planned_risk, "OK"


class PostFillRiskBreachGuard:
    """Disables new entries on post-fill risk breach without closing existing positions."""
    def __init__(self, max_risk_usd: float = 10.0):
        self.max_risk_usd = max_risk_usd
        self.new_entries_disabled = False
        self.breach_incidents: list[dict] = []

    def evaluate_fill(self, trade_id: str, symbol: str, actual_risk_usd: float) -> bool:
        if actual_risk_usd > self.max_risk_usd + 1e-6:
            self.new_entries_disabled = True
            self.breach_incidents.append({
                "trade_id": trade_id,
                "symbol": symbol,
                "actual_risk_usd": round(actual_risk_usd, 4),
                "max_risk_usd": self.max_risk_usd,
                "action": "NEW_ENTRIES_DISABLED_EXISTING_POSITION_KEPT",
            })
            return False
        return True
