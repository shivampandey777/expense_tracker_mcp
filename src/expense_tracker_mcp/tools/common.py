"""Shared helpers for the thin MCP tool layer."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from fastmcp.exceptions import ToolError

from ..domain.errors import DomainError


@contextmanager
def tool_errors() -> Iterator[None]:
    """Convert expected domain failures into safe, user-facing tool errors."""
    try:
        yield
    except DomainError as exc:
        raise ToolError(str(exc)) from None
