"""Hashed risk configuration (RM-9). Every limit is REQUIRED: there are no defaults, so an absent
limit can never silently become 'unlimited'. RM-4 caps are deliberately not given a value here."""
from __future__ import annotations
import hashlib, json, math, os, stat
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class InstrumentSpec:
    group: str
    contract_value: Decimal   # account-currency value of 1.0 price unit per 1.0 lot
    lot_step: Decimal
    min_lot: Decimal
    usd_conversion: str = "fixed"   # "fixed": contract_value is USD per 1.0 price unit per lot (USD-quoted instruments)
                                    # "divide_by_stop_price": contract_value is the contract size; USD per price unit is
                                    # contract_value / stop price (USD-base pairs such as USDJPY, USDCAD, USDCHF)


@dataclass(frozen=True)
class RiskConfig:
    sha256: str
    strategies: frozenset
    instruments: dict
    risk_per_trade_usd: Decimal
    portfolio_cap_usd: Decimal
    group_caps_usd: dict
    daily_loss_limit_r: float
    drawdown_halt_r: float
    price_staleness_s: float


_REQUIRED = ("strategies", "instruments", "risk_per_trade_usd", "portfolio_cap_usd", "group_caps_usd",
             "daily_loss_limit_r", "drawdown_halt_r", "price_staleness_s")


def _dec(v, name, positive=True):
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ConfigError(f"{name}: not a number")
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        raise ConfigError(f"{name}: not a number")
    if not d.is_finite() or (positive and d <= 0):
        raise ConfigError(f"{name}: must be finite and > 0")
    return d


def _num(v, name):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise ConfigError(f"{name}: must be a finite number > 0")
    return float(v)


def parse_config(raw: bytes) -> RiskConfig:
    try:
        d = json.loads(raw.decode("utf-8"))
    except Exception:
        raise ConfigError("config is not valid UTF-8 JSON")
    if not isinstance(d, dict):
        raise ConfigError("config must be an object")
    for k in _REQUIRED:
        if k not in d or d[k] is None:
            raise ConfigError(f"missing required limit: {k}")
    insts = {}
    if not isinstance(d["instruments"], dict) or not d["instruments"]:
        raise ConfigError("instruments must be a non-empty object")
    for name, spec in d["instruments"].items():
        try:
            conv = spec.get("usd_conversion", "fixed")
            if conv not in ("fixed", "divide_by_stop_price"):
                raise ConfigError(f"{name}.usd_conversion: must be 'fixed' or 'divide_by_stop_price'")
            insts[name] = InstrumentSpec(str(spec["group"]), _dec(spec["contract_value"], name + ".contract_value"),
                                         _dec(spec["lot_step"], name + ".lot_step"), _dec(spec["min_lot"], name + ".min_lot"),
                                         conv)
        except KeyError as e:
            raise ConfigError(f"{name}: missing {e.args[0]}")
    groups = {s.group for s in insts.values()}
    if not isinstance(d["group_caps_usd"], dict) or set(d["group_caps_usd"]) != groups:
        raise ConfigError("group_caps_usd must have exactly one cap for every instrument group")
    if not isinstance(d["strategies"], list) or not d["strategies"] or not all(isinstance(s, str) for s in d["strategies"]):
        raise ConfigError("strategies must be a non-empty list of strings")
    return RiskConfig(
        sha256=hashlib.sha256(raw).hexdigest(), strategies=frozenset(d["strategies"]), instruments=insts,
        risk_per_trade_usd=_dec(d["risk_per_trade_usd"], "risk_per_trade_usd"),
        portfolio_cap_usd=_dec(d["portfolio_cap_usd"], "portfolio_cap_usd"),
        group_caps_usd={g: _dec(v, "group_caps_usd." + g) for g, v in d["group_caps_usd"].items()},
        daily_loss_limit_r=_num(d["daily_loss_limit_r"], "daily_loss_limit_r"),
        drawdown_halt_r=_num(d["drawdown_halt_r"], "drawdown_halt_r"),
        price_staleness_s=_num(d["price_staleness_s"], "price_staleness_s"))


def read_config_bytes(path: str) -> bytes:
    """Refuses a config that group or other users can write (strategy code must have no write path)."""
    st = os.stat(path)
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ConfigError("config file is group/world writable")
    with open(path, "rb") as f:
        return f.read()


def load_config(path: str, expected_sha256: str = None) -> RiskConfig:
    raw = read_config_bytes(path)
    cfg = parse_config(raw)
    if expected_sha256 is not None and cfg.sha256 != expected_sha256:
        raise ConfigError("config hash does not match the pinned hash")
    return cfg
