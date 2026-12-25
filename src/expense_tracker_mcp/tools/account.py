"""Thin MCP tools for account identity and user preferences."""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..services.account import AccountInfo, AccountService, ProfileOut
from .common import ToolGuards, tool_errors


def register_account_tools(
    mcp: FastMCP,
    *,
    account_service: AccountService,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def whoami() -> AccountInfo:
        """Return the signed-in user's account details.

        Takes no arguments: the caller is identified only from the verified OAuth
        access token. Creates the user's local account row on first call.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await account_service.whoami(identity)

    @mcp.tool
    async def get_profile() -> ProfileOut:
        """Return the signed-in user's default currency and timezone.

        Use this when you need to know which currency or timezone the user prefers.
        New users start with the deployment default currency (INR) and UTC, and can
        change either with set_preferences.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await account_service.get_profile(identity)

    @mcp.tool
    async def set_preferences(
        default_currency: Annotated[
            str | None,
            Field(
                description=(
                    "Three-letter ISO 4217 currency code, e.g. INR, USD, EUR. "
                    "Omit to keep the current default."
                )
            ),
        ] = None,
        timezone: Annotated[
            str | None,
            Field(
                description=(
                    "IANA timezone name, e.g. Asia/Kolkata, Europe/London. "
                    "Used to resolve 'today' when a date is omitted. Omit to keep "
                    "the current timezone."
                )
            ),
        ] = None,
    ) -> ProfileOut:
        """Save the signed-in user's default currency and/or timezone.

        Call this when the user says they want a different currency (for example
        USD instead of the INR default) or gives their timezone. Fields left out
        are unchanged; provide at least one field. This affects only the signed-in
        user.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await account_service.set_preferences(
                identity,
                default_currency=default_currency,
                timezone=timezone,
            )
