"""In-memory broker for tests. No sockets, no files, no credentials. Faults are injected by tests."""
from __future__ import annotations
from decimal import Decimal
from .broker import BrokerPort
from .types import BrokerError, BrokerOrder, BrokerPosition, BrokerTimeout, BrokerTrade


class MockBroker(BrokerPort):
    def __init__(self, account="DEMO-0001", clock=lambda: 0.0):
        self._account, self._clock = account, clock
        self.orders, self.trades, self.positions = {}, [], {}
        self.stop_prices = {}
        self.submit_calls = []
        self.close_calls = []          # every submit attempt, to prove no corrective orders were sent
        self.skew = 0.0
        self.slip = Decimal("0")
        self.commission, self.swap = Decimal("0.35"), Decimal("0")
        self.fault = {}                 # name -> True
        self._n = 0

    # ---- BrokerPort
    def account_id(self):
        return self._account

    def server_time(self):
        if self.fault.get("time_error"):
            raise BrokerError("time endpoint failed Authorization: Bearer abcdefghijklmnopqrstuvwxyz0123456789")
        return self._clock() + self.skew

    def submit_order(self, client_order_id, instrument, side, size, expected_price, stop_price=None):
        self.submit_calls.append((client_order_id, instrument, side, size))
        self.stop_prices[client_order_id] = stop_price
        if self.fault.get("timeout_lost"):
            raise BrokerTimeout("timed out; order never reached the broker")
        if client_order_id in self.orders:                     # broker-side idempotency by client id
            return {"broker_order_id": self.orders[client_order_id].broker_order_id}
        self._n += 1
        bid = f"B{self._n}"
        fsize = Decimal(size)
        fside = side
        if self.fault.get("wrong_size"):
            fsize = fsize * 2
        if self.fault.get("wrong_side"):
            fside = "SELL" if side == "BUY" else "BUY"
        price = Decimal(expected_price) + self.slip
        self.orders[client_order_id] = BrokerOrder(client_order_id, bid, instrument, side, size, "ACCEPTED")
        if not self.fault.get("drop_fill"):
            n = 2 if self.fault.get("duplicate_fill") else 1
            for k in range(n):
                tid = f"T{self._n}" if k == 0 and not self.fault.get("duplicate_fill") else f"T{self._n}-{k}"
                self.trades.append(BrokerTrade(tid, client_order_id, instrument, fside, format(fsize, "f"), format(price, "f"),
                                               format(self.commission, "f"), format(self.swap, "f"), self._clock()))
            if not self.fault.get("no_position"):
                self._add_pos(instrument, fside, fsize * (2 if self.fault.get("duplicate_fill") else 1))
        if self.fault.get("timeout_after_accept"):
            raise BrokerTimeout("timed out after the broker accepted the order")
        return {"broker_order_id": bid}

    def close_position(self, entry_client_order_id, instrument, side, size):
        self.close_calls.append((entry_client_order_id, instrument, side, size))
        if self.fault.get("close_timeout"):
            raise BrokerTimeout("timed out; the close may or may not have happened")
        if self.fault.get("close_ignored"):
            return {"status": "ok"}                       # the broker says ok but does nothing
        cur = self.positions.get(instrument)
        if cur is None or cur[0] != side or cur[1] < Decimal(size):
            raise BrokerError("no such position to close")
        left = cur[1] - Decimal(size)
        if left == 0:
            self.positions.pop(instrument)
        else:
            self.positions[instrument] = (cur[0], left)
        return {"status": "ok"}

    def find_order(self, client_order_id):
        if self.fault.get("find_error"):
            raise BrokerError("query failed")
        return self.orders.get(client_order_id)

    def fetch_history(self):
        if self.fault.get("history_error"):
            raise BrokerError("history endpoint failed secret=SUPERSECRETVALUE0123456789")
        complete = not self.fault.get("truncated")
        return tuple(self.orders.values()), tuple(self.trades), complete

    def fetch_positions(self):
        if self.fault.get("positions_error"):
            raise BrokerError("positions failed")
        return tuple(BrokerPosition(i, s, format(q, "f")) for i, (s, q) in sorted(self.positions.items()) if q != 0)

    # ---- test helpers
    def _add_pos(self, instrument, side, qty):
        cur = self.positions.get(instrument)
        if cur is None:
            self.positions[instrument] = (side, qty)
        else:
            self.positions[instrument] = (cur[0], cur[1] + qty) if cur[0] == side else (cur[0], cur[1] - qty)

    def inject_orphan(self, instrument, side="BUY", size="1.0"):
        self.positions[instrument] = (side, Decimal(size))

    def remove_position(self, instrument):
        self.positions.pop(instrument, None)
