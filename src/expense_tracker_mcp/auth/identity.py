"""Resolve the calling user from the verified access token, never tool arguments."""

from __future__ import annotations

from dataclasses import dataclass

from fastmcp.server.auth import AccessToken
from fastmcp.server.dependencies import get_access_token


class IdentityError(RuntimeError):
    """Raised when an authenticated request carries no usable identity claims."""


@dataclass(frozen=True, slots=True)
class UserIdentity:
    provider: str
    subject: str
    login: str


def identity_from_token(token: AccessToken | None, *, provider: str) -> UserIdentity:
    if token is None:
        raise IdentityError("No authenticated caller")
    claims = token.claims or {}
    raw_subject = claims.get("sub") or token.subject
    if not isinstance(raw_subject, (str, int)) or not str(raw_subject).strip():
        raise IdentityError("Access token has no subject claim")
    subject = str(raw_subject).strip()[:255]
    raw_login = claims.get("login")
    login = (
        str(raw_login).strip()[:255]
        if isinstance(raw_login, str) and raw_login.strip()
        else subject
    )
    return UserIdentity(provider=provider, subject=subject, login=login)


def get_current_identity(*, provider: str) -> UserIdentity:
    """Return the caller identity for the current MCP request."""
    return identity_from_token(get_access_token(), provider=provider)
