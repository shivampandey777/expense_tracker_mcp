"""Shared helpers for the thin MCP tool layer."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from fastmcp.exceptions import ToolError
from sqlalchemy.exc import SQLAlchemyError

from ..auth.identity import UserIdentity, get_current_identity
from ..domain.errors import DomainError
from ..observability.context import get_request_id
from ..observability.metrics import METRICS
from ..observability.rate_limit import FixedWindowRateLimiter

logger = logging.getLogger(__name__)


def _error_reference() -> str:
    request_id = get_request_id()
    return f" Reference: {request_id}." if request_id else ""


@contextmanager
def tool_errors() -> Iterator[None]:
    """Convert failures into safe, actionable MCP tool errors.

    Domain errors keep their specific validation message. Database/timeouts and
    unexpected failures are translated into guidance the user can act on
    (retry, reconnect the connector, share the reference ID) without leaking
    internal exception details or user data into logs.
    """
    try:
        yield
    except ToolError:
        raise
    except DomainError as exc:
        METRICS.increment_tool_error("domain")
        raise ToolError(str(exc)) from None
    except (SQLAlchemyError, TimeoutError, ConnectionError) as exc:
        METRICS.increment_tool_error("database")
        logger.error(
            "tool_database_error",
            extra={
                "event": "tool_database_error",
                "error_type": type(exc).__name__,
                "request_id": get_request_id(),
            },
        )
        raise ToolError(
            "Expense Tracker's database is temporarily unavailable. Please wait "
            "about 30 seconds and retry. If this keeps happening, reconnect the "
            "Expense Tracker connector in your app settings, then start a new chat."
            + _error_reference()
        ) from None
    except Exception as exc:
        METRICS.increment_tool_error("unexpected")
        logger.exception(
            "tool_unexpected_error",
            extra={
                "event": "tool_unexpected_error",
                "error_type": type(exc).__name__,
                "request_id": get_request_id(),
            },
        )
        raise ToolError(
            "Expense Tracker hit an unexpected error while processing this "
            "request. Please retry. If it keeps happening, reconnect the "
            "Expense Tracker connector and start a new chat."
            + _error_reference()
        ) from None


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
                METRICS.increment_tool_error("rate_limit")
                raise ToolError(
                    f"Rate limit exceeded. Try again in {decision.retry_after} "
                    "seconds. If you are not making requests yourself, reconnect "
                    "the Expense Tracker connector and retry in a new chat."
                )
        return identity
