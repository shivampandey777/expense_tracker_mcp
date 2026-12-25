from __future__ import annotations

from expense_tracker_mcp.observability.rate_limit import (
    FixedWindowRateLimiter,
    client_ip_from_scope,
)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def test_limiter_allows_up_to_limit_then_blocks_until_window_resets() -> None:
    clock = FakeClock()
    limiter = FixedWindowRateLimiter(2, 60.0, clock=clock)

    assert (await limiter.check("ip:1.2.3.4")).allowed is True
    clock.advance(1)
    assert (await limiter.check("ip:1.2.3.4")).allowed is True

    blocked = await limiter.check("ip:1.2.3.4")
    assert blocked.allowed is False
    assert blocked.retry_after == 59

    clock.advance(59)
    assert (await limiter.check("ip:1.2.3.4")).allowed is True


async def test_limiter_keys_are_independent() -> None:
    clock = FakeClock()
    limiter = FixedWindowRateLimiter(1, 60.0, clock=clock)
    assert (await limiter.check("ip:a")).allowed is True
    assert (await limiter.check("ip:a")).allowed is False
    assert (await limiter.check("ip:b")).allowed is True
    assert (await limiter.check("user:1")).allowed is True


def test_client_ip_uses_peer_address_unless_proxy_headers_are_trusted() -> None:
    scope = {
        "type": "http",
        "client": ("127.0.0.1", 1234),
        "headers": [(b"x-forwarded-for", b"203.0.113.9, 10.0.0.1")],
    }
    assert client_ip_from_scope(scope, trust_proxy_headers=False) == "127.0.0.1"
    assert client_ip_from_scope(scope, trust_proxy_headers=True) == "203.0.113.9"


def test_client_ip_without_client_or_forwarded_header() -> None:
    scope = {"type": "http", "headers": []}
    assert client_ip_from_scope(scope, trust_proxy_headers=True) == "unknown"
