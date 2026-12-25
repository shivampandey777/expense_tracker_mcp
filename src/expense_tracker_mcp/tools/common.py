"""Shared helpers for the thin MCP tool layer."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastmcp.exceptions import ToolError

from ..auth.identity import UserIdentity, get_current_identity
from ..domain.errors import DomainError
from ..observability.rate_limit import FixedWindowRateLimiter


@contextmanager
def tool_errors() -> Iterator[None]:
    """Convert expected domain failures into safe, user-facing tool errors."""
    try:
        yield
    except DomainError as exc:
        raise ToolError(str(exc)) from None


class ToolGuards:
    """Per-user protections shared by all tools in one application instance."""

    def __init__(self, limiter: FixedWindowRateLimiter | None = None) -> None:
        self._limiter = limiter

    async def resolve_identity(self, *, provider: str) -> UserIdentity:
        identity = get_current_identity(provider=provider)
        if self._limiter is not None:
            decision = await self._limiter.check(
                f"user:{identity.provider}:{identity.subject}"
            )
            if not decision.allowed:
                raise ToolError(
                    f"Rate limit exceeded. Try again in {decision.retry_after} seconds."
                )
        return identity
