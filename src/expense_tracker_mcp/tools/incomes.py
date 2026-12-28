"""Thin MCP income tools. Caller identity never comes from tool arguments."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..domain.categories import income_category_catalog
from ..services.incomes import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    DeleteIncomeOut,
    ExportIncomesOut,
    IncomeExportFormat,
    IncomeGroupBy,
    IncomeListOut,
    IncomeOut,
    IncomeService,
    IncomeSummaryOut,
)
from .categories import CategoryCatalogOut, CategoryOut
from .common import ToolGuards, tool_errors


def register_income_tools(
    mcp: FastMCP,
    *,
    income_service: IncomeService,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def get_income_categories() -> CategoryCatalogOut:
        """List the canonical income categories used for earnings tracking.

        Use before recording income when unsure which category to use, or when
        the user asks what income categories are available. Common aliases such
        as 'paycheck' or 'dividend' are mapped to canonical names automatically.
        """
        await guards.resolve_identity(provider=provider)
        with tool_errors():
            return CategoryCatalogOut(
                categories=[
                    CategoryOut(
                        category=item["category"],
                        description=item["description"],
                        subcategories=item["subcategories"],
                    )
                    for item in income_category_catalog()
                ]
            )

    @mcp.tool
    async def add_income(
        amount: Annotated[
            Decimal,
            Field(
                description=(
                    "Positive amount in major units, e.g. 50000 or 1250.50. "
                    "Precision must fit the currency (2 decimals for USD/INR, "
                    "0 for JPY, 3 for KWD). Do not pass paise/cents."
                )
            ),
        ],
        category: Annotated[
            str,
            Field(
                description=(
                    "Income category from the canonical list: salary, freelance, "
                    "business, investments, rental, gifts, refunds, or other. "
                    "Common aliases such as 'paycheck' or 'dividend' are mapped "
                    "automatically; call get_income_categories for details."
                )
            ),
        ],
        currency: Annotated[
            str | None,
            Field(
                description=(
                    "Three-letter ISO 4217 currency code, e.g. INR or USD. Omit "
                    "to use the user's default currency."
                )
            ),
        ] = None,
        occurred_on: Annotated[
            date | None,
            Field(
                description=(
                    "Date the income was received, as YYYY-MM-DD. Omit for today "
                    "in the user's timezone."
                )
            ),
        ] = None,
        note: Annotated[
            str | None,
            Field(
                description=(
                    "Optional short note, e.g. 'December salary' or 'freelance "
                    "project payment'."
                )
            ),
        ] = None,
        client_request_id: Annotated[
            uuid.UUID | None,
            Field(
                description=(
                    "Optional unique UUID for retry safety. Reusing the same value "
                    "for the same add returns the original income entry instead of "
                    "creating a duplicate."
                )
            ),
        ] = None,
    ) -> IncomeOut:
        """Record one income entry (earnings) for the signed-in user.

        Use for natural-language statements like "received 50000 salary today"
        or "got 2000 cashback yesterday". The signed-in user is taken from the
        OAuth token, never from arguments. If currency is omitted, uses the
        user's default currency (INR initially; changeable with set_preferences).
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await income_service.add_income(
                identity,
                amount=amount,
                category=category,
                currency=currency,
                occurred_on=occurred_on,
                note=note,
                client_request_id=client_request_id,
            )

    @mcp.tool
    async def list_incomes(
        from_date: Annotated[
            date | None,
            Field(description="Inclusive start date, YYYY-MM-DD."),
        ] = None,
        to_date: Annotated[
            date | None,
            Field(description="Inclusive end date, YYYY-MM-DD."),
        ] = None,
        category: Annotated[
            str | None,
            Field(description="Optional income category filter, e.g. salary."),
        ] = None,
        limit: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_PAGE_SIZE,
                description=(
                    f"Page size, 1-{MAX_PAGE_SIZE} (default {DEFAULT_PAGE_SIZE})."
                ),
            ),
        ] = DEFAULT_PAGE_SIZE,
        cursor: Annotated[
            str | None,
            Field(
                description=(
                    "next_cursor from a previous list_incomes call. Reuse the same "
                    "filters when fetching the next page."
                )
            ),
        ] = None,
    ) -> IncomeListOut:
        """List the signed-in user's income entries, newest first.

        Returns items and next_cursor; pass next_cursor back to fetch the next
        page. Dates are inclusive. Never combines users' data.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await income_service.list_incomes(
                identity,
                from_date=from_date,
                to_date=to_date,
                category=category,
                limit=limit,
                cursor=cursor,
            )

    @mcp.tool
    async def get_income_summary(
        from_date: Annotated[
            date | None,
            Field(
                description=(
                    "Inclusive start date, YYYY-MM-DD. Omit with to_date to get "
                    "the current month through today."
                )
            ),
        ] = None,
        to_date: Annotated[
            date | None,
            Field(description="Inclusive end date, YYYY-MM-DD. Omit for today."),
        ] = None,
        group_by: Annotated[
            IncomeGroupBy,
            Field(
                description=(
                    "Breakdown dimension: 'category' (default), 'day', or 'month'."
                )
            ),
        ] = "category",
    ) -> IncomeSummaryOut:
        """Summarize the signed-in user's income over a date range.

        Use for questions like "how much did I earn this month?" or "show my
        income by category". Defaults to the current month through today in the
        user's timezone. Results are grouped per currency and are never summed
        across currencies; use totals_by_currency for overall totals.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await income_service.get_income_summary(
                identity,
                from_date=from_date,
                to_date=to_date,
                group_by=group_by,
            )

    @mcp.tool
    async def delete_income(
        income_id: Annotated[
            uuid.UUID,
            Field(description="Income id returned by add_income or list_incomes."),
        ],
    ) -> DeleteIncomeOut:
        """Permanently delete one income entry owned by the signed-in user.

        Always confirm which entry the user wants deleted before calling. The
        deletion cannot be undone.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await income_service.delete_income(identity, income_id=income_id)

    @mcp.tool
    async def export_incomes(
        format: Annotated[
            IncomeExportFormat,
            Field(description="Export format: 'json' (default) or 'csv'."),
        ] = "json",
        from_date: Annotated[
            date | None,
            Field(description="Optional inclusive start date, YYYY-MM-DD."),
        ] = None,
        to_date: Annotated[
            date | None,
            Field(description="Optional inclusive end date, YYYY-MM-DD."),
        ] = None,
        category: Annotated[
            str | None,
            Field(description="Optional income category filter, e.g. salary."),
        ] = None,
    ) -> ExportIncomesOut:
        """Export the signed-in user's own income entries as JSON or CSV text.

        Use when the user asks to download or back up their income entries.
        Optionally limit by inclusive dates and/or category. CSV cells are
        sanitized against spreadsheet formula injection. Never includes other
        users' data.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await income_service.export_incomes(
                identity,
                format=format,
                from_date=from_date,
                to_date=to_date,
                category=category,
            )
