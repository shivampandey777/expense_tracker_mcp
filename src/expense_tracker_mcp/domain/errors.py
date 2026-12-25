"""Domain errors. Tools translate these into user-facing MCP tool errors."""

from __future__ import annotations


class DomainError(ValueError):
    """Base class for expected, user-facing business rule failures."""


class ValidationError(DomainError):
    """Input violates a domain rule (amount, currency, category, date, cursor)."""


class NotFoundError(DomainError):
    """The requested resource does not exist for this user."""


class PreferenceRequiredError(DomainError):
    """The user must set a default currency before this operation."""
