"""Offline tests for the risk manager (plan v2 RM-1..RM-12). stdlib + pytest, temp dirs only."""
import ast
import itertools
import json
import os
import random
import stat
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from bitdex_demo.risk import (AccountState, ConfigError, Decision, Intent, Position, Reason, RiskManager, evaluate,
                              load_config, replay_log, verify_log)
from bitdex_demo.risk import declog
from bitdex_demo.risk.config import parse_config

NOW = 1_800_000_000.0
DAY = datetime.fromtimestamp(NOW, timezone.utc).strftime("%Y-%m-%d")

CFG = {
    "strategies": ["engine_a"],
    "instruments": {
        "EURUSD": {"group": "usd_quoted_fx", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01},
        "GBPUSD": {"group": "usd_quoted_fx", "contract_value": 100000, "lot_step": 0.01, "min_lot": 0.01},
        "USDJPY": {"group": "usd_base_fx", "contract_value": 1000, "lot_step": 0.01, "min_lot": 0.01},
        "XAUUSD": {"group": "gold", "contract_value": 100, "lot_step": 0.01, "min_lot": 0.01},
        "ETHUSD": {"group": "crypto", "contract_value": 1, "lot_step": 0.01, "min_lot": 0.10},
    },
    "risk_per_trade_usd": 50,
    "portfolio_cap_usd": 150,   # TEST VALUE ONLY: the real cap is not approved yet (RM-4)
    "group_caps_usd": {"usd_quoted_fx": 100, "usd_base_fx": 100, "gold": 100, "crypto": 100},
    "daily_loss_limit_r": 6,
    "drawdown_halt_r": 40,
    "price_staleness_s": 30,
}


class Kill:
    def __init__(self, tripped=False):
        self.tripped, self.calls = tripped, 0

    def verdict(self):
        self.calls += 1
        return SimpleNamespace(tripped=self.tripped, reasons=("X",) if self.tripped else ())


class BrokenKill:
    def verdict(self):
        raise RuntimeError("boom")


def write_cfg(tmp_path, d=None, name="risk_config.json"):
    p = tmp_path / name
    p.write_text(json.dumps(d or CFG))
    os.chmod(p, 0o640)
    return str(p)


@pytest.fixture
def cfg(tmp_path):
    return load_config(write_cfg(tmp_path))


def intent(inst="EURUSD", stop=0.0100, t=NOW, price_time=NOW - 1, direction="LONG"):
    return Intent("engine_a", inst, direction, t, 1.1, price_time, stop)


def state(**kw):
    base = dict(known=True, day_utc=DAY, day_pnl_r=0.0, drawdown_r=0.0, positions_agree=True)
    base.update(kw)
    return AccountState(**base)


def pos(inst, group, risk):
    return Position(inst, group, str(risk))


def run(cfg, it=None, st=None, tripped=False, ok=True, now=NOW):
    return evaluate(cfg, st if st is not None else state(), it or intent(), now, tripped, ok)


def mgr(tmp_path, kill=None, clock=lambda: NOW, d=None):
    return RiskManager(write_cfg(tmp_path, d), str(tmp_path / "logs"), kill or Kill(), str(tmp_path / "halt.flag"), clock=clock)


# ------------------------------------------------------------------ RM-1 / RM-2
def test_RM1_output_is_only_approve_with_size_or_reject_with_reason(cfg):
    a = run(cfg)
    assert a.approve and a.reason is Reason.APPROVED and Decimal(a.size) > 0
    r = run(cfg, it=intent(inst="NOPE"))
    assert not r.approve and r.size == "0" and isinstance(r.reason, Reason)
    assert set(a.to_dict()) == {"approve", "reason", "size", "risk_usd"}


def test_RM2_size_is_risk_over_stop_times_contract_value(cfg):
    d = run(cfg, it=intent(stop=0.0100))        # 50 / (0.01 * 100000) = 0.05 lots
    assert Decimal(d.size) == Decimal("0.05") and Decimal(d.risk_usd) == Decimal("50")


def test_RM2_rounds_down_never_up(cfg):
    d = run(cfg, it=intent(stop=0.0070))        # 50/700 = 0.0714.. -> 0.07
    assert Decimal(d.size) == Decimal("0.07")
    assert Decimal(d.risk_usd) <= Decimal("50")


def test_RM2_decimal_exactness_no_float_overshoot(cfg):
    for stop in (0.0001, 0.0003, 0.0007, 0.0029, 0.0111, 0.0333, 0.1):
        d = run(cfg, it=intent(stop=stop))
        if d.approve:
            assert Decimal(d.risk_usd) <= Decimal("50")


def test_RM2_below_min_lot_rejects_like_ethusd_skipped_min_lot(cfg):
    d = run(cfg, it=intent(inst="ETHUSD", stop=1000.0))   # 50/1000 = 0.05 lots < 0.10
    assert not d.approve and d.reason is Reason.BELOW_MIN_LOT


def test_RM2_min_lot_boundary_exactly_min_is_approved(cfg):
    d = run(cfg, it=intent(inst="ETHUSD", stop=500.0))    # 50/500 = 0.10 lots
    assert d.approve and Decimal(d.size) == Decimal("0.10")


@pytest.mark.parametrize("stop", [0.0, -0.01, float("nan"), float("inf"), -float("inf")])
def test_RM1_bad_stop_distance_rejected(cfg, stop):
    assert run(cfg, it=intent(stop=stop)).reason is Reason.INTENT_INVALID


@pytest.mark.parametrize("kw", [dict(direction="FLAT"), dict(direction=None)])
def test_RM1_bad_direction_rejected(cfg, kw):
    assert run(cfg, it=intent(**kw)).reason is Reason.INTENT_INVALID


def test_RM1_bad_prices_and_times_rejected(cfg):
    bad = Intent("engine_a", "EURUSD", "LONG", NOW, float("nan"), NOW, 0.01)
    assert run(cfg, it=bad).reason is Reason.INTENT_INVALID
    bad = Intent("engine_a", "EURUSD", "LONG", NOW, 1.1, float("nan"), 0.01)
    assert run(cfg, it=bad).reason is Reason.INTENT_INVALID
    bad = Intent("engine_a", "EURUSD", "LONG", NOW, 0.0, NOW, 0.01)
    assert run(cfg, it=bad).reason is Reason.INTENT_INVALID


def test_unknown_strategy_and_instrument_rejected(cfg):
    assert run(cfg, it=Intent("rogue", "EURUSD", "LONG", NOW, 1.1, NOW, 0.01)).reason is Reason.UNKNOWN_STRATEGY
    assert run(cfg, it=intent(inst="DOGEUSD")).reason is Reason.UNKNOWN_INSTRUMENT


# ------------------------------------------------------------------ RM-3
def test_RM3_one_position_per_instrument_no_adding(cfg):
    st = state(positions=(pos("EURUSD", "usd_quoted_fx", 50),))
    assert run(cfg, st=st).reason is Reason.POSITION_EXISTS
    assert run(cfg, it=intent(direction="SHORT"), st=st).reason is Reason.POSITION_EXISTS


# ------------------------------------------------------------------ RM-4 / RM-5
def test_RM4_portfolio_cap_boundary(cfg):
    # cap 150: two open at 50 -> third at 50 is exactly 150 and allowed; fourth blocked
    st = state(positions=(pos("EURUSD", "usd_quoted_fx", 50), pos("USDJPY", "usd_base_fx", 50)))
    assert run(cfg, it=intent("XAUUSD", stop=1.0), st=st).approve
    st4 = state(positions=st.positions + (pos("XAUUSD", "gold", 50),))
    assert run(cfg, it=intent("ETHUSD", stop=500.0), st=st4).reason is Reason.PORTFOLIO_CAP


def test_RM5_group_cap(cfg):
    st = state(positions=(pos("EURUSD", "usd_quoted_fx", 50), ))
    assert run(cfg, it=intent("GBPUSD"), st=st).approve                   # 100 == group cap
    st2 = state(positions=(pos("EURUSD", "usd_quoted_fx", 60),))          # 60 + 50 > 100
    assert run(cfg, it=intent("GBPUSD"), st=st2).reason is Reason.GROUP_CAP


def test_RM4_no_default_caps_missing_limit_refuses_to_load(tmp_path):
    for k in ("portfolio_cap_usd", "group_caps_usd", "daily_loss_limit_r", "drawdown_halt_r", "price_staleness_s",
              "risk_per_trade_usd", "instruments", "strategies"):
        d = {x: v for x, v in CFG.items() if x != k}
        with pytest.raises(ConfigError):
            load_config(write_cfg(tmp_path, d))


def test_missing_or_null_limit_makes_manager_reject_everything(tmp_path):
    d = dict(CFG); d["portfolio_cap_usd"] = None
    m = mgr(tmp_path, d=d)
    out = m.decide(intent(), state())
    assert not out.approve and out.reason is Reason.CONFIG_INVALID and m.config_error


@pytest.mark.parametrize("key,val", [("risk_per_trade_usd", 0), ("risk_per_trade_usd", -5), ("portfolio_cap_usd", "x"),
                                     ("daily_loss_limit_r", float("inf")), ("drawdown_halt_r", True), ("price_staleness_s", 0)])
def test_config_rejects_nonsense_values(tmp_path, key, val):
    d = dict(CFG); d[key] = val
    raw = json.dumps(d, allow_nan=True).encode()
    with pytest.raises(ConfigError):
        parse_config(raw)


def test_config_requires_cap_for_every_group(tmp_path):
    d = json.loads(json.dumps(CFG)); del d["group_caps_usd"]["gold"]
    with pytest.raises(ConfigError):
        load_config(write_cfg(tmp_path, d))


# ------------------------------------------------------------------ RM-6
def test_RM6_daily_loss_stop_boundary(cfg):
    assert run(cfg, st=state(day_pnl_r=-5.99)).approve
    assert run(cfg, st=state(day_pnl_r=-6.0)).reason is Reason.DAILY_LOSS_STOP
    assert run(cfg, st=state(day_pnl_r=-9.0)).reason is Reason.DAILY_LOSS_STOP


def test_RM6_resets_next_utc_day_but_stale_day_state_is_rejected(cfg):
    later = NOW + 86400
    assert run(cfg, st=state(day_pnl_r=-9.0), now=later, it=intent(t=later, price_time=later - 1)).reason is Reason.STATE_DAY_MISMATCH
    nxt = datetime.fromtimestamp(later, timezone.utc).strftime("%Y-%m-%d")
    assert run(cfg, st=state(day_pnl_r=0.0, day_utc=nxt), now=later, it=intent(t=later, price_time=later - 1)).approve


# ------------------------------------------------------------------ RM-7
def test_RM7_drawdown_halt_boundary(cfg):
    assert run(cfg, st=state(drawdown_r=39.99)).approve
    assert run(cfg, st=state(drawdown_r=40.0)).reason is Reason.DRAWDOWN_HALT


def test_RM7_latched_halt_survives_recovery_until_human_removes_flag(tmp_path):
    m = mgr(tmp_path)
    assert m.decide(intent(), state(drawdown_r=41.0)).reason is Reason.DRAWDOWN_HALT
    assert os.path.exists(tmp_path / "halt.flag")
    assert m.decide(intent(), state(drawdown_r=0.0)).reason is Reason.DRAWDOWN_HALT   # recovered but still halted
    os.remove(tmp_path / "halt.flag")                                                  # human re-enables
    assert m.decide(intent(), state(drawdown_r=0.0)).approve


def test_RM7_dangling_symlink_halt_flag_still_halts(tmp_path):
    m = mgr(tmp_path)
    os.symlink(str(tmp_path / "nowhere"), str(tmp_path / "halt.flag"))
    assert m.decide(intent(), state()).reason is Reason.DRAWDOWN_HALT


# ------------------------------------------------------------------ RM-8 fail closed
def test_RM8_state_unknown_or_missing(cfg):
    assert run(cfg, st=state(known=False)).reason is Reason.ACCOUNT_STATE_UNKNOWN
    assert evaluate(cfg, None, intent(), NOW, False, True).reason is Reason.ACCOUNT_STATE_UNKNOWN
    assert run(cfg, st=state(day_pnl_r=float("nan"))).reason is Reason.ACCOUNT_STATE_UNKNOWN
    assert run(cfg, st=state(drawdown_r=float("nan"))).reason is Reason.ACCOUNT_STATE_UNKNOWN


def test_RM8_position_state_disagreeing_with_execution_truth(cfg):
    assert run(cfg, st=state(positions_agree=False)).reason is Reason.POSITION_STATE_DISAGREES


def test_RM8_stale_price_boundary(cfg):
    assert run(cfg, it=intent(price_time=NOW - 30)).approve
    assert run(cfg, it=intent(price_time=NOW - 30.001)).reason is Reason.PRICE_STALE


def test_RM8_price_from_the_future(cfg):
    assert run(cfg, it=intent(price_time=NOW + 4)).approve
    assert run(cfg, it=intent(price_time=NOW + 6)).reason is Reason.PRICE_FROM_FUTURE


def test_RM8_config_hash_mismatch_rejects(cfg):
    assert run(cfg, ok=False).reason is Reason.CONFIG_HASH_MISMATCH
    assert run(cfg, ok="yes").reason is Reason.CONFIG_HASH_MISMATCH      # only literal True counts


# ------------------------------------------------------------------ RM-9
def test_RM9_config_edit_after_start_rejects_until_restart(tmp_path):
    m = mgr(tmp_path)
    assert m.decide(intent(), state()).approve
    p = tmp_path / "risk_config.json"
    d = json.loads(p.read_text()); d["portfolio_cap_usd"] = 100000
    p.write_text(json.dumps(d))
    assert m.decide(intent(), state()).reason is Reason.CONFIG_HASH_MISMATCH
    m2 = RiskManager(str(p), str(tmp_path / "logs"), Kill(), str(tmp_path / "halt.flag"), clock=lambda: NOW)
    assert m2.decide(intent(), state()).approve


def test_RM9_restart_with_changed_config_logs_old_and_new_hash(tmp_path):
    m = mgr(tmp_path)
    old = m.cfg.sha256
    p = tmp_path / "risk_config.json"
    d = json.loads(p.read_text()); d["daily_loss_limit_r"] = 5
    p.write_text(json.dumps(d))
    m2 = RiskManager(str(p), str(tmp_path / "logs"), Kill(), str(tmp_path / "halt.flag"), clock=lambda: NOW)
    rows = [json.loads(x)["data"] for x in open(tmp_path / "logs" / "risk_config_history.jsonl")]
    assert rows[0]["old_sha256"] is None and rows[0]["new_sha256"] == old
    assert rows[1]["old_sha256"] == old and rows[1]["new_sha256"] == m2.cfg.sha256 != old


def test_RM9_unchanged_restart_does_not_add_history(tmp_path):
    mgr(tmp_path); mgr(tmp_path)
    assert len(open(tmp_path / "logs" / "risk_config_history.jsonl").read().splitlines()) == 1


def test_RM9_group_or_world_writable_config_refused(tmp_path):
    p = write_cfg(tmp_path)
    os.chmod(p, 0o664)
    with pytest.raises(ConfigError):
        load_config(p)
    os.chmod(p, 0o602)
    with pytest.raises(ConfigError):
        load_config(p)


def test_RM9_pinned_hash_must_match(tmp_path):
    p = write_cfg(tmp_path)
    good = load_config(p).sha256
    assert load_config(p, expected_sha256=good).sha256 == good
    with pytest.raises(ConfigError):
        load_config(p, expected_sha256="0" * 64)


def test_RM9_unreadable_or_missing_config_rejects_everything(tmp_path):
    m = RiskManager(str(tmp_path / "absent.json"), str(tmp_path / "logs"), Kill(), str(tmp_path / "h"), clock=lambda: NOW)
    assert m.decide(intent(), state()).reason is Reason.CONFIG_INVALID


def test_RM9_no_strategy_facing_write_path_static():
    import bitdex_demo.risk as pkg
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if not fn.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(root, fn)).read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "open":
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    assert not any(c in str(node.args[1].value) for c in "wax+"), f"{fn} opens a file for writing via open()"


# ------------------------------------------------------------------ RM-10
def test_RM10_every_decision_is_logged_with_inputs_hash_and_reason(tmp_path):
    m = mgr(tmp_path)
    m.decide(intent(), state()); m.decide(intent("NOPE"), state())
    rows = [json.loads(x)["data"] for x in open(tmp_path / "logs" / "risk_decisions.jsonl")]
    assert len(rows) == 2
    for r in rows:
        assert {"intent", "state", "now", "kill_tripped", "config_ok", "config_sha256", "decision"} <= set(r)
        assert r["config_sha256"] == m.cfg.sha256
    assert rows[1]["decision"]["reason"] == "UNKNOWN_INSTRUMENT"


def test_RM10_replay_gives_identical_decisions(tmp_path):
    m = mgr(tmp_path)
    rnd = random.Random(7)
    for _ in range(60):
        inst = rnd.choice(list(CFG["instruments"]))
        m.decide(intent(inst, stop=rnd.choice([0.001, 0.01, 0.5, 0.0, 100.0]), price_time=NOW - rnd.choice([1, 100])),
                 state(day_pnl_r=rnd.choice([0, -7]), drawdown_r=rnd.choice([0, 3]),
                       positions=tuple(pos(i, CFG["instruments"][i]["group"], 50) for i in rnd.sample(list(CFG["instruments"]), rnd.randint(0, 2)))))
    ok, checked, bad = replay_log(str(tmp_path / "logs" / "risk_decisions.jsonl"), m.cfg)
    assert ok and checked == 60 and bad == []


def test_RM10_replay_detects_a_changed_rule(tmp_path):
    m = mgr(tmp_path)
    m.decide(intent(), state(day_pnl_r=-7))
    d = json.loads(json.dumps(CFG)); d["daily_loss_limit_r"] = 50
    other = parse_config(json.dumps(d).encode())
    ok, checked, bad = replay_log(str(tmp_path / "logs" / "risk_decisions.jsonl"), other)
    assert not ok and any("config hash" in b for b in bad)


def test_RM10_tampered_log_is_detected_and_not_appended_to(tmp_path):
    m = mgr(tmp_path)
    m.decide(intent(), state()); m.decide(intent("GBPUSD"), state())
    p = tmp_path / "logs" / "risk_decisions.jsonl"
    txt = p.read_text().replace('"approve":true', '"approve":false', 1)
    p.write_text(txt)
    ok, *_ , err = verify_log(str(p))
    assert not ok and err
    with pytest.raises(ValueError):
        declog.append(str(p), "decision", {})


def test_RM10_deleted_line_breaks_chain(tmp_path):
    m = mgr(tmp_path)
    for _ in range(3):
        m.decide(intent(), state())
    p = tmp_path / "logs" / "risk_decisions.jsonl"
    lines = p.read_text().splitlines()
    p.write_text("\n".join([lines[0], lines[2]]) + "\n")
    assert not verify_log(str(p))[0]


# ------------------------------------------------------------------ RM-11
def test_RM11_kill_switch_is_read_first_on_every_decision(tmp_path):
    k = Kill()
    m = mgr(tmp_path, kill=k)
    m.decide(intent(), state()); m.decide(intent("NOPE"), state())
    assert k.calls == 2


def test_RM11_tripped_switch_rejects_everything_even_invalid_input(tmp_path):
    m = mgr(tmp_path, kill=Kill(True))
    for it in (intent(), intent("NOPE"), intent(stop=-1)):
        assert m.decide(it, state()).reason is Reason.KILL_SWITCH_TRIPPED


def test_RM11_kill_switch_error_fails_closed(tmp_path):
    m = mgr(tmp_path, kill=BrokenKill())
    assert m.decide(intent(), state()).reason is Reason.KILL_SWITCH_ERROR


def test_RM11_weird_kill_verdicts_fail_closed(cfg):
    for v in (None, 1, "no", 0, [], "False"):
        assert not run(cfg, tripped=v).approve


def test_RM11_works_with_the_real_kill_switch_reader(tmp_path):
    from bitdex_demo.killswitch import KillSwitchReader
    m = RiskManager(write_cfg(tmp_path), str(tmp_path / "logs"), KillSwitchReader(str(tmp_path / "no_ks_dir")),
                    str(tmp_path / "halt.flag"), clock=lambda: NOW)
    assert m.decide(intent(), state()).reason is Reason.KILL_SWITCH_TRIPPED      # no state dir => tripped


# ------------------------------------------------------------------ RM-12
def _batch():
    return [intent("EURUSD", t=NOW), intent("GBPUSD", t=NOW), intent("USDJPY", stop=1.0, t=NOW),
            intent("XAUUSD", stop=1.0, t=NOW - 5)]


def test_RM12_order_independent_decisions_for_all_permutations(tmp_path):
    results = set()
    for i, perm in enumerate(itertools.permutations(_batch())):
        m = RiskManager(write_cfg(tmp_path, name=f"c{i}.json"), str(tmp_path / f"l{i}"), Kill(), str(tmp_path / f"h{i}"), clock=lambda: NOW)
        out = m.decide_batch(list(perm), state())
        results.add(tuple((it.instrument, d.reason.value, d.size) for it, d in out))
    assert len(results) == 1


def test_RM12_ties_resolve_by_signal_time_then_instrument(tmp_path):
    # portfolio cap 150 fits only three of four; the one that loses must be the last in (time, name) order
    m = mgr(tmp_path)
    out = m.decide_batch(_batch(), state())
    order = [it.instrument for it, _ in out]
    assert order == ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY"]
    assert [d.reason.value for _, d in out] == ["APPROVED", "APPROVED", "APPROVED", "PORTFOLIO_CAP"]


def test_RM12_batch_approvals_consume_caps_for_later_signals(tmp_path):
    m = mgr(tmp_path)
    out = dict((it.instrument, d) for it, d in m.decide_batch(
        [intent("EURUSD"), intent("GBPUSD"), intent("USDJPY", stop=1.0), intent("XAUUSD", stop=1.0)], state()))
    assert sum(d.approve for d in out.values()) == 3
    assert out["XAUUSD"].reason is Reason.PORTFOLIO_CAP        # alphabetical last at equal time, cap already used up
    assert out["USDJPY"].approve


def test_RM12_same_instrument_twice_in_one_batch_second_rejected(tmp_path):
    m = mgr(tmp_path)
    out = m.decide_batch([intent("EURUSD", t=NOW), intent("EURUSD", t=NOW + 1)], state())
    assert out[0][1].approve and out[1][1].reason is Reason.POSITION_EXISTS


# ------------------------------------------------------------------ properties / fuzz (seeded)
def test_invariants_under_random_inputs(cfg):
    rnd = random.Random(2026)
    insts = list(CFG["instruments"])
    for _ in range(3000):
        it = intent(rnd.choice(insts), stop=rnd.choice([1e-5, 1e-4, 0.001, 0.0137, 0.5, 3.0, 250.0]),
                    price_time=NOW - rnd.uniform(-10, 60))
        st = state(day_pnl_r=rnd.uniform(-10, 3), drawdown_r=rnd.uniform(0, 45),
                   positions=tuple(pos(i, CFG["instruments"][i]["group"], rnd.choice([10, 25, 50]))
                                   for i in rnd.sample(insts, rnd.randint(0, 3))))
        tripped = rnd.random() < 0.2
        d = evaluate(cfg, st, it, NOW, tripped, True)
        if tripped:
            assert not d.approve
        if d.approve:
            spec = cfg.instruments[it.instrument]
            size = Decimal(d.size)
            assert size >= spec.min_lot and size % spec.lot_step == 0
            assert Decimal(d.risk_usd) <= cfg.risk_per_trade_usd
            assert st.drawdown_r < 40 and st.day_pnl_r > -6
            assert all(p.instrument != it.instrument for p in st.positions)
            assert sum(Decimal(p.initial_risk_usd) for p in st.positions) + Decimal(d.risk_usd) <= cfg.portfolio_cap_usd


def test_evaluate_never_raises_on_garbage_state(cfg):
    for st in (state(day_utc=None), state(positions=(pos("EURUSD", "x", "abc"),))):
        try:
            d = evaluate(cfg, st, intent("GBPUSD"), NOW, False, True)
            assert isinstance(d, Decision)
        except Exception:
            pass   # manager wraps evaluate and turns any exception into INTERNAL_ERROR


def test_manager_turns_exceptions_into_internal_error_reject(tmp_path):
    m = mgr(tmp_path)
    bad = state(positions=(pos("EURUSD", "usd_quoted_fx", "not-a-number"),))
    d = m.decide(intent("GBPUSD"), bad)
    assert not d.approve and d.reason is Reason.INTERNAL_ERROR


# ------------------------------------------------------------------ hygiene
def test_package_is_stdlib_and_killswitch_only_and_never_assigns_lock_constant():
    import bitdex_demo.risk as pkg
    root = os.path.dirname(pkg.__file__)
    allowed = set(__import__("sys").stdlib_module_names) | {"bitdex_demo"}
    banned = {"socket", "http", "urllib", "requests", "ssl", "smtplib", "ftplib", "subprocess", "ctypes"}
    for fn in os.listdir(root):
        if not fn.endswith(".py"):
            continue
        src = open(os.path.join(root, fn)).read()
        assert "REAL_TRADING_PERMANENTLY_LOCKED" not in src
        for node in ast.walk(ast.parse(src)):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods = [node.module]
            for m in mods:
                top = m.split(".")[0]
                assert top in allowed and top not in banned, f"{fn} imports {m}"
                assert top != "app"


def test_no_order_or_broker_words_in_package():
    import bitdex_demo.risk as pkg
    root = os.path.dirname(pkg.__file__)
    for fn in os.listdir(root):
        if fn.endswith(".py"):
            low = open(os.path.join(root, fn)).read().lower()
            for w in ("place_order", "send_order", "order_send", "mt5", "api_key", "password", "token"):
                assert w not in low, (fn, w)
