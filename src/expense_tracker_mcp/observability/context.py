"""Request-scoped context shared by middleware, logging, and tools."""

from __future__ import annotations

from contextvars import ContextVar, Token

_current_request_id: ContextVar[str | None] = ContextVar(
    "expense_tracker_request_id", default=None
)


def set_request_id(request_id: str) -> Token[str | None]:
    """Bind a request ID to the current async context."""
    return _current_request_id.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request ID binding."""
    _current_request_id.reset(token)


def get_request_id() -> str | None:
    """Return the active request ID, if the code is running inside a request."""
    return _current_request_id.get()
