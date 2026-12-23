"""Demo-only wrapper between the ExecutionGateway and the existing Exness adapter (injected, never imported here).
Stdlib only. Nothing here opens a socket: the adapter object brings its own I/O. Not imported by any service."""
from .exness_port import ExnessDemoBroker, HistorySchema

__all__ = ["ExnessDemoBroker", "HistorySchema"]
