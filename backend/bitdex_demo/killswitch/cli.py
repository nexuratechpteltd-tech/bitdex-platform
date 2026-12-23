"""Read-only command line: ``python -m bitdex_demo.killswitch.cli status|verify-log DIR``.

Exit code 0 = OK, 2 = tripped or unverifiable. It cannot trip or reset.
Ticket creation for a human reset is a separate function (core.make_reset_ticket)
that must be run on the user's own machine with their own secret.
"""
from __future__ import annotations

import json
import os
import sys

from . import triplog
from .core import KillSwitchReader, LOG_FILE


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2 or argv[0] not in ("status", "verify-log"):
        print("usage: cli.py status|verify-log DIR", file=sys.stderr)
        return 64
    cmd, directory = argv
    if cmd == "status":
        v = KillSwitchReader(directory).verdict()
        print(json.dumps({"tripped": v.tripped, "reasons": list(v.reasons), "seq": v.seq, "log_head": v.log_head}))
        return 2 if v.tripped else 0
    res = triplog.verify_chain(os.path.join(directory, LOG_FILE))
    print(json.dumps({"ok": res.ok, "entries": res.entries, "head": res.head, "error": res.error, "bad_line": res.bad_line}))
    return 0 if res.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
