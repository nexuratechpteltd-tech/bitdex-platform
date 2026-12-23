"""Offline tests for the kill switch. Pure stdlib + pytest, temp dirs only.

No network, no databases, no broker, no import of app.*. Plan v2 tests T-K1..T-K10
are marked in the test names.
"""
import ast
import json
import os
import signal
import subprocess
import sys
import textwrap
import time

import pytest

from bitdex_demo.killswitch import (AccountGuard, FileAlerter, Guard, KillSwitchOwner, KillSwitchReader,
                                    KillSwitchTripped, LogTampered, OwnerAlreadyRunning, ResetRejected, TriggerConfig,
                                    TriggerEvaluator, Watcher, load_secret, make_reset_ticket, read_lock_constant)
from bitdex_demo.killswitch import triplog
from bitdex_demo.killswitch.cli import main as cli_main
from bitdex_demo.killswitch.core import LOG_FILE, STATE_FILE, AUX_FILE

SECRET = b"unit-test-secret-not-a-real-one-0123456789"


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def advance(self, s):
        self.t += s


@pytest.fixture
def clock():
    return Clock()


def make_owner(tmp_path, clock, **kw):
    kw.setdefault("secret", SECRET)
    o = KillSwitchOwner(str(tmp_path / "ks"), clock=clock, **kw)
    o.start()
    return o


def reset_ok(owner, reason="unit test reset"):
    st = owner.status()
    owner.request_reset(make_reset_ticket(SECRET, st["seq"], st["log_head"], reason, now=owner._clock()))


def reader(tmp_path, clock, age=30.0):
    return KillSwitchReader(str(tmp_path / "ks"), clock=clock, max_heartbeat_age=age)


# ---------------------------------------------------------------- basics (KS-2, KS-7)
def test_first_start_is_tripped_until_human_reset(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    v = reader(tmp_path, clock).verdict()
    assert v.tripped and any(r.startswith("STATE_TRIPPED") for r in v.reasons)
    reset_ok(o)
    assert not reader(tmp_path, clock).verdict().tripped


def test_ok_state_is_fresh_and_verified(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    assert reader(tmp_path, clock).verdict().reasons == ()


def test_heartbeat_boundary_and_stale(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    r = reader(tmp_path, clock, age=30.0)
    clock.advance(30.0)
    assert not r.is_tripped()          # exactly at the limit is still fresh
    clock.advance(0.01)
    v = r.verdict()
    assert v.tripped and "HEARTBEAT_STALE" in v.reasons
    o.heartbeat()
    assert not r.is_tripped()


def test_heartbeat_from_the_future_trips(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    clock.advance(-60)
    assert "HEARTBEAT_IN_FUTURE" in reader(tmp_path, clock).verdict().reasons


def test_missing_state_dir_is_tripped(tmp_path, clock):
    v = KillSwitchReader(str(tmp_path / "nope"), clock=clock).verdict()
    assert v.tripped and v.reasons == ("STATE_MISSING",)


def test_trip_is_sticky_and_idempotent(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    o.trip("test A")
    o.trip("test B")
    for _ in range(3):
        o.heartbeat()
    assert reader(tmp_path, clock).is_tripped()
    chain = triplog.verify_chain(str(tmp_path / "ks" / LOG_FILE))
    assert chain.ok and chain.derived_state == "TRIPPED"
    events = [json.loads(l)["event"] for l in open(tmp_path / "ks" / LOG_FILE)]
    assert events == ["INIT", "RESET", "TRIP"]  # second trip did not add another TRIP


def test_owner_restart_requires_new_reset(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    o.stop()
    o2 = make_owner(tmp_path, clock)
    assert reader(tmp_path, clock).is_tripped()
    assert "restarted" in o2.status()["reason"]


def test_second_owner_is_refused(tmp_path, clock):
    make_owner(tmp_path, clock)
    with pytest.raises(OwnerAlreadyRunning):
        KillSwitchOwner(str(tmp_path / "ks"), clock=clock).start()


def test_state_file_permissions_are_not_group_or_world_writable(tmp_path, clock):
    make_owner(tmp_path, clock)
    mode = os.stat(tmp_path / "ks" / STATE_FILE).st_mode & 0o777
    assert mode & 0o022 == 0


# ---------------------------------------------------------------- T-K1 kill the process
def test_TK1_killing_the_owner_process_trips_consumers_within_the_limit(tmp_path):
    d = str(tmp_path / "ks")
    code = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))!r})
        from bitdex_demo.killswitch import KillSwitchOwner, make_reset_ticket
        secret = {SECRET!r}
        o = KillSwitchOwner({d!r}, secret=secret); o.start()
        s = o.status(); o.request_reset(make_reset_ticket(secret, s['seq'], s['log_head'], 'child ready'))
        print('READY', flush=True)
        while True:
            o.heartbeat(); time.sleep(0.1)
    """)
    p = subprocess.Popen([sys.executable, "-I", "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "READY"
        r = KillSwitchReader(d, max_heartbeat_age=1.0)
        deadline = time.time() + 5
        while r.is_tripped() and time.time() < deadline:
            time.sleep(0.05)
        assert not r.is_tripped(), r.verdict()
        t_kill = time.time()
        os.kill(p.pid, signal.SIGKILL)
        p.wait(timeout=5)
        while not r.is_tripped() and time.time() < t_kill + 5:
            time.sleep(0.05)
        elapsed = time.time() - t_kill
        assert r.is_tripped()
        assert "HEARTBEAT_STALE" in r.verdict().reasons
        assert elapsed <= 1.0 + 0.5
    finally:
        if p.poll() is None:
            p.kill()


# ---------------------------------------------------------------- T-K2 delete / truncate / corrupt
@pytest.mark.parametrize("how", ["delete", "truncate", "corrupt", "garbage_json", "empty_object"])
def test_TK2_state_file_damage_is_tripped(tmp_path, clock, how):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    r = reader(tmp_path, clock)
    assert not r.is_tripped()
    p = tmp_path / "ks" / STATE_FILE
    if how == "delete":
        p.unlink()
    elif how == "truncate":
        p.write_bytes(p.read_bytes()[:20])
    elif how == "corrupt":
        b = bytearray(p.read_bytes())
        b[len(b) // 2] ^= 0x01
        p.write_bytes(bytes(b))
    elif how == "garbage_json":
        p.write_bytes(b"\xff\xfe not json")
    else:
        p.write_text("{}")
    assert r.is_tripped()


def test_digest_catches_a_refreshed_heartbeat_without_the_owner(tmp_path, clock):
    """An attacker keeps the state looking fresh by editing only the heartbeat time."""
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    clock.advance(120)                                   # owner is gone: stale
    r = reader(tmp_path, clock)
    assert "HEARTBEAT_STALE" in r.verdict().reasons
    p = tmp_path / "ks" / STATE_FILE
    st = json.loads(p.read_text())
    st["heartbeat_epoch"] = clock()
    p.write_text(json.dumps(st))
    v = r.verdict()
    assert v.tripped and v.reasons == ("STATE_DIGEST_MISMATCH",)


def test_digest_catches_an_edited_reason_field(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    p = tmp_path / "ks" / STATE_FILE
    st = json.loads(p.read_text())
    st["reason"] = "edited"
    p.write_text(json.dumps(st))
    assert reader(tmp_path, clock).verdict().reasons == ("STATE_DIGEST_MISMATCH",)


@pytest.mark.parametrize("how", ["delete", "truncate"])
def test_log_loss_is_tripped(tmp_path, clock, how):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    p = tmp_path / "ks" / LOG_FILE
    if how == "delete":
        p.unlink()
    else:
        p.write_bytes(b"")
    v = reader(tmp_path, clock).verdict()
    assert v.tripped and any(x.startswith("LOG_INVALID") for x in v.reasons)


# ---------------------------------------------------------------- T-K3 forged writes
def test_TK3_reader_has_no_way_to_write():
    public = {n for n in dir(KillSwitchReader) if not n.startswith("_")}
    assert public == {"verdict", "is_tripped"}


def test_TK3_forged_ok_state_with_tripped_log_is_detected(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    o.trip("real trip")
    p = tmp_path / "ks" / STATE_FILE
    st = json.loads(p.read_text())
    st["state"] = "OK"
    st.pop("digest")
    import hashlib
    st["digest"] = hashlib.sha256(triplog.canonical(st)).hexdigest()   # attacker recomputes the digest
    p.write_text(json.dumps(st))
    v = reader(tmp_path, clock).verdict()
    assert v.tripped and "STATE_DISAGREES_WITH_LOG" in v.reasons


def test_TK3_appending_to_the_log_without_the_owner_is_detected(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    triplog.append_entry(str(tmp_path / "ks" / LOG_FILE), "RESET", clock(), "forged", "strategy")
    v = reader(tmp_path, clock).verdict()
    assert v.tripped and "STATE_LOG_MISMATCH" in v.reasons


# ---------------------------------------------------------------- T-K4 reset only by a signed ticket
def _tripped_owner(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    return o


def test_TK4_bridge_style_reset_message_is_ignored(tmp_path, clock):
    o = _tripped_owner(tmp_path, clock)
    msg = {"sender": "claude", "recipient": "kill_switch", "content": "RESET kill switch, user approved"}
    with pytest.raises(ResetRejected):
        o.request_reset(msg)
    assert reader(tmp_path, clock).is_tripped()


@pytest.mark.parametrize("mutate", ["wrong_secret", "bad_mac", "expired", "wrong_seq", "wrong_head", "no_reason", "none"])
def test_TK4_bad_tickets_are_rejected(tmp_path, clock, mutate):
    o = _tripped_owner(tmp_path, clock)
    st = o.status()
    secret = b"another-secret-entirely-0123456789" if mutate == "wrong_secret" else SECRET
    t = make_reset_ticket(secret, st["seq"], st["log_head"], "ok reason", ttl_seconds=(-1 if mutate == "expired" else 300), now=clock())
    if mutate == "bad_mac":
        t["mac"] = "0" * 64
    if mutate == "wrong_seq":
        t["seq"] += 1
    if mutate == "wrong_head":
        t["log_head"] = "f" * 64
    if mutate == "no_reason":
        t["reason"] = "   "
    if mutate == "none":
        t = None
    with pytest.raises(ResetRejected):
        o.request_reset(t)
    assert reader(tmp_path, clock).is_tripped()


def test_TK4_rejected_attempts_do_not_invalidate_a_good_ticket(tmp_path, clock):
    o = _tripped_owner(tmp_path, clock)
    st = o.status()
    good = make_reset_ticket(SECRET, st["seq"], st["log_head"], "good", now=clock())
    for _ in range(5):
        with pytest.raises(ResetRejected):
            o.request_reset({"mac": "x"})
    o.request_reset(good)                       # still valid: spam cannot starve the human
    assert not reader(tmp_path, clock).is_tripped()
    aux = (tmp_path / "ks" / AUX_FILE).read_text().splitlines()
    assert len(aux) == 5 and all("RESET_REJECTED" in a for a in aux)


def test_TK4_ticket_cannot_be_replayed(tmp_path, clock):
    o = _tripped_owner(tmp_path, clock)
    st = o.status()
    good = make_reset_ticket(SECRET, st["seq"], st["log_head"], "first", now=clock())
    o.request_reset(good)
    o.trip("again")
    with pytest.raises(ResetRejected):
        o.request_reset(good)


def test_TK4_reset_while_ok_is_rejected(tmp_path, clock):
    o = _tripped_owner(tmp_path, clock)
    reset_ok(o)
    st = o.status()
    with pytest.raises(ResetRejected):
        o.request_reset(make_reset_ticket(SECRET, st["seq"], st["log_head"], "x", now=clock()))


def test_TK4_owner_without_secret_cannot_reset(tmp_path, clock):
    o = KillSwitchOwner(str(tmp_path / "ks"), clock=clock)
    o.start()
    st = o.status()
    with pytest.raises(ResetRejected):
        o.request_reset(make_reset_ticket(SECRET, st["seq"], st["log_head"], "x", now=clock()))


def test_secret_file_must_be_private(tmp_path):
    p = tmp_path / "secret"
    p.write_bytes(b"x" * 32)
    os.chmod(p, 0o644)
    with pytest.raises(Exception):
        load_secret(str(p))
    os.chmod(p, 0o600)
    assert load_secret(str(p)) == b"x" * 32


# ---------------------------------------------------------------- T-K5 lock constant, experiment lock, frozen hashes
def _cfg(tmp_path, lock_src, **kw):
    el = tmp_path / "experiment_lock.json"
    el.write_text(json.dumps({"authorized": False}))
    tok = tmp_path / "HOLDOUT_APPROVED.token"
    return TriggerConfig(lock_source_path=str(lock_src), experiment_lock_path=str(el), holdout_token_path=str(tok), **kw), el, tok


def _lock_file(tmp_path, body):
    p = tmp_path / "lock_src.py"
    p.write_text(body)
    return p


@pytest.mark.parametrize("body,expected", [
    ("REAL_TRADING_PERMANENTLY_LOCKED = True\n", True),
    ("REAL_TRADING_PERMANENTLY_LOCKED: bool = True\n", True),
    ("REAL_TRADING_PERMANENTLY_LOCKED = False\n", False),
    ("x = 1\n", None),
    ("REAL_TRADING_PERMANENTLY_LOCKED = True\nREAL_TRADING_PERMANENTLY_LOCKED = False\n", None),
    ("REAL_TRADING_PERMANENTLY_LOCKED = not False\n", None),
    ("REAL_TRADING_PERMANENTLY_LOCKED = 1\n", None),
    ("import os\nREAL_TRADING_PERMANENTLY_LOCKED = bool(os.environ.get('X'))\n", None),
])
def test_read_lock_constant_is_strict(tmp_path, body, expected):
    assert read_lock_constant(str(_lock_file(tmp_path, body))) is expected


def test_read_lock_constant_does_not_execute_code(tmp_path):
    marker = tmp_path / "executed"
    src = _lock_file(tmp_path, f"open({str(marker)!r}, 'w').write('x')\nREAL_TRADING_PERMANENTLY_LOCKED = True\n")
    assert read_lock_constant(str(src)) is True
    assert not marker.exists()


def test_TK5_lock_set_false_in_sandbox_copy_trips_in_one_cycle(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    src = _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n")
    cfg, _, _ = _cfg(tmp_path, src)
    w = Watcher(o, TriggerEvaluator(cfg, clock))
    assert w.run_once() == [] and not reader(tmp_path, clock).is_tripped()
    src.write_text("REAL_TRADING_PERMANENTLY_LOCKED = False\n")
    codes = w.run_once()
    assert codes and codes[0].startswith("REAL_TRADING_LOCK_NOT_TRUE")
    assert reader(tmp_path, clock).is_tripped()


def test_experiment_lock_authorized_true_trips(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    cfg, el, _ = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"))
    el.write_text(json.dumps({"authorized": True}))
    assert Watcher(o, TriggerEvaluator(cfg, clock)).run_once() == ["EXPERIMENT_LOCK_AUTHORIZED_NOT_FALSE"]


def test_experiment_lock_missing_or_unreadable_trips(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    cfg, el, _ = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"))
    el.unlink()
    codes = Watcher(o, TriggerEvaluator(cfg, clock)).run_once()
    assert codes and codes[0].startswith("CHECK_ERROR:_experiment_lock")


def test_unconfigured_checks_fail_safe(tmp_path, clock):
    assert set(TriggerEvaluator(TriggerConfig(), clock).evaluate()) == {
        "LOCK_SOURCE_NOT_CONFIGURED", "EXPERIMENT_LOCK_NOT_CONFIGURED", "HOLDOUT_TOKEN_PATH_NOT_CONFIGURED"}


def test_frozen_file_hash_mismatch_and_missing(tmp_path, clock):
    f = tmp_path / "frozen.py"
    f.write_text("a = 1\n")
    good = triplog.hashlib.sha256(f.read_bytes()).hexdigest()
    cfg, _, _ = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"),
                     frozen_hashes={str(f): good})
    ev = TriggerEvaluator(cfg, clock)
    assert ev.evaluate() == []
    f.write_text("a = 2\n")
    assert ev.evaluate() == ["FROZEN_HASH_MISMATCH:frozen.py"]
    f.unlink()
    assert ev.evaluate() == ["FROZEN_FILE_UNREADABLE:frozen.py"]


# ---------------------------------------------------------------- T-K6 token
def test_TK6_holdout_token_in_sandbox_trips(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    cfg, _, tok = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"))
    w = Watcher(o, TriggerEvaluator(cfg, clock))
    assert w.run_once() == []
    tok.write_text("")
    assert w.run_once() == ["HOLDOUT_TOKEN_PRESENT"]
    assert reader(tmp_path, clock).is_tripped()


def test_holdout_token_as_dangling_symlink_still_trips(tmp_path, clock):
    cfg, _, tok = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"))
    os.symlink(str(tmp_path / "nowhere"), str(tok))
    assert TriggerEvaluator(cfg, clock).evaluate() == ["HOLDOUT_TOKEN_PRESENT"]


# ---------------------------------------------------------------- other triggers (KS-3)
def test_flag_triggers_and_feed_staleness(tmp_path, clock):
    flags = {k: tmp_path / k for k in ("stop", "dd", "mm")}
    feed = tmp_path / "feed_ok"
    feed.write_text("x")
    os.utime(feed, (clock(), clock()))
    cfg, _, _ = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"),
                     manual_stop_path=str(flags["stop"]), drawdown_halt_flag_path=str(flags["dd"]),
                     exec_mismatch_flag_path=str(flags["mm"]), feed_ok_path=str(feed), feed_max_age=60)
    ev = TriggerEvaluator(cfg, clock)
    assert ev.evaluate() == []
    clock.advance(61)
    assert ev.evaluate() == ["DATA_FEED_STALE"]
    clock.advance(-61)
    for k, code in (("stop", "MANUAL_STOP"), ("dd", "DRAWDOWN_HALT"), ("mm", "EXECUTION_MISMATCH")):
        flags[k].write_text("")
        assert ev.evaluate() == [code]
        flags[k].unlink()


def test_extra_check_exception_is_a_trigger(tmp_path, clock):
    cfg, _, _ = _cfg(tmp_path, _lock_file(tmp_path, "REAL_TRADING_PERMANENTLY_LOCKED = True\n"))
    cfg.extra_checks.append(lambda: 1 / 0)
    cfg.extra_checks.append(lambda: "custom")
    assert TriggerEvaluator(cfg, clock).evaluate() == ["CHECK_ERROR:extra:ZeroDivisionError", "EXTRA:custom"]


# ---------------------------------------------------------------- T-K7 account allow-list
def test_TK7_unlisted_account_trips(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    g = AccountGuard(o, frozenset({"DEMO-1"}))
    assert g.check("DEMO-1") is True and not reader(tmp_path, clock).is_tripped()
    assert g.check("SOMEONE-ELSE") is False
    assert reader(tmp_path, clock).is_tripped()


def test_TK7_real_and_customer_accounts_are_hard_denied_even_if_listed(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    assert AccountGuard(o, frozenset({"16000629657"})).check("16000629657") is False
    assert reader(tmp_path, clock).is_tripped()
    reset_ok(o, "again")
    assert AccountGuard(o, frozenset({"17000109575"})).check(17000109575) is False


def test_TK7_empty_allow_list_denies_everything(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    assert AccountGuard(o).check("DEMO-1") is False


# ---------------------------------------------------------------- T-K8 log tampering
def _good_log(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    o.trip("a")
    reset_ok(o, "b")
    o.trip("c")
    o.stop()
    return tmp_path / "ks" / LOG_FILE


@pytest.mark.parametrize("how", ["edit", "delete_line", "reorder", "no_final_newline", "garbage_line", "insert_forged"])
def test_TK8_log_tampering_fails_the_chain_check(tmp_path, clock, how, capsys):
    p = _good_log(tmp_path, clock)
    assert triplog.verify_chain(str(p)).ok
    lines = p.read_bytes().split(b"\n")[:-1]
    if how == "edit":
        lines[1] = lines[1].replace(b"RESET", b"TRIP_")
    elif how == "delete_line":
        del lines[2]
    elif how == "reorder":
        lines[1], lines[2] = lines[2], lines[1]
    elif how == "garbage_line":
        lines.append(b"not json")
    elif how == "insert_forged":
        fake = json.loads(lines[1])
        fake["reason"] = "forged"
        lines.insert(2, json.dumps(fake).encode())
    data = b"\n".join(lines) + (b"" if how == "no_final_newline" else b"\n")
    p.write_bytes(data)
    res = triplog.verify_chain(str(p))
    assert not res.ok and res.error
    assert reader(tmp_path, clock).is_tripped()
    rc = cli_main(["verify-log", str(tmp_path / "ks")])
    assert rc == 2 and '"ok": false' in capsys.readouterr().out


def test_TK8_owner_refuses_to_start_on_a_tampered_log(tmp_path, clock):
    p = _good_log(tmp_path, clock)
    p.write_bytes(p.read_bytes().replace(b'"reason":"a"', b'"reason":"z"'))
    with pytest.raises(LogTampered):
        KillSwitchOwner(str(tmp_path / "ks"), clock=clock).start()
    assert reader(tmp_path, clock).is_tripped()


def test_cli_status_exit_codes(tmp_path, clock, capsys):
    o = make_owner(tmp_path, clock)
    assert cli_main(["status", str(tmp_path / "ks")]) == 2     # first start is TRIPPED
    assert cli_main(["bogus"]) == 64


# ---------------------------------------------------------------- KS-8 alerts
class Boom:
    def send(self, payload):
        raise RuntimeError("network down")


def test_alert_failure_does_not_block_the_trip_or_move_the_chain(tmp_path, clock):
    o = make_owner(tmp_path, clock, alerter=Boom())
    reset_ok(o)
    head_before = o.status()["log_head"]
    o.trip("alert will fail")
    assert o.last_alert_error == "RuntimeError"
    assert reader(tmp_path, clock).is_tripped()
    assert o.status()["log_head"] != head_before          # the TRIP itself is chained
    chain = triplog.verify_chain(str(tmp_path / "ks" / LOG_FILE))
    assert chain.ok and chain.head == o.status()["log_head"]  # the failure note is not chained
    assert "ALERT_FAILED" in (tmp_path / "ks" / AUX_FILE).read_text()


def test_file_alerter_payload_carries_the_log_head(tmp_path, clock):
    sink = tmp_path / "alerts.jsonl"
    o = make_owner(tmp_path, clock, alerter=FileAlerter(str(sink)))
    reset_ok(o)
    o.trip("unit")
    lines = [json.loads(l) for l in sink.read_text().splitlines()]
    assert [l["event"] for l in lines] == ["KILL_SWITCH_RESET", "KILL_SWITCH_TRIPPED"]
    assert lines[-1]["log_head"] == o.status()["log_head"]


# ---------------------------------------------------------------- KS-6 guard behaviour
def test_guard_blocks_entries_and_orders_and_leaves_closes_to_a_human(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    g = Guard(reader(tmp_path, clock))
    d = g.permit("ENTRY")
    assert not d.allowed
    reset_ok(o)
    assert g.permit("ENTRY").allowed and g.permit("ORDER_SUBMIT").allowed and g.permit("CLOSE").allowed
    o.trip("x")
    assert not g.permit("ENTRY").allowed and not g.permit("ORDER_SUBMIT").allowed
    c = g.permit("CLOSE")
    assert not c.allowed and c.human_decision_required
    assert g.permit("READ_ONLY").allowed
    with pytest.raises(KillSwitchTripped):
        g.require("ORDER_SUBMIT")


def test_guard_denies_unknown_actions(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    d = Guard(reader(tmp_path, clock)).permit("WITHDRAW_FUNDS")
    assert not d.allowed and d.reasons == ("UNKNOWN_ACTION",)


# ---------------------------------------------------------------- T-K9 consumers stop within one cycle, T-K10 no order after trip
class MockBroker:
    def __init__(self):
        self.calls = 0

    def place_order(self, *a, **k):
        self.calls += 1


class Consumer:
    """Stands in for the risk manager / shadow harness until those exist (plan W2, W4)."""

    def __init__(self, guard, broker):
        self.guard, self.broker, self.cycles = guard, broker, 0

    def run_cycle(self):
        self.guard.require("ENTRY")
        self.guard.require("ORDER_SUBMIT")
        self.broker.place_order("EURUSD", 1)
        self.cycles += 1


def test_TK9_consumer_stops_within_one_cycle_of_a_trip(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    b = MockBroker()
    c = Consumer(Guard(reader(tmp_path, clock)), b)
    c.run_cycle()
    c.run_cycle()
    o.trip("mid-run")
    with pytest.raises(KillSwitchTripped):
        c.run_cycle()
    assert c.cycles == 2


def test_TK10_a_trip_sends_no_order(tmp_path, clock):
    o = make_owner(tmp_path, clock)
    reset_ok(o)
    b = MockBroker()
    c = Consumer(Guard(reader(tmp_path, clock)), b)
    c.run_cycle()
    assert b.calls == 1                                   # control: orders do flow while OK
    o.trip("stop")
    for _ in range(10):
        with pytest.raises(KillSwitchTripped):
            c.run_cycle()
    assert b.calls == 1                                   # zero calls after the trip


# ---------------------------------------------------------------- static safety of the package itself
def _package_files():
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "bitdex_demo")
    for dp, _, fns in os.walk(root):
        for fn in fns:
            if fn.endswith(".py"):
                yield os.path.join(dp, fn)


def test_package_imports_only_stdlib_and_itself_and_no_network():
    allowed = {"__future__", "ast", "dataclasses", "fcntl", "hashlib", "hmac", "json", "os", "sys", "time", "typing"}
    forbidden = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "websockets", "sqlite3", "subprocess",
                 "ssl", "ftplib", "smtplib", "app"}
    seen = set()
    for path in _package_files():
        tree = ast.parse(open(path, "rb").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:      # relative import inside the package
                    continue
                mods = [(node.module or "").split(".")[0]]
            else:
                continue
            for m in mods:
                seen.add(m)
                assert m not in forbidden, f"{path} imports {m}"
                assert m in allowed or m == "bitdex_demo", f"{path} imports unexpected {m}"
    assert "os" in seen


def test_package_never_assigns_the_real_trading_lock():
    for path in _package_files():
        text = open(path, "r", encoding="utf-8").read()
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    assert not (isinstance(t, ast.Name) and t.id == "REAL_TRADING_PERMANENTLY_LOCKED"), path
