"""BITDEX execution truth (plan v2 section 13, EX-1..EX-12). Stdlib only, in-process only.

There is NO real broker adapter in this package. `BrokerPort` is an interface; the only implementation here is
`MockBroker` for tests. Importing or modifying trader_api_adapter.py is out of scope (EX-12)."""
from .types import (BrokerOrder, BrokerTrade, BrokerPosition, Snapshot, Mismatch, MismatchClass,
                    BrokerError, BrokerTimeout, OrderRefused)
from .broker import BrokerPort
from .mock import MockBroker
from .reconcile import ReconcileConfig, reconcile, take_snapshot
from .redact import redact
from .gateway import ExecutionGateway, Halted, AccountNotAllowed

__all__ = ["BrokerOrder", "BrokerTrade", "BrokerPosition", "Snapshot", "Mismatch", "MismatchClass", "BrokerError",
           "BrokerTimeout", "OrderRefused", "BrokerPort", "MockBroker", "ReconcileConfig", "reconcile", "take_snapshot", "redact",
           "ExecutionGateway", "Halted", "AccountNotAllowed"]
