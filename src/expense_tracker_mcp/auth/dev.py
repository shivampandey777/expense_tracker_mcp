"""Loopback-only OAuth provider for local development.

It implements the same OAuth 2.1 / DCR / PKCE flow as the production provider so a
local MCP client can exercise discovery, registration, authorization, tokens, and
refresh. Authorization is auto-approved and always issues tokens for one configured
dev identity. ``Settings`` refuses to enable this mode outside loopback in
non-production environments.
"""

from __future__ import annotations

import time

from fastmcp.server.auth.auth import ClientRegistrationOptions, RevocationOptions
from fastmcp.server.auth.providers.in_memory import InMemoryOAuthProvider
from mcp.server.auth.provider import AccessToken


class LocalDevOAuthProvider(InMemoryOAuthProvider):
    """In-memory OAuth authorization server bound to one local dev identity."""

    def __init__(
        self,
        *,
        base_url: str,
        user_subject: str,
        user_login: str,
    ) -> None:
        super().__init__(
            base_url=base_url,
            required_scopes=[],
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
        )
        self.user_subject = user_subject
        self.user_login = user_login

    async def load_access_token(self, token: str) -> AccessToken | None:  # type: ignore[override]
        stored = await super().load_access_token(token)
        if stored is None:
            return None
        return AccessToken(
            token=stored.token,
            client_id=stored.client_id,
            scopes=stored.scopes,
            expires_at=stored.expires_at,
            resource=stored.resource,
            subject=self.user_subject,
            claims={
                "sub": self.user_subject,
                "login": self.user_login,
                "auth_mode": "dev",
                "iat": int(time.time()),
            },
        )
