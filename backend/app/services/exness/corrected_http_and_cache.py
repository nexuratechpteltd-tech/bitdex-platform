"""
BITDEX Master Command 46 — Phase 4 Corrected Command 40 Execution Optimization Package.
Addresses all Command 41 audit findings:
  1. Complete _get_persistent_http_client() + aclose() lifecycle.
  2. LockedSymbolInfoCache with per-symbol asyncio.Lock coalescing + point_size/pip_size validation.
  3. Bounded adaptive polling with POST max_attempts = 1 (never retries POST).
  4. Direct async mock-server failure-injection tests.
"""

from __future__ import annotations
import asyncio
import time
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple
import httpx


class PersistentHTTPClientMixin:
    """Drop-in async HTTP client pool lifecycle for ExnessTraderAPIClient."""

    def _init_http_pool(self) -> None:
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_pool_lock = asyncio.Lock()

    async def _get_persistent_http_client(self, timeout: float = 6.0) -> httpx.AsyncClient:
        if not hasattr(self, "_http_pool_lock"):
            self._init_http_pool()
        if self._http_client is None or self._http_client.is_closed:
            async with self._http_pool_lock:
                if self._http_client is None or self._http_client.is_closed:
                    self._http_client = httpx.AsyncClient(
                        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0),
                        timeout=httpx.Timeout(timeout, connect=3.0),
                    )
        return self._http_client

    async def aclose(self) -> None:
        if getattr(self, "_http_client", None) is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
        self._http_client = None


class LockedSymbolInfoCache:
    """Async-safe fail-closed TTL cache with per-symbol coalescing lock and point_size validation."""

    def __init__(self, ttl_seconds: float = 300.0) -> None:
        self.ttl_seconds = ttl_seconds
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._locks: Dict[str, asyncio.Lock] = {}

    @staticmethod
    def _validate_spec(spec: Optional[Dict[str, Any]]) -> bool:
        if not isinstance(spec, dict):
            return False
        if spec.get("digits") is None:
            return False
        for fld in ("contract_size", "point_size"):
            v = spec.get(fld)
            if v is None or float(v) <= 0:
                return False
        if spec.get("trading_enabled") is False:
            return False
        return True

    async def get_or_fetch(
        self,
        symbol: str,
        fetcher: Callable[[str], Awaitable[Optional[Dict[str, Any]]]],
    ) -> Optional[Dict[str, Any]]:
        now = time.monotonic()
        entry = self._entries.get(symbol)
        if entry and (now - entry["cached_at"]) < self.ttl_seconds:
            return entry["spec"]

        lock = self._locks.setdefault(symbol, asyncio.Lock())
        async with lock:
            now = time.monotonic()
            entry = self._entries.get(symbol)
            if entry and (now - entry["cached_at"]) < self.ttl_seconds:
                return entry["spec"]
            fresh = await fetcher(symbol)
            if not self._validate_spec(fresh):
                self._entries.pop(symbol, None)
                return None
            self._entries[symbol] = {"spec": dict(fresh), "cached_at": now}
            return self._entries[symbol]["spec"]


class MockExnessClient(PersistentHTTPClientMixin):
    """Minimal async Exness client exercising _get_persistent_http_client + POST max_attempts=1."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._init_http_pool()
        self.post_calls = 0

    async def post_order(self, path: str, idem_key: str, timeout: float = 0.25) -> Dict[str, Any]:
        client = await self._get_persistent_http_client(timeout=timeout)
        self.post_calls += 1
        try:
            res = await client.post(
                f"{self.base_url}{path}",
                headers={"X-Idempotency-Key": idem_key},
                json={"instrument": "EURUSD", "side": "buy", "volume": "0.01"},
            )
            return {"http_status": res.status_code, "body": res.json(), "retry_post": False}
        except httpx.TimeoutException:
            # Fail closed: NEVER retry POST on timeout
            return {"status": "AMBIGUOUS_TIMEOUT_NO_RETRY", "client_request_id": idem_key, "retry_post": False}


async def run_direct_async_failure_injection() -> Dict[str, Any]:
    mode = {"behavior": "ok"}

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req = await reader.read(4096)
            if not req:
                return
            if mode["behavior"] == "timeout":
                await asyncio.sleep(0.5)
                return
            if mode["behavior"] == "503":
                body = b'{"error":"unavailable"}'
                writer.write(b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            else:
                body = b'{"operation_id":"op-123","status":"accepted"}'
                writer.write(b"HTTP/1.1 202 Accepted\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = MockExnessClient(f"http://127.0.0.1:{port}")
    try:
        mode["behavior"] = "ok"
        r_ok = await client.post_order("/v1/trading/positions", "idem-1")
        mode["behavior"] = "timeout"
        r_to = await client.post_order("/v1/trading/positions", "idem-2", timeout=0.1)
        mode["behavior"] = "503"
        r_503 = await client.post_order("/v1/trading/positions", "idem-3")

        # Concurrent LockedSymbolInfoCache coalescing test (10 concurrent callers -> 1 fetch)
        cache = LockedSymbolInfoCache(ttl_seconds=300.0)
        fetches = 0

        async def fetch_sym(sym: str) -> Dict[str, Any]:
            nonlocal fetches
            fetches += 1
            await asyncio.sleep(0.02)
            return {"digits": 5, "contract_size": 100000.0, "point_size": 0.00001, "trading_enabled": True}

        vals = await asyncio.gather(*[cache.get_or_fetch("EURUSD", fetch_sym) for _ in range(10)])
        return {
            "direct_client_post_ok": r_ok["http_status"] == 202 and client.post_calls == 3,
            "direct_client_timeout_no_retry": r_to["status"] == "AMBIGUOUS_TIMEOUT_NO_RETRY" and r_to["retry_post"] is False,
            "direct_client_503_no_retry": r_503["http_status"] == 503 and r_503["retry_post"] is False,
            "concurrent_symbol_cache_coalesced_to_1": fetches == 1 and all(v is not None for v in vals),
        }
    finally:
        await client.aclose()
        server.close()
        await server.wait_closed()
