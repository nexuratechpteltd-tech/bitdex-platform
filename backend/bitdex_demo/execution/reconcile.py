"""Three-way reconciliation (EX-2/EX-3/EX-6/EX-7). Pure: it reads, compares and reports. It cannot send an order."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from .types import Mismatch, MismatchClass as M, Snapshot


@dataclass(frozen=True)
class ReconcileConfig:
    price_tolerance_frac: Decimal       # allowed |fill - expected| / expected
    fill_grace_s: float                 # how long a submitted order may lack a fill
    clock_skew_limit_s: float = 5.0     # plan v2 EX-7 proposed limit


def take_snapshot(broker, now) -> Snapshot:
    try:
        st = broker.server_time()
        orders, trades, complete = broker.fetch_history()
        positions = broker.fetch_positions()
        return Snapshot(True, now, st, bool(complete), tuple(orders), tuple(trades), tuple(positions))
    except Exception as e:                       # the message is never kept: it may carry credentials
        return Snapshot(False, now, error=type(e).__name__)


def _d(x):
    try:
        v = Decimal(str(x))
        return v if v.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def reconcile(intents, local_positions, snap: Snapshot, cfg: ReconcileConfig, now, known_coids=None):
    """intents: list of dicts {coid, instrument, side, size, expected_price, state, submitted_at} for orders believed live
    (state SUBMITTED or ADOPTED). local_positions: {instrument: (side, size_decimal)}. Returns a list of Mismatch."""
    out = []
    if not snap.ok:
        return [Mismatch(M.UNKNOWN_STATE, "snapshot", "API error: " + snap.error)]
    if not snap.complete:
        out.append(Mismatch(M.UNKNOWN_STATE, "history", "history truncated"))     # EX-6
    if abs(snap.server_time - now) > cfg.clock_skew_limit_s:
        out.append(Mismatch(M.UNKNOWN_STATE, "clock", "clock skew above limit"))  # EX-7
    if out:                                       # cannot trust any comparison on an incomplete or skewed view
        return out
    by_coid = {}
    for t in snap.trades:
        by_coid.setdefault(t.client_order_id, []).append(t)
    seen_ids = set()
    for t in snap.trades:
        if t.trade_id in seen_ids:
            out.append(Mismatch(M.DUPLICATE_FILL, t.client_order_id, "repeated trade id"))
        seen_ids.add(t.trade_id)
    known = set(known_coids) if known_coids is not None else {i["coid"] for i in intents}
    in_flight = set()            # instruments with an order still inside its fill grace window: position compare is skipped
    for i in sorted(intents, key=lambda x: x["coid"]):
        trades = by_coid.get(i["coid"], [])
        if not trades:
            if now - i["submitted_at"] > cfg.fill_grace_s:
                out.append(Mismatch(M.MISSING_FILL, i["coid"], "no fill after grace"))
            else:
                in_flight.add(i["instrument"])
            continue
        if len({t.trade_id for t in trades}) > 1:
            out.append(Mismatch(M.DUPLICATE_FILL, i["coid"], f"{len(trades)} fills for one order"))
        if any(t.side != i["side"] for t in trades):
            out.append(Mismatch(M.WRONG_SIDE, i["coid"], "fill side differs from intent"))
        total = sum((_d(t.size) or Decimal("NaN") for t in trades), Decimal(0))
        want = _d(i["size"])
        if want is None or not total.is_finite() or (len({t.trade_id for t in trades}) == 1 and total != want):
            out.append(Mismatch(M.WRONG_SIZE, i["coid"], "fill size differs from intent"))
        exp = _d(i["expected_price"])
        for t in trades:
            p = _d(t.price)
            if exp is None or p is None or exp == 0 or abs(p - exp) / abs(exp) > cfg.price_tolerance_frac:
                out.append(Mismatch(M.PRICE_DEVIATION, i["coid"], "fill price outside tolerance"))
                break
    for t_coid in sorted(set(by_coid) - known):
        out.append(Mismatch(M.ORPHAN_POSITION, t_coid, "fill for an order with no intent"))
    bpos = {p.instrument: p for p in snap.positions}
    for inst in sorted(set(bpos) | set(local_positions)):
        if inst in in_flight:
            continue
        b, l = bpos.get(inst), local_positions.get(inst)
        if b is not None and l is None:
            out.append(Mismatch(M.ORPHAN_POSITION, inst, "broker position with no intent"))
        elif b is None and l is not None:
            out.append(Mismatch(M.PHANTOM_POSITION, inst, "local position absent at broker"))
        elif b is not None and l is not None:
            if b.side != l[0]:
                out.append(Mismatch(M.WRONG_SIDE, inst, "position side differs"))
            elif _d(b.size) != l[1]:
                out.append(Mismatch(M.WRONG_SIZE, inst, "position size differs"))
    uniq, seen = [], set()
    for m in out:                                 # deterministic, de-duplicated
        k = (m.kind, m.key)
        if k not in seen:
            seen.add(k); uniq.append(m)
    return uniq
