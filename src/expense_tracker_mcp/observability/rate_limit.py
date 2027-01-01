"""In-memory fixed-window rate limiting for a single process (Render Free).

Limits reset on restart and are per instance, which is appropriate for the
single-instance free deployment. Keys are hashed/opaque identifiers, never
tokens or message content.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections.abc import Callable
from dataclasses import dataclass

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after: int = 0


class FixedWindowRateLimiter:
    def __init__(
        self,
        max_requests: int,
        window_seconds: float = 60.0,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests < 1 or window_seconds <= 0:
            raise ValueError("max_requests and window_seconds must be positive")
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._clock = clock
        self._buckets: dict[str, tuple[float, int]] = {}
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> RateLimitDecision:
        async with self._lock:
            now = self._clock()
            if len(self._buckets) > 4096:
                self._buckets = {
                    bucket_key: bucket
                    for bucket_key, bucket in self._buckets.items()
                    if bucket[0] + self._window_seconds > now
                }
            window_start, count = self._buckets.get(key, (now, 0))
            if now - window_start >= self._window_seconds:
                window_start, count = now, 0
            if count >= self._max_requests:
                remaining = window_start + self._window_seconds - now
                return RateLimitDecision(
                    allowed=False,
                    retry_after=max(1, math.ceil(remaining)),
                )
            self._buckets[key] = (window_start, count + 1)
            return RateLimitDecision(allowed=True)


def client_ip_from_scope(scope: Scope, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        forwarded = Headers(scope=scope).get("x-forwarded-for")
        if forwarded:
            first = forwarded.split(",", 1)[0].strip()
            if first:
                return first
    client = scope.get("client")
    if client:
        return str(client[0])
    return "unknown"


class IpRateLimitMiddleware:
    """ASGI middleware that applies a per-IP limit.

    Health, liveness, and the static keep-alive logo are exempt so monitoring
    probes never consume a user's request budget or trigger false 429s.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        limiter: FixedWindowRateLimiter,
        trust_proxy_headers: bool = False,
        exempt_paths: tuple[str, ...] = ("/healthz", "/livez", "/logo.svg"),
    ) -> None:
        self.app = app
        self.limiter = limiter
        self.trust_proxy_headers = trust_proxy_headers
        self.exempt_paths = set(exempt_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") in self.exempt_paths:
            await self.app(scope, receive, send)
            return
        ip = client_ip_from_scope(scope, trust_proxy_headers=self.trust_proxy_headers)
        decision = await self.limiter.check(f"ip:{ip}")
        if not decision.allowed:
            state = scope.get("state")
            request_id = state.get("request_id") if isinstance(state, dict) else None
            payload: dict[str, object] = {
                "detail": "Too many requests",
                "error": "rate_limited",
                "hint": (
                    f"Wait {decision.retry_after} seconds before retrying. If your "
                    "client is retrying automatically, pause requests and try again "
                    "after the wait."
                ),
            }
            if isinstance(request_id, str) and request_id:
                payload["request_id"] = request_id
            response = JSONResponse(
                payload,
                status_code=429,
                headers={"Retry-After": str(decision.retry_after)},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)
