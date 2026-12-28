from __future__ import annotations

import csv
import io
import json
from typing import Any

from fastmcp import Client
from fastmcp.client.client import CallToolResult
from starlette.testclient import TestClient

from conftest import LiveServer, OAuthTokens, perform_oauth_flow
from expense_tracker_mcp.app import create_http_app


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


async def test_export_and_delete_all_data_through_mcp(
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
        _ok(
            await call(
                "add_expense",
                {
                    "amount": 100,
                    "category": "food",
                    "occurred_on": "2026-12-24",
                    "note": "export lunch",
                },
            )
        )
        _ok(
            await call(
                "add_expense",
                {
                    "amount": 20,
                    "currency": "USD",
                    "category": "travel",
                    "occurred_on": "2026-12-25",
                },
            )
        )
        _ok(
            await call(
                "add_income",
                {
                    "amount": 5000,
                    "category": "salary",
                    "occurred_on": "2026-12-25",
                },
            )
        )

        exported_json = _ok(await call("export_expenses", {"format": "json"}))
        assert exported_json["format"] == "json"
        assert exported_json["count"] == 2
        assert exported_json["filename"] == "expenses.json"
        records = json.loads(exported_json["content"])
        assert {(r["category"], r["amount"], r["currency"]) for r in records} == {
            ("food", "100.00", "INR"),
            ("travel", "20.00", "USD"),
        }
        assert all(r["id"] and r["occurred_on"] for r in records)

        filtered_csv = _ok(
            await call(
                "export_expenses",
                {
                    "format": "csv",
                    "from_date": "2026-12-25",
                    "to_date": "2026-12-25",
                },
            )
        )
        assert filtered_csv["count"] == 1
        rows = list(csv.DictReader(io.StringIO(filtered_csv["content"])))
        assert len(rows) == 1
        assert rows[0]["category"] == "travel"
        assert rows[0]["currency"] == "USD"
        assert rows[0]["amount"] == "20.00"

        _err(
            await call("delete_all_my_data", {"confirm": "yes"}),
            "confirm",
        )
        deleted = _ok(await call("delete_all_my_data", {"confirm": "DELETE ALL"}))
        assert deleted == {
            "deleted_expenses": 2,
            "deleted_incomes": 1,
            "deleted_profile": True,
        }

        after = _ok(await call("list_expenses"))
        assert after["items"] == []
        after_income = _ok(await call("list_incomes"))
        assert after_income["items"] == []
        profile = _ok(await call("get_profile"))
        assert profile == {"default_currency": "INR", "timezone": "UTC"}


async def test_expense_quota_is_enforced_per_user(
    server_factory,
    dev_settings_factory,
) -> None:
    server = server_factory(dev_settings_factory(max_expenses_per_user=2))
    tokens = perform_oauth_flow(server.base_url)
    async with Client(server.mcp_url, auth=tokens.access_token) as client:

        async def add() -> CallToolResult:
            return await client.call_tool(
                "add_expense",
                {"amount": 10, "category": "food", "occurred_on": "2026-12-25"},
                raise_on_error=False,
            )

        _ok(await add())
        _ok(await add())
        _err(await add(), "Expense limit reached")


async def test_per_user_rate_limit_is_enforced(
    server_factory,
    dev_settings_factory,
) -> None:
    server = server_factory(
        dev_settings_factory(rate_limit_user_per_minute=2, rate_limit_ip_per_minute=100)
    )
    tokens = perform_oauth_flow(server.base_url)
    async with Client(server.mcp_url, auth=tokens.access_token) as client:
        first = await client.call_tool("get_profile", {}, raise_on_error=False)
        second = await client.call_tool("get_profile", {}, raise_on_error=False)
        third = await client.call_tool("get_profile", {}, raise_on_error=False)
        _ok(first)
        _ok(second)
        text = _err(third, "Rate limit exceeded")
        assert "seconds" in text


def test_per_ip_rate_limit_and_health_exemption(dev_settings_factory) -> None:
    settings = dev_settings_factory(rate_limit_ip_per_minute=2)
    app = create_http_app(settings)
    with TestClient(app) as client:
        metadata_path = "/.well-known/oauth-authorization-server"
        assert client.get(metadata_path).status_code == 200
        assert client.get(metadata_path).status_code == 200
        limited = client.get(metadata_path)
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) >= 1
        assert client.get("/healthz").status_code == 200
