from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastmcp import Client
from fastmcp.client.client import CallToolResult

from conftest import LiveServer, OAuthTokens, perform_oauth_flow
from expense_tracker_mcp.domain.dates import (
    format_month,
    month_start,
    shift_month,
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


async def _set_prefs(
    client: Client[Any], *, currency: str = "INR", timezone: str = "Asia/Kolkata"
) -> None:
    _ok(
        await client.call_tool(
            "set_preferences",
            {"default_currency": currency, "timezone": timezone},
            raise_on_error=False,
        )
    )


async def test_get_categories_lists_canonical_taxonomy(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        catalog = _ok(
            await client.call_tool("get_categories", {}, raise_on_error=False)
        )

    categories = {entry["category"]: entry for entry in catalog["categories"]}
    assert {
        "food",
        "transport",
        "bills",
        "shopping",
        "health",
        "entertainment",
        "education",
        "travel",
        "subscriptions",
        "personal",
        "other",
    } <= set(categories)
    assert categories["food"]["description"]
    assert "groceries" in categories["food"]["subcategories"]
    assert "restaurants" in categories["food"]["subcategories"]
    assert "fuel" in categories["transport"]["subcategories"]
    assert "cab" in categories["transport"]["subcategories"]
    assert "rent" in categories["bills"]["subcategories"]
    assert "streaming" in categories["subscriptions"]["subcategories"]

    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    for tool_name in ("add_expense", "update_expense", "list_expenses"):
        props = tools[tool_name].input_schema.get("properties", {})
        assert "subcategory" in props, tool_name
    for tool_name in ("search_expenses", "get_spending_summary", "get_monthly_trends"):
        props = tools[tool_name].input_schema.get("properties", {})
        assert "category" in props, tool_name
        assert "subcategory" in props, tool_name


async def test_subcategory_aliases_validation_and_update_rules(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        first = _ok(
            await call(
                "add_expense",
                {
                    "amount": 180,
                    "category": "Food & Dining",
                    "subcategory": "Restaurant",
                    "occurred_on": "2026-12-24",
                    "note": "lunch",
                },
            )
        )
        assert first["category"] == "food"
        assert first["subcategory"] == "restaurants"

        second = _ok(
            await call(
                "add_expense",
                {
                    "amount": 50,
                    "category": "Transportation",
                    "subcategory": "Petrol",
                    "occurred_on": "2026-12-25",
                },
            )
        )
        assert second["category"] == "transport"
        assert second["subcategory"] == "fuel"

        plain = _ok(
            await call(
                "add_expense",
                {
                    "amount": 20,
                    "category": "food",
                    "occurred_on": "2026-12-25",
                },
            )
        )
        assert plain["subcategory"] is None

        _err(
            await call("add_expense", {"amount": 10, "category": "groceries"}),
            "Unknown category",
        )
        _err(
            await call(
                "add_expense",
                {"amount": 10, "category": "food", "subcategory": "fuel"},
            ),
            "Valid subcategories",
        )
        _err(
            await call(
                "add_expense",
                {"amount": 10, "category": "food", "subcategory": "unknown"},
            ),
            "Unknown subcategory",
        )
        _err(
            await call("list_expenses", {"subcategory": "restaurants"}),
            "category is required when subcategory is provided",
        )

        filtered = _ok(
            await call(
                "list_expenses",
                {"category": "food", "subcategory": "restaurants"},
            )
        )
        assert [item["id"] for item in filtered["items"]] == [first["id"]]

        by_alias = _ok(
            await call(
                "list_expenses",
                {"category": "Food & Dining", "subcategory": "Restaurant"},
            )
        )
        assert [item["id"] for item in by_alias["items"]] == [first["id"]]

        changed_sub = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "subcategory": "Groceries"},
            )
        )
        assert changed_sub["category"] == "food"
        assert changed_sub["subcategory"] == "groceries"

        cleared = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "subcategory": ""},
            )
        )
        assert cleared["subcategory"] is None

        _err(
            await call(
                "update_expense",
                {"expense_id": first["id"], "subcategory": "cab"},
            ),
            "Valid subcategories",
        )

        restored = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "subcategory": "restaurants"},
            )
        )
        assert restored["subcategory"] == "restaurants"

        moved = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "category": "Transportation"},
            )
        )
        assert moved["category"] == "transport"
        assert moved["subcategory"] is None

        moved_with_sub = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "subcategory": "Cab"},
            )
        )
        assert moved_with_sub["category"] == "transport"
        assert moved_with_sub["subcategory"] == "cab"

        combined = _ok(
            await call(
                "update_expense",
                {
                    "expense_id": first["id"],
                    "category": "food",
                    "subcategory": "delivery",
                },
            )
        )
        assert combined["category"] == "food"
        assert combined["subcategory"] == "food delivery"


async def test_search_expenses_by_note_category_subcategory_and_filters(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        lunch = _ok(
            await call(
                "add_expense",
                {
                    "amount": 250,
                    "category": "food",
                    "subcategory": "restaurants",
                    "occurred_on": "2026-12-10",
                    "note": "Team lunch 100% veg",
                },
            )
        )
        groceries = _ok(
            await call(
                "add_expense",
                {
                    "amount": 500,
                    "category": "food",
                    "subcategory": "groceries",
                    "occurred_on": "2026-12-11",
                    "note": "Weekly groceries_coop",
                },
            )
        )
        cab = _ok(
            await call(
                "add_expense",
                {
                    "amount": 400,
                    "category": "transport",
                    "subcategory": "cab",
                    "occurred_on": "2026-12-12",
                    "note": "Airport taxi ride",
                },
            )
        )
        movie = _ok(
            await call(
                "add_expense",
                {
                    "amount": 300,
                    "category": "entertainment",
                    "subcategory": "movies",
                    "occurred_on": "2026-12-13",
                    "note": "Movie night with snacks",
                },
            )
        )

        async def search_ids(**arguments: Any) -> list[str]:
            result = _ok(await call("search_expenses", arguments))
            return [item["id"] for item in result["items"]]

        assert await search_ids(query="lunch") == [lunch["id"]]
        assert await search_ids(query="LUNCH") == [lunch["id"]]
        assert await search_ids(query="grocer") == [groceries["id"]]
        assert await search_ids(query="taxi") == [cab["id"]]
        assert await search_ids(query="cab") == [cab["id"]]
        assert await search_ids(query="snacks") == [movie["id"]]
        assert await search_ids(query="100%") == [lunch["id"]]
        assert await search_ids(query="_") == [groceries["id"]]
        assert await search_ids(query="social") == []

        assert await search_ids(
            query="snacks", category="Entertainment", subcategory="Movies"
        ) == [movie["id"]]
        assert await search_ids(query="snacks", category="food") == []
        assert await search_ids(
            query="taxi", from_date="2026-12-12", to_date="2026-12-12"
        ) == [cab["id"]]
        assert await search_ids(query="taxi", to_date="2026-12-11") == []

        _err(await call("search_expenses", {"query": "   "}), "must not be empty")
        _err(
            await call("search_expenses", {"query": "x" * 101}),
            "100",
        )
        _err(
            await call("search_expenses", {"query": "lunch", "category": "nope"}),
            "Unknown category",
        )
        _err(
            await call("search_expenses", {"query": "lunch", "subcategory": "cab"}),
            "category is required",
        )
        _err(
            await call(
                "search_expenses",
                {
                    "query": "lunch",
                    "from_date": "2026-12-25",
                    "to_date": "2026-12-01",
                },
            ),
            "from_date must be on or before to_date",
        )

        for index in range(3):
            _ok(
                await call(
                    "add_expense",
                    {
                        "amount": 10 + index,
                        "category": "other",
                        "occurred_on": f"2026-12-2{index}",
                        "note": f"findme token {index}",
                    },
                )
            )
        page_one = _ok(await call("search_expenses", {"query": "findme", "limit": 2}))
        assert len(page_one["items"]) == 2
        assert page_one["next_cursor"] is not None
        page_two = _ok(
            await call(
                "search_expenses",
                {
                    "query": "findme",
                    "limit": 2,
                    "cursor": page_one["next_cursor"],
                },
            )
        )
        assert len(page_two["items"]) == 1
        assert page_two["next_cursor"] is None
        ids = {item["id"] for item in page_one["items"] + page_two["items"]}
        assert len(ids) == 3


async def test_summary_by_subcategory_and_filters(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        for amount, category, subcategory, currency, day in (
            (300, "food", "groceries", None, "2026-12-05"),
            (200, "Food & Dining", "Restaurant", None, "2026-12-06"),
            (100, "food", None, None, "2026-12-07"),
            (400, "transport", "fuel", None, "2026-12-08"),
            (10, "food", "groceries", "USD", "2026-12-09"),
        ):
            args: dict[str, Any] = {
                "amount": amount,
                "category": category,
                "occurred_on": day,
            }
            if subcategory is not None:
                args["subcategory"] = subcategory
            if currency is not None:
                args["currency"] = currency
            _ok(await call("add_expense", args))

        period = {"from_date": "2026-12-01", "to_date": "2026-12-31"}
        summary = _ok(
            await call("get_spending_summary", {**period, "group_by": "subcategory"})
        )
        assert summary["group_by"] == "subcategory"
        assert [
            (b["key"], b["currency"], b["total"], b["count"])
            for b in summary["buckets"]
        ] == [
            ("food / groceries", "INR", "300.00", 1),
            ("food / restaurants", "INR", "200.00", 1),
            ("food / unspecified", "INR", "100.00", 1),
            ("transport / fuel", "INR", "400.00", 1),
            ("food / groceries", "USD", "10.00", 1),
        ]
        assert summary["totals_by_currency"] == {"INR": "1000.00", "USD": "10.00"}

        food_only = _ok(
            await call(
                "get_spending_summary",
                {**period, "group_by": "subcategory", "category": "Food & Dining"},
            )
        )
        assert {
            (b["key"], b["currency"], b["total"], b["count"])
            for b in food_only["buckets"]
        } == {
            ("food / groceries", "INR", "300.00", 1),
            ("food / restaurants", "INR", "200.00", 1),
            ("food / unspecified", "INR", "100.00", 1),
            ("food / groceries", "USD", "10.00", 1),
        }
        assert food_only["totals_by_currency"] == {"INR": "600.00", "USD": "10.00"}

        groceries_only = _ok(
            await call(
                "get_spending_summary",
                {
                    **period,
                    "group_by": "subcategory",
                    "category": "food",
                    "subcategory": "groceries",
                },
            )
        )
        assert {
            (b["key"], b["currency"], b["total"]) for b in groceries_only["buckets"]
        } == {
            ("food / groceries", "INR", "300.00"),
            ("food / groceries", "USD", "10.00"),
        }
        assert groceries_only["totals_by_currency"] == {
            "INR": "300.00",
            "USD": "10.00",
        }

        transport_only = _ok(
            await call(
                "get_spending_summary",
                {**period, "category": "transport"},
            )
        )
        assert [
            (b["key"], b["currency"], b["total"]) for b in transport_only["buckets"]
        ] == [("transport", "INR", "400.00")]

        _err(
            await call(
                "get_spending_summary",
                {**period, "subcategory": "groceries"},
            ),
            "category is required",
        )
        _err(
            await call("get_spending_summary", {"group_by": "week"}),
            "subcategory",
        )


async def test_monthly_trends_zero_fill_currencies_and_filters(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        current = month_start(today_in_timezone("Asia/Kolkata"))
        two_ago = shift_month(current, -2)
        one_ago = shift_month(current, -1)

        async def add(
            amount: int | float,
            category: str,
            subcategory: str | None,
            month: Any,
            currency: str | None = None,
        ) -> None:
            args: dict[str, Any] = {
                "amount": amount,
                "category": category,
                "occurred_on": month.replace(day=5).isoformat(),
            }
            if subcategory is not None:
                args["subcategory"] = subcategory
            if currency is not None:
                args["currency"] = currency
            _ok(await call("add_expense", args))

        await add(100, "food", "groceries", two_ago)
        await add(50, "transport", "fuel", two_ago)
        await add(200, "food", "restaurants", one_ago)
        await add(20, "food", "groceries", one_ago, "USD")
        await add(300, "food", "groceries", current)

        trends = _ok(await call("get_monthly_trends", {"months": 4}))
        assert trends["months"] == 4
        assert trends["from_month"] == format_month(shift_month(current, -3))
        assert trends["to_month"] == format_month(current)
        assert [
            (b["month"], b["currency"], b["total"], b["count"])
            for b in trends["buckets"]
        ] == [
            (format_month(shift_month(current, -3)), "INR", "0.00", 0),
            (format_month(shift_month(current, -3)), "USD", "0.00", 0),
            (format_month(two_ago), "INR", "150.00", 2),
            (format_month(two_ago), "USD", "0.00", 0),
            (format_month(one_ago), "INR", "200.00", 1),
            (format_month(one_ago), "USD", "20.00", 1),
            (format_month(current), "INR", "300.00", 1),
            (format_month(current), "USD", "0.00", 0),
        ]
        assert trends["totals_by_currency"] == {"INR": "650.00", "USD": "20.00"}

        food_trends = _ok(
            await call(
                "get_monthly_trends",
                {"months": 3, "category": "Food & Dining"},
            )
        )
        assert food_trends["months"] == 3
        assert food_trends["from_month"] == format_month(two_ago)
        assert [
            (b["month"], b["currency"], b["total"], b["count"])
            for b in food_trends["buckets"]
        ] == [
            (format_month(two_ago), "INR", "100.00", 1),
            (format_month(two_ago), "USD", "0.00", 0),
            (format_month(one_ago), "INR", "200.00", 1),
            (format_month(one_ago), "USD", "20.00", 1),
            (format_month(current), "INR", "300.00", 1),
            (format_month(current), "USD", "0.00", 0),
        ]
        assert food_trends["totals_by_currency"] == {"INR": "600.00", "USD": "20.00"}

        groceries_trends = _ok(
            await call(
                "get_monthly_trends",
                {
                    "months": 2,
                    "category": "food",
                    "subcategory": "groceries",
                },
            )
        )
        assert groceries_trends["from_month"] == format_month(one_ago)
        assert [
            (b["month"], b["currency"], b["total"], b["count"])
            for b in groceries_trends["buckets"]
        ] == [
            (format_month(one_ago), "INR", "0.00", 0),
            (format_month(one_ago), "USD", "20.00", 1),
            (format_month(current), "INR", "300.00", 1),
            (format_month(current), "USD", "0.00", 0),
        ]

        one_month = _ok(await call("get_monthly_trends", {"months": 1}))
        assert one_month["from_month"] == format_month(current)
        assert one_month["to_month"] == format_month(current)
        assert one_month["buckets"] == [
            {
                "month": format_month(current),
                "currency": "INR",
                "total": "300.00",
                "count": 1,
            }
        ]
        assert one_month["totals_by_currency"] == {"INR": "300.00"}

        _err(
            await call("get_monthly_trends", {"subcategory": "groceries"}),
            "category is required",
        )
        _err(
            await call("get_monthly_trends", {"months": 0}),
            "greater than or equal to 1",
        )
        _err(
            await call("get_monthly_trends", {"months": 25}),
            "less than or equal to 24",
        )
        _err(
            await call(
                "get_monthly_trends",
                {"category": "food", "subcategory": "cab"},
            ),
            "Valid subcategories",
        )


async def test_export_and_recurring_include_subcategory(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        _ok(
            await call(
                "add_expense",
                {
                    "amount": 100,
                    "category": "food",
                    "subcategory": "groceries",
                    "occurred_on": "2026-12-05",
                    "note": "weekly",
                },
            )
        )
        _ok(
            await call(
                "add_expense",
                {
                    "amount": 50,
                    "category": "transport",
                    "subcategory": "fuel",
                    "occurred_on": "2026-12-06",
                },
            )
        )

        as_json = _ok(await call("export_expenses", {"format": "json"}))
        records = json.loads(as_json["content"])
        assert {(r["category"], r["subcategory"]) for r in records} == {
            ("food", "groceries"),
            ("transport", "fuel"),
        }
        assert all("subcategory" in r for r in records)

        as_csv = _ok(
            await call(
                "export_expenses",
                {
                    "format": "csv",
                    "category": "food",
                    "subcategory": "groceries",
                },
            )
        )
        assert as_csv["count"] == 1
        rows = list(csv.DictReader(io.StringIO(as_csv["content"])))
        assert rows[0]["category"] == "food"
        assert rows[0]["subcategory"] == "groceries"
        _err(
            await call("export_expenses", {"subcategory": "groceries"}),
            "category is required",
        )

        template = _ok(
            await call(
                "add_recurring_expense",
                {
                    "amount": 799,
                    "category": "Bills",
                    "subcategory": "Wifi",
                    "day_of_month": 1,
                    "note": "internet bill",
                },
            )
        )
        assert template["category"] == "bills"
        assert template["subcategory"] == "internet"

        templates = _ok(await call("list_recurring_expenses"))
        assert [(t["category"], t["subcategory"]) for t in templates["items"]] == [
            ("bills", "internet")
        ]

        _err(
            await call(
                "add_recurring_expense",
                {
                    "amount": 10,
                    "category": "food",
                    "subcategory": "fuel",
                    "day_of_month": 1,
                },
            ),
            "Valid subcategories",
        )
        _err(
            await call(
                "add_recurring_expense",
                {
                    "amount": 10,
                    "category": "rent",
                    "day_of_month": 1,
                },
            ),
            "Unknown category",
        )

        current = month_start(today_in_timezone("Asia/Kolkata"))
        previous = shift_month(current, -1)
        run = _ok(
            await call(
                "run_due_recurring_expenses",
                {"month": format_month(previous)},
            )
        )
        assert run["created"] == 1
        posted = _ok(
            await call(
                "list_expenses",
                {"category": "bills", "subcategory": "internet"},
            )
        )
        assert len(posted["items"]) == 1
        item = posted["items"][0]
        assert item["subcategory"] == "internet"
        assert item["note"] == "internet bill"
        assert item["occurred_on"] == previous.replace(day=1).isoformat()


async def test_phase5_tools_are_isolated_between_users(
    dev_server: LiveServer,
    server_factory: Any,
    dev_settings_factory: Any,
    oauth_tokens: OAuthTokens,
) -> None:
    other_server = server_factory(
        dev_settings_factory(dev_user_subject="dev-user-5", dev_user_login="other5")
    )
    other_tokens = perform_oauth_flow(other_server.base_url)

    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as owner:
        await _set_prefs(owner)
        _ok(
            await owner.call_tool(
                "add_expense",
                {
                    "amount": 999,
                    "category": "food",
                    "subcategory": "groceries",
                    "occurred_on": today_in_timezone("Asia/Kolkata").isoformat(),
                    "note": "private search token",
                },
                raise_on_error=False,
            )
        )

        async with Client(
            other_server.mcp_url, auth=other_tokens.access_token
        ) as other:
            await _set_prefs(other, currency="USD")
            found = _ok(
                await other.call_tool(
                    "search_expenses",
                    {"query": "private"},
                    raise_on_error=False,
                )
            )
            assert found["items"] == []
            trends = _ok(
                await other.call_tool("get_monthly_trends", {}, raise_on_error=False)
            )
            assert trends["buckets"] == []
            assert trends["totals_by_currency"] == {}
            summary = _ok(
                await other.call_tool(
                    "get_spending_summary",
                    {
                        "from_date": "2026-12-01",
                        "to_date": "2026-12-31",
                        "group_by": "subcategory",
                    },
                    raise_on_error=False,
                )
            )
            assert summary["buckets"] == []
            assert summary["totals_by_currency"] == {}
            exported = _ok(
                await other.call_tool(
                    "export_expenses",
                    {"format": "json", "category": "food", "subcategory": "groceries"},
                    raise_on_error=False,
                )
            )
            assert exported["count"] == 0
            catalog = _ok(
                await other.call_tool("get_categories", {}, raise_on_error=False)
            )
            assert catalog["categories"]

        own_trends = _ok(
            await owner.call_tool("get_monthly_trends", {}, raise_on_error=False)
        )
        assert own_trends["totals_by_currency"] == {"INR": "999.00"}
