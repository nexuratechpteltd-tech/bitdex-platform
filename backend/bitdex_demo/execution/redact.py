"""Credential redaction (EX-11). Applied to everything the execution layer writes."""
from __future__ import annotations
import re

_KEY = re.compile(r"(token|secret|passw|api[_-]?key|signature|authorization|credential|private|bearer|cookie|totp|otp)", re.I)
_VAL = [re.compile(p) for p in (
    r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}",
    r"\b[0-9a-fA-F]{32,}\b",
    r"\b[A-Za-z0-9+/_\-]{40,}={0,2}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i)(secret|token|password|passwd|api[_-]?key|signature)\s*[=:]\s*\S+",
)]
MASK = "[REDACTED]"


def redact_str(s: str) -> str:
    for p in _VAL:
        s = p.sub(MASK, s)
    return s


def redact(o):
    if isinstance(o, dict):
        return {k: (MASK if _KEY.search(str(k)) else redact(v)) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [redact(v) for v in o]
    if isinstance(o, str):
        return redact_str(o)
    return o
