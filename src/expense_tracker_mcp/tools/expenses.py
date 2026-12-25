"""Thin MCP expense tools. Caller identity never comes from tool arguments."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from ..services.expenses import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    MAX_SEARCH_QUERY_LENGTH,
    MAX_TREND_MONTHS,
    DeleteAllOut,
    DeleteExpenseOut,
    ExpenseListOut,
    ExpenseOut,
    ExpenseService,
    ExportExpensesOut,
    ExportFormat,
    GroupBy,
    MonthlyTrendsOut,
    SpendingSummaryOut,
)
from .common import ToolGuards, tool_errors


def register_expense_tools(
    mcp: FastMCP,
    *,
    expense_service: ExpenseService,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def add_expense(
        amount: Annotated[
            Decimal,
            Field(
                description=(
                    "Positive amount in major units, e.g. 180 or 12.50. Precision "
                    "must fit the currency (2 decimals for USD/INR, 0 for JPY, "
                    "3 for KWD). Do not pass paise/cents."
                )
            ),
        ],
        category: Annotated[
            str,
            Field(
                description=(
                    "Spending category from the canonical taxonomy: food, "
                    "transport, bills, shopping, health, entertainment, education, "
                    "travel, subscriptions, personal, or other. Common aliases "
                    "such as 'Food & Dining' are mapped automatically; call "
                    "get_categories for the full list."
                )
            ),
        ],
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory within the category, e.g. 'groceries' or "
                    "'restaurants' for food, 'fuel' or 'cab' for transport. Call "
                    "get_categories for valid values."
                )
            ),
        ] = None,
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
                    "Date the expense happened, as YYYY-MM-DD. Omit for today in "
                    "the user's timezone."
                )
            ),
        ] = None,
        note: Annotated[
            str | None,
            Field(description="Optional short note, e.g. 'lunch with team'."),
        ] = None,
        client_request_id: Annotated[
            uuid.UUID | None,
            Field(
                description=(
                    "Optional unique UUID for retry safety. Reusing the same value "
                    "for the same add returns the original expense instead of "
                    "creating a duplicate."
                )
            ),
        ] = None,
    ) -> ExpenseOut:
        """Record one expense for the signed-in user.

        Use for natural-language statements like "spent 180 on coffee yesterday".
        The signed-in user is taken from the OAuth token, never from arguments.
        If currency is omitted, uses the user's default currency (INR initially;
        the user can switch it with set_preferences, e.g. to USD).
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.add_expense(
                identity,
                amount=amount,
                category=category,
                subcategory=subcategory,
                currency=currency,
                occurred_on=occurred_on,
                note=note,
                client_request_id=client_request_id,
            )

    @mcp.tool
    async def list_expenses(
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
            Field(description="Optional category filter, e.g. food."),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory filter, e.g. groceries. Requires category."
                )
            ),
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
                    "next_cursor from a previous list_expenses call. Reuse the same "
                    "filters when fetching the next page."
                )
            ),
        ] = None,
    ) -> ExpenseListOut:
        """List the signed-in user's expenses, newest first.

        Returns items and next_cursor; pass next_cursor back to fetch the next
        page. Dates are inclusive. Never combines users' data.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.list_expenses(
                identity,
                from_date=from_date,
                to_date=to_date,
                category=category,
                subcategory=subcategory,
                limit=limit,
                cursor=cursor,
            )

    @mcp.tool
    async def search_expenses(
        query: Annotated[
            str,
            Field(
                min_length=1,
                max_length=MAX_SEARCH_QUERY_LENGTH,
                description=(
                    "Text to find in notes, categories, or subcategories "
                    "(case-insensitive substring match), e.g. 'lunch' or 'cab'. "
                    "Literal % and _ characters are matched as text."
                ),
            ),
        ],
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
            Field(description="Optional category filter, e.g. food."),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory filter, e.g. restaurants. Requires category."
                )
            ),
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
                    "next_cursor from a previous search_expenses call. Reuse the "
                    "same filters and query when fetching the next page."
                )
            ),
        ] = None,
    ) -> ExpenseListOut:
        """Search the signed-in user's expenses by text, newest first.

        Use for natural-language requests like "find my coffee expenses" or
        "show expenses mentioning taxi". Matches notes, categories, and
        subcategories, and can be narrowed by dates and category/subcategory.
        Returns items and next_cursor for pagination.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.search_expenses(
                identity,
                query=query,
                from_date=from_date,
                to_date=to_date,
                category=category,
                subcategory=subcategory,
                limit=limit,
                cursor=cursor,
            )

    @mcp.tool
    async def get_spending_summary(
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
            GroupBy,
            Field(
                description=(
                    "Breakdown dimension: 'category' (default), 'subcategory', "
                    "'day', or 'month'."
                )
            ),
        ] = "category",
        category: Annotated[
            str | None,
            Field(description="Optional category filter, e.g. food."),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory filter, e.g. groceries. Requires category."
                )
            ),
        ] = None,
    ) -> SpendingSummaryOut:
        """Summarize the signed-in user's spending over a date range.

        Use for questions like "how much did I spend on food this month?".
        Defaults to the current month through today in the user's timezone; if only
        from_date is given, ends today; if only to_date is given, starts on the
        first day of that month. group_by='subcategory' returns keys like
        'food / groceries'. Optional category/subcategory filters narrow the
        summary. Results are grouped per currency and are never summed across
        currencies; use totals_by_currency for overall totals.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.get_spending_summary(
                identity,
                from_date=from_date,
                to_date=to_date,
                group_by=group_by,
                category=category,
                subcategory=subcategory,
            )

    @mcp.tool
    async def get_monthly_trends(
        months: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_TREND_MONTHS,
                description=(
                    f"Number of recent months to include, 1-{MAX_TREND_MONTHS} "
                    "(default 6). Ends with the current month in the user's "
                    "timezone."
                ),
            ),
        ] = 6,
        category: Annotated[
            str | None,
            Field(description="Optional category filter, e.g. food."),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory filter, e.g. groceries. Requires category."
                )
            ),
        ] = None,
    ) -> MonthlyTrendsOut:
        """Show month-by-month spending totals for the signed-in user.

        Use for questions like "how has my spending changed over the last 6
        months?" or "compare my food spending each month". Returns one bucket per
        month and currency for every month in the window (zero-filled when the
        user did not spend), ordered by month then currency, plus overall
        totals_by_currency. Amounts are never summed across currencies.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.get_monthly_trends(
                identity,
                months=months,
                category=category,
                subcategory=subcategory,
            )

    @mcp.tool
    async def update_expense(
        expense_id: Annotated[
            uuid.UUID,
            Field(description="Expense id returned by add_expense or list_expenses."),
        ],
        amount: Annotated[
            Decimal | None,
            Field(
                description=(
                    "New positive amount in major units. Required if you change "
                    "currency; amounts are never converted automatically."
                )
            ),
        ] = None,
        currency: Annotated[
            str | None,
            Field(
                description=(
                    "New ISO 4217 currency code. Must be accompanied by amount when "
                    "it differs from the expense's current currency."
                )
            ),
        ] = None,
        category: Annotated[
            str | None,
            Field(
                description=(
                    "New canonical category, e.g. food. Changing category clears "
                    "the old subcategory unless subcategory is also provided."
                )
            ),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "New subcategory within the expense's category, e.g. groceries. "
                    "Pass an empty string to clear it; omit the field to leave it "
                    "unchanged."
                )
            ),
        ] = None,
        occurred_on: Annotated[
            date | None,
            Field(description="New expense date, YYYY-MM-DD."),
        ] = None,
        note: Annotated[
            str | None,
            Field(
                description=(
                    "New note. Pass an empty string to clear the note; omit the "
                    "field to leave it unchanged."
                )
            ),
        ] = None,
    ) -> ExpenseOut:
        """Update one expense owned by the signed-in user.

        Only provided fields change. Confirm the correction with the user before
        calling. If the expense does not exist for this user, returns not found.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.update_expense(
                identity,
                expense_id=expense_id,
                amount=amount,
                currency=currency,
                category=category,
                subcategory=subcategory,
                occurred_on=occurred_on,
                note=note,
            )

    @mcp.tool
    async def delete_expense(
        expense_id: Annotated[
            uuid.UUID,
            Field(description="Expense id returned by add_expense or list_expenses."),
        ],
    ) -> DeleteExpenseOut:
        """Permanently delete one expense owned by the signed-in user.

        Always confirm which expense the user wants deleted before calling. The
        deletion cannot be undone.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.delete_expense(identity, expense_id=expense_id)

    @mcp.tool
    async def export_expenses(
        format: Annotated[
            ExportFormat,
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
            Field(description="Optional category filter, e.g. food."),
        ] = None,
        subcategory: Annotated[
            str | None,
            Field(
                description=(
                    "Optional subcategory filter, e.g. groceries. Requires category."
                )
            ),
        ] = None,
    ) -> ExportExpensesOut:
        """Export the signed-in user's own expenses as JSON or CSV text.

        Use when the user asks to download, back up, or export their expenses.
        Optionally limit by inclusive dates and/or category/subcategory. Each
        record includes subcategory (null/empty when unset). Returns the file
        content as text, the count, and a suggested filename. CSV cells are
        sanitized against spreadsheet formula injection. Never includes other
        users' data.
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.export_expenses(
                identity,
                format=format,
                from_date=from_date,
                to_date=to_date,
                category=category,
                subcategory=subcategory,
            )

    @mcp.tool
    async def delete_all_my_data(
        confirm: Annotated[
            Literal["DELETE ALL"],
            Field(
                description=(
                    "Must be exactly 'DELETE ALL'. Before calling, repeat what "
                    "will be deleted and get explicit confirmation from the user."
                )
            ),
        ],
    ) -> DeleteAllOut:
        """Permanently delete ALL of the signed-in user's expenses and preferences.

        This cannot be undone. Always confirm with the user first and pass
        confirm='DELETE ALL'. The account row remains so the user can start
        fresh; their default preferences reset to the deployment default (INR).
        """
        identity = await guards.resolve_identity(provider=provider)
        with tool_errors():
            return await expense_service.delete_all_my_data(identity)
