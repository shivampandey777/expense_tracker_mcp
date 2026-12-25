"""Thin MCP tools for monthly category budgets."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..services.budgets import BudgetOut, BudgetService, BudgetStatusOut
from .common import ToolGuards, tool_errors


def register_budget_tools(
    mcp: FastMCP,
    *,
    budget_service: BudgetService,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def set_budget(
        category: Annotated[
            str,
            Field(description="Budget category, e.g. food, transport, shopping."),
        ],
        amount: Annotated[
            Decimal,
            Field(
                description=(
                    "Monthly limit in major units, e.g. 5000 or 250.50. "
                    "Precision must fit the currency."
                )
            ),
        ],
        month: Annotated[
            str | None,
            Field(
                description=(
                    "Month as YYYY-MM. Omit for the current month in the "
                    "user's timezone."
                )
            ),
        ] = None,
        currency: Annotated[
            str | None,
            Field(
                description=(
                    "ISO 4217 currency code; omit for the user's default currency."
                )
            ),
        ] = None,
    ) -> BudgetOut:
        """Create or replace a monthly spending limit for one category.

        Use for requests like "set a 5000 rupee food budget for this month".
        Re-running updates the existing limit for that category and month. The
        limit only compares spending in the same currency.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await budget_service.set_budget(
                identity,
                category=category,
                amount=amount,
                month=month,
                currency=currency,
            )

    @mcp.tool
    async def get_budget_status(
        month: Annotated[
            str | None,
            Field(
                description=(
                    "Month as YYYY-MM. Omit for the current month in the "
                    "user's timezone."
                )
            ),
        ] = None,
        category: Annotated[
            str | None,
            Field(description="Optional category filter; omit for all budgets."),
        ] = None,
    ) -> BudgetStatusOut:
        """Show budget limits versus actual spending for a month.

        Use for questions like "am I over budget on food?" or "how much of my
        budget is left this month?". Each item reports limit, spent, remaining,
        and over_budget for the budget's currency.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await budget_service.get_budget_status(
                identity, month=month, category=category
            )
