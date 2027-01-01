from __future__ import annotations

import csv
import io
import json
import re
import uuid
from typing import Any

import httpx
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


def _err(result: CallToolResult, contains: str) -> str:
    text = _text(result)
    assert result.is_error, f"Expected error containing {contains!r}, got {text}"
    assert contains.lower() in text.lower(), text
    return text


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


def _web_login(base_url: str) -> httpx.Client:
    client = httpx.Client(base_url=base_url, follow_redirects=True, timeout=20)
    response = client.get("/dashboard/login")
    assert response.status_code == 200, response.text[:300]
    assert response.url.path == "/dashboard", response.url
    return client


def _csrf_from_dashboard(html_text: str) -> str:
    match = re.search(r'name="csrf-token" content="([^"]+)"', html_text)
    assert match is not None
    return match.group(1)


async def test_income_lifecycle_and_summaries_through_mcp(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        await _set_prefs(client)

        categories = _ok(await call("get_income_categories"))
        assert [c["category"] for c in categories["categories"]] == [
            "salary",
            "freelance",
            "business",
            "investments",
            "rental",
            "gifts",
            "refunds",
            "other",
        ]

        request_id = str(uuid.uuid4())
        first_args = {
            "amount": 50000,
            "category": "Paycheck",
            "occurred_on": "2026-12-01",
            "note": "  December salary  ",
            "client_request_id": request_id,
        }
        first = _ok(await call("add_income", first_args))
        replay = _ok(await call("add_income", first_args))
        assert first["amount"] == "50000.00"
        assert first["currency"] == "INR"
        assert first["category"] == "salary"
        assert first["note"] == "December salary"
        assert first["occurred_on"] == "2026-12-01"
        assert replay["id"] == first["id"]

        second = _ok(
            await call(
                "add_income",
                {
                    "amount": 1000,
                    "currency": "usd",
                    "category": "consulting",
                    "occurred_on": "2026-12-05",
                    "note": "=freelance client",
                },
            )
        )
        assert second["currency"] == "USD"
        assert second["category"] == "freelance"
        assert second["amount"] == "1000.00"

        listing = _ok(await call("list_incomes", {"limit": 10}))
        assert len(listing["items"]) == 2
        assert [item["id"] for item in listing["items"]] == [
            second["id"],
            first["id"],
        ]
        sales_only = _ok(await call("list_incomes", {"category": "salary"}))
        assert [item["id"] for item in sales_only["items"]] == [first["id"]]

        summary = _ok(
            await call(
                "get_income_summary",
                {"from_date": "2026-12-01", "to_date": "2026-12-31"},
            )
        )
        assert summary["group_by"] == "category"
        assert {
            (b["key"], b["currency"], b["total"], b["count"])
            for b in summary["buckets"]
        } == {
            ("salary", "INR", "50000.00", 1),
            ("freelance", "USD", "1000.00", 1),
        }
        assert summary["totals_by_currency"] == {
            "INR": "50000.00",
            "USD": "1000.00",
        }

        by_month = _ok(
            await call(
                "get_income_summary",
                {
                    "from_date": "2026-12-01",
                    "to_date": "2026-12-31",
                    "group_by": "month",
                },
            )
        )
        assert {(b["key"], b["currency"], b["total"]) for b in by_month["buckets"]} == {
            ("2026-12", "INR", "50000.00"),
            ("2026-12", "USD", "1000.00"),
        }

        exported = _ok(
            await call(
                "export_incomes",
                {"format": "json", "category": "salary"},
            )
        )
        assert exported["count"] == 1
        records = json.loads(exported["content"])
        assert records[0]["category"] == "salary"
        assert records[0]["amount"] == "50000.00"

        csv_export = _ok(await call("export_incomes", {"format": "csv"}))
        rows = list(csv.DictReader(io.StringIO(csv_export["content"])))
        assert {row["category"] for row in rows} == {"salary", "freelance"}
        assert {row["currency"] for row in rows} == {"INR", "USD"}
        freelance_row = next(row for row in rows if row["category"] == "freelance")
        assert freelance_row["note"] == "'=freelance client"

        _err(
            await call("add_income", {"amount": 10, "category": "food"}),
            "Unknown income category",
        )
        _err(
            await call("add_income", {"amount": 0, "category": "salary"}),
            "greater than zero",
        )
        _err(
            await call(
                "add_income",
                {"amount": 10, "category": "salary", "currency": "ZZZ"},
            ),
            "Unknown ISO 4217 currency code",
        )
        _err(
            await call(
                "get_income_summary",
                {"from_date": "2026-12-25", "to_date": "2026-12-01"},
            ),
            "from_date must be on or before to_date",
        )

        deleted = _ok(await call("delete_income", {"income_id": first["id"]}))
        assert deleted == {"deleted": True, "income_id": first["id"]}
        _err(
            await call("delete_income", {"income_id": first["id"]}),
            "Income not found",
        )
        remaining = _ok(await call("list_incomes"))
        assert [item["id"] for item in remaining["items"]] == [second["id"]]


async def test_income_pagination_and_quota(
    server_factory: Any, dev_settings_factory: Any
) -> None:
    server = server_factory(dev_settings_factory(max_incomes_per_user=3))
    tokens = perform_oauth_flow(server.base_url)
    async with Client(server.mcp_url, auth=tokens.access_token) as client:

        async def call(
            name: str, arguments: dict[str, Any] | None = None
        ) -> CallToolResult:
            return await client.call_tool(name, arguments or {}, raise_on_error=False)

        for index in range(3):
            _ok(
                await call(
                    "add_income",
                    {
                        "amount": 100 + index,
                        "category": "other",
                        "occurred_on": f"2026-12-0{index + 1}",
                    },
                )
            )
        _err(
            await call(
                "add_income",
                {"amount": 1, "category": "other", "occurred_on": "2026-12-09"},
            ),
            "Income limit reached",
        )
        page_one = _ok(await call("list_incomes", {"limit": 2}))
        assert len(page_one["items"]) == 2
        assert page_one["next_cursor"] is not None
        page_two = _ok(
            await call(
                "list_incomes",
                {"limit": 2, "cursor": page_one["next_cursor"]},
            )
        )
        assert len(page_two["items"]) == 1
        assert page_two["next_cursor"] is None
        ids = {item["id"] for item in page_one["items"] + page_two["items"]}
        assert len(ids) == 3


async def test_income_tools_are_isolated_between_users(
    dev_server: LiveServer,
    server_factory: Any,
    dev_settings_factory: Any,
    oauth_tokens: OAuthTokens,
) -> None:
    other_server = server_factory(
        dev_settings_factory(dev_user_subject="dev-user-income", dev_user_login="other")
    )
    other_tokens = perform_oauth_flow(other_server.base_url)

    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as owner:
        await _set_prefs(owner)
        mine = _ok(
            await owner.call_tool(
                "add_income",
                {"amount": 900, "category": "salary", "occurred_on": "2026-12-25"},
                raise_on_error=False,
            )
        )
        async with Client(
            other_server.mcp_url, auth=other_tokens.access_token
        ) as other:
            await _set_prefs(other, currency="USD")
            empty = _ok(await other.call_tool("list_incomes", {}, raise_on_error=False))
            assert empty["items"] == []
            summary = _ok(
                await other.call_tool(
                    "get_income_summary",
                    {"from_date": "2026-01-01", "to_date": "2026-12-31"},
                    raise_on_error=False,
                )
            )
            assert summary["buckets"] == []
            assert summary["totals_by_currency"] == {}
            _err(
                await other.call_tool(
                    "delete_income", {"income_id": mine["id"]}, raise_on_error=False
                ),
                "Income not found",
            )
            theirs = _ok(
                await other.call_tool(
                    "add_income",
                    {"amount": 50, "category": "gifts", "occurred_on": "2026-12-25"},
                    raise_on_error=False,
                )
            )
            assert theirs["currency"] == "USD"
            assert theirs["id"] != mine["id"]

        owner_list = _ok(
            await owner.call_tool("list_incomes", {}, raise_on_error=False)
        )
        assert [item["id"] for item in owner_list["items"]] == [mine["id"]]


async def test_landing_page_public_assets_and_auth_guards(
    dev_server: LiveServer,
) -> None:
    async with httpx.AsyncClient(base_url=dev_server.base_url, timeout=15) as client:
        landing = await client.get("/")
        assert landing.status_code == 200
        assert f"{dev_server.base_url}/mcp" in landing.text
        assert "Sign in with GitHub" in landing.text
        assert "/logo.svg" in landing.text
        assert "Content-Security-Policy" in landing.headers

        css = await client.get("/static/site.css")
        assert css.status_code == 200
        assert css.headers["content-type"].startswith("text/css")
        missing = await client.get("/static/nope.js")
        assert missing.status_code == 404

        favicon = await client.get("/favicon.ico", follow_redirects=False)
        assert favicon.status_code == 307
        assert favicon.headers["location"] == "/logo.svg"

        dashboard = await client.get("/dashboard", follow_redirects=False)
        assert dashboard.status_code == 303
        assert dashboard.headers["location"] == "/?signin=required"

        overview = await client.get("/api/dashboard/overview")
        assert overview.status_code == 401
        overview_error = overview.json()
        assert overview_error["error"] == "Not authenticated"
        assert overview_error["code"] == "not_authenticated"
        assert "reconnect" in overview_error["hint"].lower()
        assert overview_error["request_id"] == overview.headers["x-request-id"]

        quick = await client.post(
            "/api/dashboard/transactions",
            json={"kind": "expense", "amount": 10, "category": "food"},
        )
        assert quick.status_code == 401

        callback = await client.get(
            "/dashboard/callback?code=abc&state=xyz", follow_redirects=False
        )
        assert callback.status_code == 400
        assert "Sign-in expired" in callback.text


async def test_dashboard_login_overview_quick_add_export_and_logout(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    today = today_in_timezone("Asia/Kolkata")
    current_month = month_start(today)
    previous_month = shift_month(current_month, -1)
    month_value = format_month(current_month)

    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        await _set_prefs(client)

        async def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            return _ok(await client.call_tool(name, arguments, raise_on_error=False))

        await call(
            "add_expense",
            {
                "amount": 300,
                "category": "food",
                "subcategory": "restaurants",
                "occurred_on": today.isoformat(),
                "note": "lunch",
            },
        )
        await call(
            "add_expense",
            {
                "amount": 200,
                "category": "transport",
                "subcategory": "cab",
                "occurred_on": today.isoformat(),
                "note": "airport",
            },
        )
        await call(
            "add_expense",
            {
                "amount": 100,
                "category": "food",
                "subcategory": "groceries",
                "occurred_on": previous_month.replace(day=5).isoformat(),
            },
        )
        await call(
            "add_income",
            {
                "amount": 1000,
                "category": "salary",
                "occurred_on": today.isoformat(),
                "note": "salary dec",
            },
        )
        await call(
            "add_income",
            {
                "amount": 500,
                "category": "freelance",
                "occurred_on": previous_month.replace(day=5).isoformat(),
            },
        )
        await call(
            "set_budget",
            {"category": "food", "amount": 500, "month": month_value},
        )

    web = _web_login(dev_server.base_url)
    try:
        dashboard = web.get("/dashboard")
        assert dashboard.status_code == 200
        assert 'name="csrf-token"' in dashboard.text
        csrf = _csrf_from_dashboard(dashboard.text)

        overview_response = web.get("/api/dashboard/overview")
        assert overview_response.status_code == 200
        data = overview_response.json()
        assert data["profile"]["login"] == "dev-user"
        assert data["profile"]["default_currency"] == "INR"
        assert data["profile"]["timezone"] == "Asia/Kolkata"
        assert data["profile"]["today"] == today.isoformat()
        assert data["month"] == month_value
        assert data["selected_currency"] == "INR"
        assert "INR" in data["currencies"]

        summary = data["summary"]
        assert summary["income"] == "1000.00"
        assert summary["income_value"] == 1000.0
        assert summary["expenses"] == "500.00"
        assert summary["expenses_value"] == 500.0
        assert summary["net"] == "500.00"
        assert summary["net_value"] == 500.0
        assert summary["expense_count"] == 2
        assert summary["income_count"] == 1
        assert summary["savings_rate"] == 50.0

        assert [
            (c["category"], c["amount"], c["share"]) for c in data["expense_categories"]
        ] == [("food", "300.00", 60.0), ("transport", "200.00", 40.0)]
        assert [
            (c["category"], c["amount"], c["share"]) for c in data["income_categories"]
        ] == [("salary", "1000.00", 100.0)]

        assert len(data["budgets"]) == 1
        budget = data["budgets"][0]
        assert budget["category"] == "food"
        assert budget["limit"] == "500.00"
        assert budget["spent"] == "300.00"
        assert budget["remaining"] == "200.00"
        assert budget["percent"] == 60.0
        assert budget["over_budget"] is False

        trends = data["trends"]
        assert len(trends) == 6
        assert trends[-1]["month"] == month_value
        assert trends[-1]["expenses"] == "500.00"
        assert trends[-1]["income"] == "1000.00"
        assert trends[-2]["month"] == format_month(previous_month)
        assert trends[-2]["expenses"] == "100.00"
        assert trends[-2]["income"] == "500.00"
        assert trends[0]["income_value"] == 0.0

        recent = data["recent_transactions"]
        assert len(recent) == 5
        assert {item["kind"] for item in recent} == {"expense", "income"}
        assert (
            sum(1 for item in recent if item["occurred_on"] == today.isoformat()) == 3
        )
        assert any(item["note"] == "lunch" for item in recent)
        assert data["has_data"] is True
        expense_catalog = {c["category"]: c for c in data["categories"]["expense"]}
        assert "restaurants" in expense_catalog["food"]["subcategories"]
        income_catalog = {c["category"] for c in data["categories"]["income"]}
        assert "salary" in income_catalog

        added = _web_post(
            web,
            "/api/dashboard/transactions",
            {
                "kind": "expense",
                "amount": "150",
                "currency": "INR",
                "category": "food",
                "subcategory": "coffee",
                "occurred_on": today.isoformat(),
                "note": "coffee",
            },
            csrf,
        )
        assert added.status_code == 201
        assert added.json()["ok"] is True
        assert added.json()["transaction"]["category"] == "food"
        assert added.json()["transaction"]["subcategory"] == "coffee"

        added_income = _web_post(
            web,
            "/api/dashboard/transactions",
            {
                "kind": "income",
                "amount": "250",
                "currency": "INR",
                "category": "gifts",
                "occurred_on": today.isoformat(),
            },
            csrf,
        )
        assert added_income.status_code == 201
        refreshed = web.get("/api/dashboard/overview").json()
        assert refreshed["summary"]["expenses"] == "650.00"
        assert refreshed["summary"]["income"] == "1250.00"
        assert refreshed["summary"]["expense_count"] == 3
        assert refreshed["summary"]["income_count"] == 2

        no_csrf = _web_post(
            web,
            "/api/dashboard/transactions",
            {"kind": "expense", "amount": "10", "category": "food"},
            None,
        )
        assert no_csrf.status_code == 403
        wrong_csrf = _web_post(
            web,
            "/api/dashboard/transactions",
            {"kind": "expense", "amount": "10", "category": "food"},
            "wrong-token",
        )
        assert wrong_csrf.status_code == 403
        bad_payload = _web_post(
            web,
            "/api/dashboard/transactions",
            {"kind": "expense", "amount": "0", "category": "food"},
            csrf,
        )
        assert bad_payload.status_code == 400
        assert "greater than zero" in bad_payload.json()["error"]
        bad_kind = _web_post(
            web,
            "/api/dashboard/transactions",
            {"kind": "transfer", "amount": "10", "category": "food"},
            csrf,
        )
        assert bad_kind.status_code == 400

        exported = web.get("/api/dashboard/export.csv", params={"month": month_value})
        assert exported.status_code == 200
        assert exported.headers["content-type"].startswith("text/csv")
        assert "attachment; filename=" in exported.headers["content-disposition"]
        rows = list(csv.DictReader(io.StringIO(exported.text)))
        assert {row["kind"] for row in rows} == {"expense", "income"}
        assert any(row["note"] == "coffee" for row in rows)
        assert all(row["currency"] == "INR" for row in rows)

        bad_month = web.get("/api/dashboard/overview", params={"month": "2026-13"})
        assert bad_month.status_code == 400
        future = web.get("/api/dashboard/overview", params={"month": "2099-01"})
        assert future.status_code == 400
        assert "future" in future.json()["error"]
        bad_currency = web.get("/api/dashboard/overview", params={"currency": "ZZZ"})
        assert bad_currency.status_code == 400

        logout = web.get("/dashboard/logout")
        assert logout.status_code == 200
        assert logout.url.path == "/"
        assert web.get("/api/dashboard/overview").status_code == 401
    finally:
        web.close()


def _web_post(
    client: httpx.Client, path: str, payload: dict[str, Any], csrf: str | None
) -> httpx.Response:
    headers = {"Content-Type": "application/json"}
    if csrf is not None:
        headers["X-CSRF-Token"] = csrf
    return client.post(path, json=payload, headers=headers)


async def test_dashboard_isolated_between_users(
    dev_server: LiveServer,
    server_factory: Any,
    dev_settings_factory: Any,
    oauth_tokens: OAuthTokens,
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as owner:
        await _set_prefs(owner)
        _ok(
            await owner.call_tool(
                "add_income",
                {
                    "amount": 999,
                    "category": "salary",
                    "occurred_on": today_in_timezone("Asia/Kolkata").isoformat(),
                },
                raise_on_error=False,
            )
        )

    other_server = server_factory(
        dev_settings_factory(dev_user_subject="dev-user-web-2", dev_user_login="other2")
    )
    other_tokens = perform_oauth_flow(other_server.base_url)
    async with Client(other_server.mcp_url, auth=other_tokens.access_token) as other:
        await _set_prefs(other, currency="USD")

    other_web = _web_login(other_server.base_url)
    try:
        data = other_web.get("/api/dashboard/overview").json()
        assert data["profile"]["login"] == "other2"
        assert data["has_data"] is False
        assert data["summary"]["income_value"] == 0.0
        assert data["summary"]["net_value"] == 0.0
        assert data["recent_transactions"] == []
        assert data["expense_categories"] == []
        assert data["income_categories"] == []
        assert data["budgets"] == []
        assert data["currencies"] == ["USD"]
        assert any(c["category"] == "salary" for c in data["categories"]["income"])
        assert data["trends"] and all(t["income_value"] == 0.0 for t in data["trends"])

        csrf = _csrf_from_dashboard(other_web.get("/dashboard").text)
        today = today_in_timezone("Asia/Kolkata")
        quick = _web_post(
            other_web,
            "/api/dashboard/transactions",
            {
                "kind": "expense",
                "amount": "100",
                "currency": "USD",
                "category": "food",
                "occurred_on": today.isoformat(),
            },
            csrf,
        )
        assert quick.status_code == 201
        updated = other_web.get("/api/dashboard/overview").json()
        assert updated["has_data"] is True
        assert updated["summary"]["expenses"] == "100.00"
        assert updated["summary"]["income"] == "0.00"
        assert updated["summary"]["net"] == "-100.00"
        assert updated["summary"]["net_value"] == -100.0
        assert updated["summary"]["savings_rate"] is None
    finally:
        other_web.close()

    owner_web = _web_login(dev_server.base_url)
    try:
        owner_data = owner_web.get("/api/dashboard/overview").json()
        assert owner_data["summary"]["income_value"] == 999.0
        assert owner_data["has_data"] is True
    finally:
        owner_web.close()
