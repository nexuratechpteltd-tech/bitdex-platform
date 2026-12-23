"""Out-of-band alert sinks (plan KS-8).

Only a local file sink is implemented. A network channel (email, chat app) is
NOT implemented here because it needs network access and credentials, which
need the user's approval. Until then KS-8 is only PARTIALLY met: the payload
includes the log head hash so a later copy can anchor the chain.
"""
from __future__ import annotations

import json
import os


class FileAlerter:
    def __init__(self, path: str):
        self._path = path

    def send(self, payload: dict) -> None:
        line = json.dumps(payload, sort_keys=True) + "\n"
        fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
