"""RM-2 sizing for USD-base pairs (USDJPY, USDCAD, USDCHF): USD per price unit depends on the price (DEV-07)."""
import copy
from decimal import Decimal

import pytest

from bitdex_demo.risk import ConfigError, Intent, Reason
from bitdex_demo.risk.config import parse_config
from bitdex_demo.risk import evaluate
from .test_risk import CFG, NOW, state, run
import json


def cfg_with(conv, cv=100000):
    d = copy.deepcopy(CFG)
    d["instruments"]["USDJPY"] = {"group": "usd_base_fx", "contract_value": cv, "lot_step": 0.01, "min_lot": 0.01}
    if conv is not None:
        d["instruments"]["USDJPY"]["usd_conversion"] = conv
    return parse_config(json.dumps(d).encode())


def it(direction="LONG", ref=130.0, stop=2.0, inst="USDJPY"):
    return Intent("engine_a", inst, direction, NOW, ref, NOW - 1, stop)


def test_default_mode_is_fixed_and_unchanged():
    c = cfg_with(None, cv=1000)
    d = run(c, it())
    # 50 / (2.0 * 1000) = 0.025 -> 0.02 lots
    assert d.approve and Decimal(d.size) == Decimal("0.02")


def test_divide_by_stop_price_long_uses_reference_minus_stop():
    c = cfg_with("divide_by_stop_price")
    d = run(c, it("LONG", ref=130.0, stop=2.0))
    # stop price 128 ; loss per lot = 2.0 * 100000 / 128 = 1562.5 ; 50 / 1562.5 = 0.032 -> 0.03 lots
    assert d.approve and Decimal(d.size) == Decimal("0.03")
    assert Decimal(d.risk_usd) == Decimal("0.03") * Decimal("2.0") * Decimal(100000) / Decimal(128)


def test_divide_by_stop_price_short_uses_reference_plus_stop():
    c = cfg_with("divide_by_stop_price")
    d = run(c, it("SHORT", ref=130.0, stop=2.0))
    # stop price 132 ; loss per lot = 1515.1515... ; 50 / that = 0.033 -> 0.03 lots
    assert d.approve and Decimal(d.size) == Decimal("0.03")
    assert Decimal(d.risk_usd) < Decimal("50")


def test_risk_never_exceeds_the_budget_in_either_mode():
    c = cfg_with("divide_by_stop_price")
    for ref in (100.0, 105.5, 118.0, 131.7, 150.0):
        for stop in (1.0, 1.7, 2.4, 3.3):
            for dr in ("LONG", "SHORT"):
                d = run(c, it(dr, ref, stop))
                if d.approve:
                    assert Decimal(d.risk_usd) <= Decimal("50")


def test_price_dependence_a_lower_price_gives_a_smaller_position():
    c = cfg_with("divide_by_stop_price")
    lo = Decimal(run(c, it(ref=100.0)).size)
    hi = Decimal(run(c, it(ref=150.0)).size)
    assert lo < hi        # same stop distance, the JPY is worth more USD at a lower price, so fewer lots


def test_stop_price_not_positive_is_rejected():
    c = cfg_with("divide_by_stop_price")
    d = run(c, it("LONG", ref=1.0, stop=2.0))
    assert not d.approve and d.reason == Reason.INTENT_INVALID


def test_bad_conversion_value_in_config_is_refused():
    with pytest.raises(ConfigError):
        cfg_with("whatever")


def test_decisions_are_deterministic():
    c = cfg_with("divide_by_stop_price")
    assert run(c, it()).to_dict() == run(c, it()).to_dict()


def test_below_min_lot_still_rejects_in_the_new_mode():
    c = cfg_with("divide_by_stop_price")
    d = run(c, it("LONG", ref=130.0, stop=60.0))
    assert not d.approve and d.reason == Reason.BELOW_MIN_LOT


def test_stop_price_exactly_zero_is_rejected_not_a_division_error():
    c = cfg_with("divide_by_stop_price")
    d = run(c, it("LONG", ref=2.0, stop=2.0))
    assert not d.approve and d.reason == Reason.INTENT_INVALID
