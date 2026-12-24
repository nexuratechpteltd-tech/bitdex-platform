"""Offline wrapper that lets the ExecutionGateway drive the existing Exness adapter, DEMO ONLY.

It never imports the adapter: the adapter object is injected (a fake in tests). All adapter calls are coroutines in the real
adapter, so a sync `runner(coro)` is injected too (asyncio.run by default). Safety rules, all enforced here and tested:
  * the adapter environment must be exactly "DEMO" and its account must be on the allow-list and not a never-allow account;
  * an entry without a positive stop price is refused (the adapter itself does not refuse it);
  * the lot size must already be a multiple of the adapter's 0.01 step (the adapter rounds silently, which would change risk);
  * the client order id travels as the adapter `comment` and `idempotency_key` (comment is cut at 32 characters);
  * the wrapper starts in dry-run: nothing is sent until a human calls arm_demo();
  * the only close is a whole-position close of a position this system opened, found by its comment;
  * history is read only through an explicit, verified HistorySchema; without one history is "cannot tell" and the
    gateway halts. Nothing here cancels, modifies or resubmits anything."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from ..execution.broker import BrokerPort
from ..execution.types import BrokerError, BrokerOrder, BrokerPosition, BrokerTrade, OrderRefused
from ..killswitch.core import NEVER_ALLOW_ACCOUNTS

LOT_STEP = Decimal("0.01")
COMMENT_MAX = 32


@dataclass(frozen=True)
class HistorySchema:
    """Field names inside one history record. Filled from a live read-only probe (key names only), never guessed."""
    client_ref: str      # field that carries our client order id (the order comment)
    order_id: str
    instrument: str
    side: str
    size: str
    status: str
    trade_id: str
    price: str
    commission: str
    swap: str
    time: str            # epoch seconds
    orders_key: str = "order"     # wrapper key inside an item (the adapter reads it.get("order") or it.get("deal"))
    deals_key: str = "deal"


def _dec(x):
    try:
        v = Decimal(str(x))
        return v if v.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _fmt(x) -> str:
    return format(Decimal(repr(float(x))), "f")


class ExnessDemoBroker(BrokerPort):
    def __init__(self, adapter, allowed_accounts, runner=asyncio.run, history_schema: HistorySchema = None,
                 time_symbol: str = "EURUSD", days_back: int = 7):
        env = getattr(adapter, "environment", None)
        if env != "DEMO":
            raise OrderRefused("adapter environment is not exactly DEMO")
        acct = str(getattr(adapter, "account_id", ""))
        allowed = frozenset(str(a) for a in allowed_accounts)
        if not acct or acct in NEVER_ALLOW_ACCOUNTS or acct not in allowed:
            raise OrderRefused("adapter account is not on the demo allow-list")
        self._a, self._run, self._schema = adapter, runner, history_schema
        self._time_symbol, self._days = time_symbol, days_back
        self._dry_run = True

    # ---- guards ---------------------------------------------------------------------------------------------
    def _recheck(self):
        if getattr(self._a, "environment", None) != "DEMO" or str(self._a.account_id) in NEVER_ALLOW_ACCOUNTS:
            raise OrderRefused("adapter is no longer a demo adapter")

    @property
    def armed(self) -> bool:
        return not self._dry_run

    def arm_demo(self, authorized_account_id: str) -> None:
        """Human-run step. Delegates to the adapter's own demo unlock (which itself refuses non-DEMO and a mismatched account)."""
        self._recheck()
        self._a.unlock_demo_execution_for_test(str(authorized_account_id))
        self._dry_run = False

    def preflight(self, instrument, side, size, stop_price, client_order_id):
        self._recheck()
        if side not in ("BUY", "SELL"):
            raise OrderRefused("side must be BUY or SELL")
        sp = _dec(stop_price)
        if sp is None or sp <= 0:
            raise OrderRefused("an entry without a positive stop price is refused")
        sz = _dec(size)
        if sz is None or sz < LOT_STEP or (sz % LOT_STEP) != 0:
            raise OrderRefused("size must be a positive multiple of 0.01 lots")
        if not client_order_id or len(client_order_id) > COMMENT_MAX:
            raise OrderRefused("client order id must fit the 32-character comment")
        if self._dry_run:
            raise OrderRefused("dry-run: the wrapper is not armed")

    # ---- BrokerPort -----------------------------------------------------------------------------------------
    def account_id(self):
        return str(self._a.account_id)

    def server_time(self):
        tick = self._run(self._a.get_latest_tick(self._time_symbol))
        ms = (tick or {}).get("time_ms")
        if ms is None:
            raise BrokerError("no server time in tick")
        return float(ms) / 1000.0

    def submit_order(self, client_order_id, instrument, side, size, expected_price, stop_price=None):
        self.preflight(instrument, side, size, stop_price, client_order_id)
        req = {"symbol": instrument, "side": side.lower(), "volume": float(Decimal(size)), "sl": float(Decimal(stop_price)),
               "comment": client_order_id, "idempotency_key": client_order_id, "dry_run": False}
        res = self._run(self._a.submit_order(req))
        status = str((res or {}).get("status", "")).upper()
        if status in ("DRY_RUN_VERIFIED",):
            raise BrokerError("adapter stayed in dry-run (execution lock still on); no order was sent")
        if status == "REJECTED":
            raise BrokerError("order rejected by the broker")
        return {"broker_order_id": str((res or {}).get("operation_id") or client_order_id), "status": status}

    def close_position(self, entry_client_order_id, instrument, side, size):
        """Whole-position close of the one position whose comment is the entry's client order id. Refuses anything
        ambiguous: not armed, no match, several matches, wrong instrument, wrong side or a different volume."""
        self._recheck()
        if self._dry_run:
            raise OrderRefused("dry-run: the wrapper is not armed")
        if side not in ("BUY", "SELL"):
            raise OrderRefused("side must be BUY or SELL")
        sz = _dec(size)
        if sz is None or sz <= 0:
            raise OrderRefused("size must be positive")
        mine = [p for p in self._run(self._a.get_open_positions()) if str(p.get("comment", "")) == entry_client_order_id]
        if len(mine) != 1:
            raise OrderRefused("expected exactly one open position for this client order id, found %d" % len(mine))
        p = mine[0]
        vol = _dec(repr(p.get("volume")))
        if (p.get("instrument") or p.get("symbol")) != instrument or str(p.get("side", "")).upper() != side or vol != sz:
            raise OrderRefused("the open position does not match the instrument, side and size to close")
        ticket = str(p.get("ticket") or p.get("position_id") or "")
        if not ticket:
            raise OrderRefused("the open position has no ticket")
        res = self._run(self._a.close_position(ticket, float(sz), dry_run=False)) or {}
        if res.get("dry_run") is True:
            raise BrokerError("adapter stayed in dry-run; nothing was closed")
        code = res.get("http_status")
        if code is not None and not (isinstance(code, int) and 200 <= code < 300):
            raise BrokerError("close rejected by the broker")
        return {"status": str(res.get("status", ""))}

    def fetch_positions(self):
        raw = self._run(self._a.get_open_positions())
        net = {}
        for p in raw:
            inst, side, vol = p.get("instrument") or p.get("symbol"), str(p.get("side", "")).upper(), _dec(p.get("volume"))
            if not inst or side not in ("BUY", "SELL") or vol is None:
                raise BrokerError("unreadable position record")
            net[inst] = net.get(inst, Decimal(0)) + (vol if side == "BUY" else -vol)
        out = []
        for inst, q in sorted(net.items()):
            if q != 0:
                out.append(BrokerPosition(inst, "BUY" if q > 0 else "SELL", format(abs(q), "f")))
        return tuple(out)

    def find_order(self, client_order_id):
        for p in self._run(self._a.get_open_positions()):
            if str(p.get("comment", "")) == client_order_id:
                return BrokerOrder(client_order_id, str(p.get("position_id") or p.get("ticket")), p["instrument"],
                                   str(p["side"]).upper(), _fmt(p["volume"]), "ACCEPTED")
        orders, _trades, complete = self.fetch_history()          # raises BrokerError when history cannot be read
        if not complete:
            raise BrokerError("history incomplete; cannot tell")
        for o in orders:
            if o.client_order_id == client_order_id:
                return o
        return None

    def fetch_history(self):
        s = self._schema
        if s is None:
            raise BrokerError("history schema not verified; cannot read history")
        try:
            raw_o = self._run(self._a.get_complete_order_history(self._days))
            raw_t = self._run(self._a.get_complete_trade_history(self._days))
        except Exception as e:
            if type(e).__name__ == "BrokerHistoryPaginationError":
                return (), (), False
            raise BrokerError("history read failed: " + type(e).__name__)
        orders, trades = [], []
        for it in raw_o:
            r = it.get(s.orders_key) or it
            ref = r.get(s.client_ref)
            if ref:
                orders.append(BrokerOrder(str(ref), str(r.get(s.order_id)), str(r.get(s.instrument)),
                                          str(r.get(s.side)).upper(), _fmt(r.get(s.size)), str(r.get(s.status)).upper()))
        for it in raw_t:
            r = it.get(s.deals_key) or it
            ref = r.get(s.client_ref)
            if ref:
                trades.append(BrokerTrade(str(r.get(s.trade_id)), str(ref), str(r.get(s.instrument)),
                                          str(r.get(s.side)).upper(), _fmt(r.get(s.size)), _fmt(r.get(s.price)),
                                          _fmt(r.get(s.commission) or 0), _fmt(r.get(s.swap) or 0), float(r.get(s.time) or 0)))
        return tuple(orders), tuple(trades), True
