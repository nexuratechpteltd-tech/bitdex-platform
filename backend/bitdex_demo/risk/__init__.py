"""BITDEX risk manager (plan v2 section 12, RM-1..RM-12). Stdlib only. Sizes and approves signal
intents; it never places orders, talks to a broker, or reads credentials."""
from .types import Intent, Position, AccountState, Decision, Reason
from .config import RiskConfig, InstrumentSpec, load_config, ConfigError
from .engine import evaluate
from .manager import RiskManager
from .declog import verify_log, replay_log

__all__ = ["Intent", "Position", "AccountState", "Decision", "Reason", "RiskConfig", "InstrumentSpec",
           "load_config", "ConfigError", "evaluate", "RiskManager", "verify_log", "replay_log"]
