"""Engine A (ENGINE_A_V1) as a shadow-harness strategy port. Pure signal logic, stdlib only, no order path.
Mirrors the frozen research strategy (research_harness/engine_a_v1/strategy.py, SHA256 in FROZEN_STRATEGY_SHA256):
55-bar channel breakout on the bid high/low, EMA20 over EMA100 trend filter on the bid close, channel exit over 20
bars, stop 2.5 x ATR(14), 100-bar warm-up. It sees only the closed-bar view it is given."""
from __future__ import annotations
import math

from .types import Enter, Exit

FROZEN_STRATEGY_SHA256 = "ff46679d4d3c097d732b6628aeaa7a930975f672a5559d360497d3f1e30ea430"


class EngineAStrategy:
    def __init__(self, entry_channel=55, exit_channel=20, ema_fast=20, ema_slow=100, stop_atr_mult=2.5,
                 atr_period=14, warmup_bars=100):
        self.ec, self.xc, self.ef, self.es = entry_channel, exit_channel, ema_fast, ema_slow
        self.mult, self.ap, self.warm = stop_atr_mult, atr_period, warmup_bars
        self._st = {}

    # incremental, causal indicator state per instrument; rebuilt from the view if the view is not one bar ahead
    def _advance(self, view):
        n = len(view)
        inst = view[-1].instrument
        st = self._st.get(inst)
        if st is None or st["n"] > n or st["n"] < n - 1:
            st = {"n": 0, "tr": [], "atr": None, "ef": None, "es": None, "pc": None}
            for i in range(n):
                self._step(st, view[i])
        elif st["n"] == n - 1:
            self._step(st, view[-1])
        self._st[inst] = st
        return st

    def _step(self, st, b):
        i = st["n"]
        if i == 0:
            tr = b.h - b.l
        else:
            tr = max(b.h - b.l, abs(b.h - st["pc"]), abs(b.l - st["pc"]))
        if i < self.ap:
            st["tr"].append(tr)
        if i == self.ap - 1:
            st["atr"] = sum(st["tr"]) / self.ap
        elif i >= self.ap:
            a = 1.0 / self.ap
            st["atr"] = (1.0 - a) * st["atr"] + a * tr
        fa, sa = 2.0 / (self.ef + 1.0), 2.0 / (self.es + 1.0)
        if i == 0:
            st["ef"], st["es"] = b.c, b.c
        else:
            st["ef"] = fa * b.c + (1.0 - fa) * st["ef"]
            st["es"] = sa * b.c + (1.0 - sa) * st["es"]
        st["pc"] = b.c
        st["n"] = i + 1

    def atr_of(self, view):
        """ATR at the newest closed bar (used by the harness for stop-fill slippage). None until it exists."""
        a = self._advance(view)["atr"]
        return a if a is not None and math.isfinite(a) else None

    def on_bar(self, view, position):
        st = self._advance(view)
        t = len(view) - 1
        if t + 1 < self.warm or t < self.ec or t < self.xc:
            return None
        atr = st["atr"]
        c = view[-1].c
        if position is not None:
            if position.direction == "LONG":
                if c < min(b.l for b in view[t - self.xc:t]):
                    return Exit("CH_EXIT", atr)
            else:
                if c > max(b.h for b in view[t - self.xc:t]):
                    return Exit("CH_EXIT", atr)
            return None
        if atr is None or not (atr > 0):
            return None
        hi = max(b.h for b in view[t - self.ec:t])
        lo = min(b.l for b in view[t - self.ec:t])
        if c > hi and st["ef"] > st["es"]:
            return Enter("LONG", self.mult * atr, atr)
        if c < lo and st["ef"] < st["es"]:
            return Enter("SHORT", self.mult * atr, atr)
        return None
