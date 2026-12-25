from __future__ import annotations

import pytest
from fastmcp.server.auth import AccessToken

from expense_tracker_mcp.auth.identity import (
    IdentityError,
    UserIdentity,
    identity_from_token,
)


def make_token(claims: dict[str, object], subject: str | None = None) -> AccessToken:
    return AccessToken(
        token="opaque",
        client_id="client",
        scopes=[],
        subject=subject,
        claims=claims,
    )


def test_identity_comes_from_sub_and_login_claims() -> None:
    identity = identity_from_token(
        make_token({"sub": "123456", "login": "octocat"}), provider="github"
    )
    assert identity == UserIdentity(
        provider="github", subject="123456", login="octocat"
    )


def test_subject_falls_back_to_token_field_and_login_to_subject() -> None:
    identity = identity_from_token(make_token({}, subject="987654"), provider="dev")
    assert identity == UserIdentity(provider="dev", subject="987654", login="987654")


def test_numeric_subject_is_accepted_and_stringified() -> None:
    identity = identity_from_token(
        make_token({"sub": 42, "login": "numeric"}), provider="github"
    )
    assert identity.subject == "42"


def test_missing_token_is_rejected() -> None:
    with pytest.raises(IdentityError, match="No authenticated caller"):
        identity_from_token(None, provider="github")


@pytest.mark.parametrize("claims", [{}, {"sub": ""}, {"sub": "   "}])
def test_missing_subject_is_rejected(claims: dict[str, object]) -> None:
    with pytest.raises(IdentityError, match="no subject claim"):
        identity_from_token(make_token(claims), provider="github")


def test_blank_login_falls_back_to_subject() -> None:
    identity = identity_from_token(
        make_token({"sub": "123", "login": "   "}), provider="github"
    )
    assert identity.login == "123"
