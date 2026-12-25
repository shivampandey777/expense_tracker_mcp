from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastmcp import Client
from fastmcp.client.client import CallToolResult

from conftest import LiveServer, OAuthTokens
from expense_tracker_mcp.domain.dates import (
    format_month,
    month_start,
    next_month_start,
    today_in_timezone,
)


def _text(result: CallToolResult) -> str:
    return "\n".join(str(getattr(item, "text", "")) for item in result.content)


def _ok(result: CallToolResult) -> dict[str, Any]:
    if result.is_error:
        raise AssertionError(f"Expected success, got error: {_text(result)}")
    assert result.structured_content is not None
    return dict(result.structured_content)


def _err(result: CallToolResult, contains: str) -> None:
    text = _text(result)
    assert result.is_error, f"Expected error containing {contains!r}, got {text}"
    assert contains.lower() in text.lower(), text


async def test_budget_set_update_and_status_with_mixed_currencies(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        _ok(
            await call(
                "set_preferences",
                {"default_currency": "INR", "timezone": "Asia/Kolkata"},
            )
        )
        for amount, category, currency, day in (
            (600, "Food", None, "2026-12-05"),
            (300, "food", "USD", "2026-12-06"),
            (200, "transport", None, "2026-12-07"),
        ):
            args: dict[str, Any] = {
                "amount": amount,
                "category": category,
                "occurred_on": day,
            }
            if currency:
                args["currency"] = currency
            _ok(await call("add_expense", args))

        food_budget = _ok(
            await call(
                "set_budget",
                {"category": "Food", "amount": 1000, "month": "2026-12"},
            )
        )
        assert food_budget == {
            "category": "food",
            "month": "2026-12",
            "currency": "INR",
            "limit": "1000.00",
        }

        transport_budget = _ok(
            await call(
                "set_budget",
                {
                    "category": "transport",
                    "amount": 100,
                    "month": "2026-12",
                    "currency": "INR",
                },
            )
        )
        assert transport_budget["limit"] == "100.00"

        updated_food = _ok(
            await call(
                "set_budget",
                {"category": "food", "amount": 1200, "month": "2026-12"},
            )
        )
        assert updated_food["limit"] == "1200.00"

        status = _ok(await call("get_budget_status", {"month": "2026-12"}))
        assert status == {
            "month": "2026-12",
            "items": [
                {
                    "category": "food",
                    "month": "2026-12",
                    "currency": "INR",
                    "limit": "1200.00",
                    "spent": "600.00",
                    "remaining": "600.00",
                    "over_budget": False,
                },
                {
                    "category": "transport",
                    "month": "2026-12",
                    "currency": "INR",
                    "limit": "100.00",
                    "spent": "200.00",
                    "remaining": "-100.00",
                    "over_budget": True,
                },
            ],
        }

        only_food = _ok(
            await call(
                "get_budget_status",
                {"month": "2026-12", "category": "food"},
            )
        )
        assert [item["category"] for item in only_food["items"]] == ["food"]

        _err(
            await call(
                "set_budget", {"category": "food", "amount": 10, "month": "2026-13"}
            ),
            "YYYY-MM",
        )
        _err(
            await call(
                "set_budget",
                {"category": "food", "amount": 10, "currency": "ZZZ"},
            ),
            "Unknown ISO 4217 currency code",
        )
        _err(
            await call("get_budget_status", {"month": "bad"}),
            "YYYY-MM",
        )


async def test_recurring_lifecycle_and_idempotent_posting(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        _ok(
            await call(
                "set_preferences",
                {"default_currency": "INR", "timezone": "Asia/Kolkata"},
            )
        )
        today = today_in_timezone("Asia/Kolkata")
        current_month = month_start(today)
        current_month_str = format_month(current_month)
        future_month_str = format_month(next_month_start(current_month))

        bills = _ok(
            await call(
                "add_recurring_expense",
                {
                    "amount": 50,
                    "category": "Bills",
                    "day_of_month": 1,
                    "note": "internet",
                },
            )
        )
        assert bills["amount"] == "50.00"
        assert bills["currency"] == "INR"
        assert bills["active"] is True
        assert bills["last_run_month"] is None

        first_run = _ok(
            await call("run_due_recurring_expenses", {"month": current_month_str})
        )
        assert first_run["month"] == current_month_str
        assert first_run["processed"] == 1
        assert first_run["created"] == 1
        assert first_run["deferred"] == 0
        assert first_run["items"][0]["recurring_id"] == bills["id"]
        assert first_run["items"][0]["occurred_on"] == (
            current_month.replace(day=1).isoformat()
        )

        rerun = _ok(
            await call("run_due_recurring_expenses", {"month": current_month_str})
        )
        assert rerun["processed"] == 0
        assert rerun["items"] == []

        subscription = _ok(
            await call(
                "add_recurring_expense",
                {
                    "amount": 799,
                    "category": "subscriptions",
                    "day_of_month": 5,
                    "note": "monthly sub",
                },
            )
        )
        past_run = _ok(await call("run_due_recurring_expenses", {"month": "2026-11"}))
        assert past_run["processed"] == 1
        assert past_run["created"] == 1
        assert past_run["items"][0]["recurring_id"] == subscription["id"]
        assert past_run["items"][0]["occurred_on"] == "2026-11-05"
        assert past_run["items"][0]["created"] is True

        past_rerun = _ok(await call("run_due_recurring_expenses", {"month": "2026-11"}))
        assert past_rerun["processed"] == 0

        _err(
            await call("run_due_recurring_expenses", {"month": future_month_str}),
            "future month",
        )
        _err(
            await call(
                "add_recurring_expense",
                {"amount": 10, "category": "bills", "day_of_month": 29},
            ),
            "day_of_month",
        )
        _err(
            await call(
                "add_recurring_expense",
                {"amount": 10, "category": "bills", "day_of_month": 0},
            ),
            "day_of_month",
        )

        templates = _ok(await call("list_recurring_expenses"))
        assert {t["id"] for t in templates["items"]} == {
            bills["id"],
            subscription["id"],
        }
        sub_after = next(t for t in templates["items"] if t["id"] == subscription["id"])
        assert sub_after["last_run_month"] == "2026-11"

        deleted = _ok(
            await call("delete_recurring_expense", {"recurring_id": bills["id"]})
        )
        assert deleted == {"deleted": True, "recurring_id": bills["id"]}
        _err(
            await call("delete_recurring_expense", {"recurring_id": bills["id"]}),
            "Recurring expense not found",
        )

        subs_expenses = _ok(await call("list_expenses", {"category": "subscriptions"}))
        assert len(subs_expenses["items"]) == 1
        assert subs_expenses["items"][0]["amount"] == "799.00"
        assert subs_expenses["items"][0]["occurred_on"] == "2026-11-05"

        bill_expenses = _ok(await call("list_expenses", {"category": "bills"}))
        assert len(bill_expenses["items"]) == 1
        assert bill_expenses["items"][0]["amount"] == "50.00"


async def test_export_category_filter_and_csv_formula_sanitization(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        _ok(await call("set_preferences", {"default_currency": "INR"}))
        _ok(
            await call(
                "add_expense",
                {
                    "amount": 10,
                    "category": "food",
                    "occurred_on": "2026-12-20",
                    "note": "=SUM(A1:A2)",
                },
            )
        )
        _ok(
            await call(
                "add_expense",
                {
                    "amount": 20,
                    "category": "travel",
                    "occurred_on": "2026-12-21",
                    "note": "plain",
                },
            )
        )

        csv_export = _ok(
            await call("export_expenses", {"format": "csv", "category": "food"})
        )
        assert csv_export["count"] == 1
        rows = list(csv.DictReader(io.StringIO(csv_export["content"])))
        assert rows[0]["category"] == "food"
        assert rows[0]["note"] == "'=SUM(A1:A2)"
        assert ",=SUM" not in csv_export["content"]

        json_export = _ok(
            await call("export_expenses", {"format": "json", "category": "travel"})
        )
        assert json_export["count"] == 1
        records = json.loads(json_export["content"])
        assert records[0]["category"] == "travel"
        assert records[0]["note"] == "plain"

        _err(
            await call("export_expenses", {"category": "   "}),
            "Category must not be empty",
        )
