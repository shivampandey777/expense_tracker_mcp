from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastmcp import Client
from fastmcp.client.client import CallToolResult

from conftest import LiveServer, OAuthTokens, perform_oauth_flow

EXPECTED_TOOLS = {
    "whoami",
    "get_profile",
    "set_preferences",
    "get_categories",
    "get_income_categories",
    "add_expense",
    "list_expenses",
    "search_expenses",
    "get_spending_summary",
    "get_monthly_trends",
    "update_expense",
    "delete_expense",
    "export_expenses",
    "add_income",
    "list_incomes",
    "get_income_summary",
    "delete_income",
    "export_incomes",
    "delete_all_my_data",
    "set_budget",
    "get_budget_status",
    "add_recurring_expense",
    "list_recurring_expenses",
    "delete_recurring_expense",
    "run_due_recurring_expenses",
}


def _text(result: CallToolResult) -> str:
    return "\n".join(str(getattr(item, "text", "")) for item in result.content)


def _ok(result: CallToolResult) -> dict[str, Any]:
    if result.is_error:
        raise AssertionError(f"Expected success, got error: {_text(result)}")
    assert result.structured_content is not None
    return dict(result.structured_content)


def _err(result: CallToolResult, contains: str) -> str:
    text = _text(result)
    assert result.is_error, f"Expected error containing {contains!r}, got {text}"
    assert contains.lower() in text.lower(), text
    return text


async def test_tools_schema_lists_expected_tools_and_no_user_id(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        tools = await client.list_tools()

    assert {tool.name for tool in tools} == EXPECTED_TOOLS
    for tool in tools:
        schema = tool.input_schema
        properties = schema.get("properties", {})
        assert "user_id" not in properties, tool.name
        assert tool.description, tool.name

    add_schema = next(t for t in tools if t.name == "add_expense").input_schema
    assert "amount" in add_schema["required"]
    assert "category" in add_schema["required"]


async def test_expense_lifecycle_through_mcp(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        profile = _ok(await call("get_profile"))
        assert profile == {"default_currency": "INR", "timezone": "UTC"}

        profile = _ok(
            await call(
                "set_preferences",
                {"default_currency": "inr", "timezone": "Asia/Kolkata"},
            )
        )
        assert profile == {"default_currency": "INR", "timezone": "Asia/Kolkata"}

        first = _ok(
            await call(
                "add_expense",
                {
                    "amount": 180,
                    "category": "Food",
                    "occurred_on": "2026-12-24",
                    "note": "  lunch with team  ",
                },
            )
        )
        assert first["amount"] == "180.00"
        assert first["currency"] == "INR"
        assert first["category"] == "food"
        assert first["note"] == "lunch with team"
        assert first["occurred_on"] == "2026-12-24"

        request_id = str(uuid.uuid4())
        second_args = {
            "amount": 50.5,
            "category": "Transport",
            "occurred_on": "2026-12-25",
            "client_request_id": request_id,
        }
        second = _ok(await call("add_expense", second_args))
        replay = _ok(await call("add_expense", second_args))
        assert second["amount"] == "50.50"
        assert replay["id"] == second["id"]

        third = _ok(
            await call(
                "add_expense",
                {
                    "amount": 10,
                    "currency": "usd",
                    "category": "food",
                    "occurred_on": "2026-12-25",
                },
            )
        )
        assert third["currency"] == "USD"
        assert third["amount"] == "10.00"

        listing = _ok(await call("list_expenses", {"limit": 10}))
        assert len(listing["items"]) == 3
        assert listing["next_cursor"] is None
        ids = {item["id"] for item in listing["items"]}
        assert ids == {first["id"], second["id"], third["id"]}
        dates = [item["occurred_on"] for item in listing["items"]]
        assert dates == sorted(dates, reverse=True)

        food_only = _ok(
            await call("list_expenses", {"category": " FOOD ", "limit": 10})
        )
        assert {item["id"] for item in food_only["items"]} == {
            first["id"],
            third["id"],
        }

        day_only = _ok(
            await call(
                "list_expenses",
                {"from_date": "2026-12-24", "to_date": "2026-12-24"},
            )
        )
        assert [item["id"] for item in day_only["items"]] == [first["id"]]

        summary = _ok(
            await call(
                "get_spending_summary",
                {"from_date": "2026-12-01", "to_date": "2026-12-31"},
            )
        )
        assert summary["group_by"] == "category"
        assert summary["totals_by_currency"] == {"INR": "230.50", "USD": "10.00"}
        assert {
            (b["key"], b["currency"], b["total"], b["count"])
            for b in summary["buckets"]
        } == {
            ("food", "INR", "180.00", 1),
            ("transport", "INR", "50.50", 1),
            ("food", "USD", "10.00", 1),
        }

        by_day = _ok(
            await call(
                "get_spending_summary",
                {
                    "from_date": "2026-12-01",
                    "to_date": "2026-12-31",
                    "group_by": "day",
                },
            )
        )
        assert {
            (b["key"], b["currency"], b["total"], b["count"]) for b in by_day["buckets"]
        } == {
            ("2026-12-24", "INR", "180.00", 1),
            ("2026-12-25", "INR", "50.50", 1),
            ("2026-12-25", "USD", "10.00", 1),
        }
        assert by_day["totals_by_currency"] == {
            "INR": "230.50",
            "USD": "10.00",
        }

        by_month = _ok(
            await call(
                "get_spending_summary",
                {
                    "from_date": "2026-12-01",
                    "to_date": "2026-12-31",
                    "group_by": "month",
                },
            )
        )
        assert {(b["key"], b["currency"], b["total"]) for b in by_month["buckets"]} == {
            ("2026-12", "INR", "230.50"),
            ("2026-12", "USD", "10.00"),
        }

        updated = _ok(
            await call(
                "update_expense",
                {
                    "expense_id": first["id"],
                    "amount": 200.5,
                    "category": "Food",
                    "note": "",
                },
            )
        )
        assert updated["amount"] == "200.50"
        assert updated["category"] == "food"
        assert updated["note"] is None

        _err(
            await call(
                "update_expense",
                {"expense_id": first["id"], "currency": "USD"},
            ),
            "Changing currency requires amount",
        )

        converted = _ok(
            await call(
                "update_expense",
                {"expense_id": first["id"], "currency": "USD", "amount": 12.5},
            )
        )
        assert converted["currency"] == "USD"
        assert converted["amount"] == "12.50"

        totals = _ok(
            await call(
                "get_spending_summary",
                {"from_date": "2026-12-01", "to_date": "2026-12-31"},
            )
        )["totals_by_currency"]
        assert totals == {"INR": "50.50", "USD": "22.50"}

        deleted = _ok(await call("delete_expense", {"expense_id": second["id"]}))
        assert deleted == {"deleted": True, "expense_id": second["id"]}
        _err(
            await call("delete_expense", {"expense_id": second["id"]}),
            "Expense not found",
        )
        _err(
            await call("delete_expense", {"expense_id": str(uuid.uuid4())}),
            "Expense not found",
        )

        remaining = _ok(await call("list_expenses"))
        assert {item["id"] for item in remaining["items"]} == {
            first["id"],
            third["id"],
        }


async def test_new_user_defaults_to_inr_and_can_switch_currency(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            return _ok(
                await client.call_tool(name, arguments or {}, raise_on_error=False)
            )

        assert await call("get_profile") == {
            "default_currency": "INR",
            "timezone": "UTC",
        }

        inr_expense = await call(
            "add_expense",
            {"amount": 100, "category": "food", "occurred_on": "2026-12-25"},
        )
        assert inr_expense["currency"] == "INR"
        assert inr_expense["amount"] == "100.00"

        switched = await call("set_preferences", {"default_currency": "USD"})
        assert switched == {"default_currency": "USD", "timezone": "UTC"}

        usd_expense = await call(
            "add_expense",
            {"amount": 20, "category": "food", "occurred_on": "2026-12-25"},
        )
        assert usd_expense["currency"] == "USD"
        assert usd_expense["amount"] == "20.00"

        switched_back = await call(
            "set_preferences",
            {"default_currency": "INR", "timezone": "Asia/Kolkata"},
        )
        assert switched_back == {
            "default_currency": "INR",
            "timezone": "Asia/Kolkata",
        }
        back_to_inr = await call(
            "add_expense",
            {"amount": 30, "category": "food", "occurred_on": "2026-12-25"},
        )
        assert back_to_inr["currency"] == "INR"

        summary = await call(
            "get_spending_summary",
            {"from_date": "2026-12-01", "to_date": "2026-12-31"},
        )
        assert summary["totals_by_currency"] == {"INR": "130.00", "USD": "20.00"}


async def test_pagination_through_mcp(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        _ok(
            await client.call_tool(
                "set_preferences",
                {"default_currency": "INR", "timezone": "Asia/Kolkata"},
                raise_on_error=False,
            )
        )
        for day in (
            "2026-12-01",
            "2026-12-02",
            "2026-12-03",
            "2026-12-04",
            "2026-12-05",
        ):
            _ok(
                await client.call_tool(
                    "add_expense",
                    {"amount": 10, "category": "food", "occurred_on": day},
                    raise_on_error=False,
                )
            )

        collected: list[str] = []
        cursor: str | None = None
        pages = 0
        while True:
            args: dict[str, Any] = {"limit": 2}
            if cursor is not None:
                args["cursor"] = cursor
            page = _ok(
                await client.call_tool("list_expenses", args, raise_on_error=False)
            )
            pages += 1
            assert len(page["items"]) <= 2
            collected.extend(item["id"] for item in page["items"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
            assert pages < 10

    assert pages == 3
    assert len(collected) == 5
    assert len(set(collected)) == 5


async def test_cross_user_isolation_through_mcp(
    dev_server: LiveServer,
    server_factory,
    dev_settings_factory,
    oauth_tokens: OAuthTokens,
) -> None:
    other_server = server_factory(
        dev_settings_factory(dev_user_subject="dev-user-2", dev_user_login="other")
    )
    other_tokens = perform_oauth_flow(other_server.base_url)
    shared_request_id = str(uuid.uuid4())

    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as owner:
        _ok(
            await owner.call_tool(
                "set_preferences",
                {"default_currency": "INR"},
                raise_on_error=False,
            )
        )
        owned = _ok(
            await owner.call_tool(
                "add_expense",
                {
                    "amount": 999,
                    "category": "food",
                    "occurred_on": "2026-12-25",
                    "note": "owner secret lunch",
                    "client_request_id": shared_request_id,
                },
                raise_on_error=False,
            )
        )

        async with Client(
            other_server.mcp_url, auth=other_tokens.access_token
        ) as other:
            _ok(
                await other.call_tool(
                    "set_preferences",
                    {"default_currency": "USD"},
                    raise_on_error=False,
                )
            )
            other_list = _ok(
                await other.call_tool("list_expenses", {}, raise_on_error=False)
            )
            assert other_list["items"] == []
            other_summary = _ok(
                await other.call_tool(
                    "get_spending_summary",
                    {"from_date": "2026-01-01", "to_date": "2026-12-31"},
                    raise_on_error=False,
                )
            )
            assert other_summary["buckets"] == []
            assert other_summary["totals_by_currency"] == {}

            _err(
                await other.call_tool(
                    "update_expense",
                    {"expense_id": owned["id"], "amount": 1},
                    raise_on_error=False,
                ),
                "Expense not found",
            )
            _err(
                await other.call_tool(
                    "delete_expense",
                    {"expense_id": owned["id"]},
                    raise_on_error=False,
                ),
                "Expense not found",
            )

            others_own = _ok(
                await other.call_tool(
                    "add_expense",
                    {
                        "amount": 5,
                        "category": "food",
                        "occurred_on": "2026-12-25",
                        "client_request_id": shared_request_id,
                    },
                    raise_on_error=False,
                )
            )
            assert others_own["id"] != owned["id"]
            assert others_own["currency"] == "USD"

        owner_list = _ok(
            await owner.call_tool("list_expenses", {}, raise_on_error=False)
        )
        assert [item["id"] for item in owner_list["items"]] == [owned["id"]]
        assert owner_list["items"][0]["amount"] == "999.00"
        assert owner_list["items"][0]["note"] == "owner secret lunch"


async def test_validation_errors_are_user_facing_tool_errors(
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

        for amount, expected in [
            (0, "greater than zero"),
            (-5, "greater than zero"),
            (10.999, "too many decimal places"),
        ]:
            _err(
                await call("add_expense", {"amount": amount, "category": "food"}),
                expected,
            )
        _err(
            await call(
                "add_expense",
                {"amount": 10.5, "currency": "JPY", "category": "food"},
            ),
            "too many decimal places",
        )
        _err(
            await call("add_expense", {"amount": 10, "category": "   "}),
            "Category must not be empty",
        )
        _err(
            await call(
                "add_expense",
                {"amount": 10, "category": "food", "currency": "ZZZ"},
            ),
            "Unknown ISO 4217 currency code",
        )
        _err(
            await call(
                "add_expense",
                {
                    "amount": 10,
                    "category": "food",
                    "occurred_on": "1899-12-31",
                },
            ),
            "Date must be between",
        )

        kwd = _ok(
            await call(
                "add_expense",
                {"amount": 1.234, "currency": "KWD", "category": "food"},
            )
        )
        assert kwd["amount"] == "1.234"
        assert kwd["currency"] == "KWD"

        _err(
            await call(
                "list_expenses",
                {"from_date": "2026-12-25", "to_date": "2026-12-01"},
            ),
            "from_date must be on or before to_date",
        )
        _err(await call("list_expenses", {"limit": 51}), "limit")
        _err(
            await call(
                "get_spending_summary",
                {"from_date": "2026-12-25", "to_date": "2026-12-01"},
            ),
            "from_date must be on or before to_date",
        )
        _err(
            await call("update_expense", {"expense_id": kwd["id"]}),
            "Provide at least one field to update",
        )
        _err(await call("set_preferences", {}), "Provide default_currency")
        _err(
            await call("set_preferences", {"timezone": "Mars/Olympus"}),
            "Unknown IANA timezone",
        )
        _err(
            await call("set_preferences", {"default_currency": "ZZZ"}),
            "Unknown ISO 4217 currency code",
        )


async def test_omitted_date_uses_the_users_timezone(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    timezone = "Asia/Kolkata"
    before = datetime.now(ZoneInfo(timezone)).date()
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        _ok(
            await client.call_tool(
                "set_preferences",
                {"default_currency": "INR", "timezone": timezone},
                raise_on_error=False,
            )
        )
        expense = _ok(
            await client.call_tool(
                "add_expense",
                {"amount": 25, "category": "food"},
                raise_on_error=False,
            )
        )
    after = datetime.now(ZoneInfo(timezone)).date()
    assert date.fromisoformat(expense["occurred_on"]) in {before, after}
