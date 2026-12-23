"""Static no-order-path check (SH-1, F-S6, T-S1). Pure AST: nothing is imported or executed."""
from __future__ import annotations
import ast, os

FORBIDDEN_IMPORT_PREFIXES = ("bitdex_demo.execution", "trader_api_adapter", "app", "socket", "ssl", "http", "urllib",
                             "requests", "httpx", "aiohttp", "websocket", "websockets", "ftplib", "smtplib",
                             "subprocess", "ctypes", "MetaTrader5", "ccxt")
FORBIDDEN_CALL_NAMES = {"place_order", "submit_order", "send_order", "create_order", "market_order", "limit_order",
                        "order_send", "close_position", "modify_order", "cancel_order", "exec", "eval", "compile",
                        "__import__"}


def scan_source(text, name="<source>"):
    """Returns a list of violation strings; empty means clean."""
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [f"{name}: unparseable ({e.msg})"]
    bad = []
    for n in ast.walk(tree):
        mods = []
        if isinstance(n, ast.Import):
            mods = [a.name for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            mods = [("." * n.level) + (n.module or "")]
            if n.level and (n.module or "").split(".")[0] in ("execution",):
                mods.append("bitdex_demo.execution")
            if n.level and not n.module:
                mods += [a.name for a in n.names]
        for m in mods:
            base = m.lstrip(".")
            if any(base == p or base.startswith(p + ".") for p in FORBIDDEN_IMPORT_PREFIXES) or base == "execution" \
                    or base.startswith("execution."):
                bad.append(f"{name}:{n.lineno}: forbidden import {m}")
        if isinstance(n, ast.Call):
            f = n.func
            fn = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            if fn in FORBIDDEN_CALL_NAMES:
                bad.append(f"{name}:{n.lineno}: forbidden call {fn}")
        if isinstance(n, ast.Attribute) and n.attr in FORBIDDEN_CALL_NAMES - {"exec", "eval", "compile"}:
            bad.append(f"{name}:{n.lineno}: forbidden attribute {n.attr}")
    return sorted(set(bad))


def scan_paths(paths):
    out = []
    for p in paths:
        with open(p, "r", encoding="utf-8") as f:
            out += scan_source(f.read(), os.path.basename(p))
    return out


def scan_package_dir(directory):
    files = [os.path.join(directory, f) for f in sorted(os.listdir(directory)) if f.endswith(".py")]
    return scan_paths(files)
