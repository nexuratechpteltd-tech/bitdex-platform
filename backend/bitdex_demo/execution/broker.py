from __future__ import annotations
import abc


class BrokerPort(abc.ABC):
    """What the execution layer needs from a broker. All reads are side-effect free.
    `submit_order` is the only write and is reachable only through ExecutionGateway."""

    @abc.abstractmethod
    def account_id(self) -> str: ...

    @abc.abstractmethod
    def server_time(self) -> float: ...

    def preflight(self, instrument: str, side: str, size: str, stop_price: str, client_order_id: str) -> None:
        """Called by the gateway BEFORE anything is written or sent. Raise OrderRefused to reject an order that this
        broker could not carry out safely. The default accepts everything (the mock)."""
        return None

    @abc.abstractmethod
    def submit_order(self, client_order_id: str, instrument: str, side: str, size: str, expected_price: str,
                     stop_price: str = None) -> dict: ...

    def close_position(self, entry_client_order_id: str, instrument: str, side: str, size: str) -> dict:
        """Closes ONE whole position opened by `entry_client_order_id` (side = the side of the position being closed).
        Reached only through ExecutionGateway.close. The default refuses, so a broker must opt in."""
        from .types import OrderRefused
        raise OrderRefused("this broker cannot close positions")

    @abc.abstractmethod
    def find_order(self, client_order_id: str):
        """Returns BrokerOrder or None (definitively absent). Raises BrokerError when it cannot tell."""

    @abc.abstractmethod
    def fetch_history(self):
        """Returns (orders, trades, complete: bool)."""

    @abc.abstractmethod
    def fetch_positions(self):
        """Returns a tuple of BrokerPosition."""
