"""Thin MCP tool layer for account tools."""

from __future__ import annotations

from fastmcp import FastMCP

from ..auth.identity import get_current_identity
from ..services.account import AccountInfo, AccountService


def register_account_tools(
    mcp: FastMCP,
    *,
    account_service: AccountService,
    provider: str,
) -> None:
    @mcp.tool
    async def whoami() -> AccountInfo:
        """Return the signed-in user's account details.

        Takes no arguments: the caller is identified only from the verified OAuth
        access token. Creates the user's local account row on first call.
        """
        identity = get_current_identity(provider=provider)
        return await account_service.whoami(identity)
