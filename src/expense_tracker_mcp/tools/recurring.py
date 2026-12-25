"""Thin MCP tools for recurring expense templates."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..services.recurring import (
    DeleteRecurringOut,
    RecurringListOut,
    RecurringOut,
    RecurringService,
    RunRecurringOut,
)
from .common import ToolGuards, tool_errors


def register_recurring_tools(
    mcp: FastMCP,
    *,
    recurring_service: RecurringService,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def add_recurring_expense(
        amount: Annotated[
            Decimal,
            Field(description="Amount in major units, e.g. 799 or 12.50."),
        ],
        category: Annotated[
            str,
            Field(
                description=(
                    "Canonical category: food, transport, bills, shopping, health, "
                    "entertainment, education, travel, subscriptions, personal, or "
                    "other. Call get_categories for subcategories."
                )
            ),
        ],
        day_of_month: Annotated[
            int,
            Field(
                ge=1,
                le=28,
                description="Day of each month to post the expense (1-28).",
            ),
        ],
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory within the category, e.g. 'rent' for "
                    "bills or 'streaming' for subscriptions."
                )
            ),
        ] = None,
        currency: Annotated[
            str | None,
            Field(description="ISO 4217 currency; omit for the user's default."),
        ] = None,
        note: Annotated[
            str | None,
            Field(description="Optional note, e.g. 'electricity bill'."),
        ] = None,
    ) -> RecurringOut:
        """Create a monthly recurring expense template for the signed-in user.

        Use for "my rent is 15000 on the 5th" or "a 799 subscription every
        12th". This stores a template only; call run_due_recurring_expenses
        to actually post the month's expenses. Day 29-31 is not supported to
        keep every month valid.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await recurring_service.add_recurring(
                identity,
                amount=amount,
                category=category,
                subcategory=subcategory,
                day_of_month=day_of_month,
                currency=currency,
                note=note,
            )

    @mcp.tool
    async def list_recurring_expenses() -> RecurringListOut:
        """List the signed-in user's recurring expense templates."""
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await recurring_service.list_recurring(identity)

    @mcp.tool
    async def delete_recurring_expense(
        recurring_id: Annotated[
            uuid.UUID,
            Field(description="Recurring template id from list_recurring_expenses."),
        ],
    ) -> DeleteRecurringOut:
        """Delete one recurring expense template owned by the signed-in user.

        Already-posted expenses are kept. Confirm with the user before deleting.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await recurring_service.delete_recurring(
                identity, recurring_id=recurring_id
            )

    @mcp.tool
    async def run_due_recurring_expenses(
        month: Annotated[
            str | None,
            Field(
                description=(
                    "Month as YYYY-MM; omit for the current month. Only current "
                    "or past months are allowed; future months are rejected."
                )
            ),
        ] = None,
    ) -> RunRecurringOut:
        """Post this month's due recurring expenses as real expenses.

        For the current month, only templates whose day_of_month has arrived are
        posted (others are reported as deferred). Templates already posted for
        the month are skipped; retries are idempotent. Use when the user asks to
        apply recurring expenses or before reviewing the month's spending.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await recurring_service.run_due_recurring(identity, month=month)
