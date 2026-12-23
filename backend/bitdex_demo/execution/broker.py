from __future__ import annotations
import abc


class BrokerPort(abc.ABC):
    """What the execution layer needs from a broker. All reads are side-effect free.
    `submit_order` is the only write and is reachable only through ExecutionGateway."""

    @abc.abstractmethod
    def account_id(self) -> str: ...

    @abc.abstractmethod
    def server_time(self) -> float: ...

    @abc.abstractmethod
    def submit_order(self, client_order_id: str, instrument: str, side: str, size: str, expected_price: str) -> dict: ...

    @abc.abstractmethod
    def find_order(self, client_order_id: str):
        """Returns BrokerOrder or None (definitively absent). Raises BrokerError when it cannot tell."""

    @abc.abstractmethod
    def fetch_history(self):
        """Returns (orders, trades, complete: bool)."""

    @abc.abstractmethod
    def fetch_positions(self):
        """Returns a tuple of BrokerPosition."""
