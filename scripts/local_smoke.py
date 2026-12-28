#!/usr/bin/env python3
"""End-to-end local smoke test: OAuth discovery, DCR, PKCE, token, MCP tool call.

Usage:
    uv run python scripts/local_smoke.py --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import re
import secrets
import sys
from urllib.parse import parse_qs, urlparse

import httpx
from fastmcp import Client

REDIRECT_URI = "http://127.0.0.1:9999/callback"


def _header_param(header: str, name: str) -> str:
    match = re.search(rf'{name}="([^"]+)"', header)
    if match is None:
        raise SystemExit(f"Missing {name} in WWW-Authenticate: {header!r}")
    return match.group(1)


def run_oauth_flow(base_url: str) -> str:
    with httpx.Client(timeout=15, follow_redirects=False) as client:
        health = client.get(f"{base_url}/healthz")
        health.raise_for_status()
        print("1. healthz:", health.json())

        challenge = client.post(
            f"{base_url}/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2026-07-28",
                    "capabilities": {},
                    "clientInfo": {"name": "local-smoke", "version": "1.0"},
                },
            },
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
        if challenge.status_code != 401:
            raise SystemExit(f"Expected 401 from /mcp, got {challenge.status_code}")
        header = challenge.headers["www-authenticate"]
        prm_url = _header_param(header, "resource_metadata")
        print("2. unauthenticated /mcp -> 401; resource metadata:", prm_url)

        prm = client.get(prm_url).json()
        issuer = prm["authorization_servers"][0].rstrip("/")
        metadata = client.get(f"{issuer}/.well-known/oauth-authorization-server").json()
        print(
            "3. discovered authorization server:",
            metadata["issuer"],
            "| PKCE:",
            metadata["code_challenge_methods_supported"],
        )

        registration = client.post(
            metadata["registration_endpoint"],
            json={
                "client_name": "local-smoke",
                "redirect_uris": [REDIRECT_URI],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        registration.raise_for_status()
        client_id = registration.json()["client_id"]
        print("4. dynamic client registration -> client_id:", client_id[:8] + "...")

        verifier = secrets.token_urlsafe(64)
        challenge_value = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        state = secrets.token_urlsafe(16)
        authorize = client.get(
            metadata["authorization_endpoint"],
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": REDIRECT_URI,
                "code_challenge": challenge_value,
                "code_challenge_method": "S256",
                "state": state,
                "resource": prm["resource"],
            },
        )
        if authorize.status_code not in (302, 303, 307):
            raise SystemExit(
                f"Expected redirect from /authorize, got {authorize.status_code}: "
                f"{authorize.text[:200]}"
            )
        callback = parse_qs(urlparse(authorize.headers["location"]).query)
        if callback.get("state") != [state]:
            raise SystemExit("OAuth state mismatch")
        code = callback["code"][0]
        print("5. authorization code issued (PKCE S256, state verified)")

        token_response = client.post(
            metadata["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "client_id": client_id,
                "code_verifier": verifier,
                "resource": prm["resource"],
            },
        )
        token_response.raise_for_status()
        token_data = token_response.json()
        print(
            "6. token exchange -> access token issued; refresh token:",
            bool(token_data.get("refresh_token")),
        )
        return str(token_data["access_token"])


async def call_mcp(mcp_url: str, access_token: str) -> None:
    async with Client(mcp_url, auth=access_token) as client:

        async def call(name: str, arguments: dict[str, object] | None = None) -> dict:
            result = await client.call_tool(name, arguments or {}, raise_on_error=False)
            if result.is_error:
                raise SystemExit(f"{name} failed: {result.content}")
            if result.structured_content is None:
                raise SystemExit(f"{name} returned no structured content")
            return dict(result.structured_content)

        tools = await client.list_tools()
        print("7. tools/list:", [tool.name for tool in tools])
        whoami = await call("whoami")
        print("8. whoami:", json.dumps(whoami, indent=2))

        profile = await call(
            "set_preferences",
            {
                "default_currency": "INR",
                "timezone": "Asia/Kolkata",
            },
        )
        print("9. set_preferences:", profile)

        catalog = await call("get_categories")
        if not any(entry["category"] == "food" for entry in catalog["categories"]):
            raise SystemExit(f"Missing food category in catalog: {catalog}")
        income_catalog = await call("get_income_categories")
        if not any(
            entry["category"] == "salary" for entry in income_catalog["categories"]
        ):
            raise SystemExit(f"Missing salary in income categories: {income_catalog}")
        category = "food"
        token = secrets.token_hex(3)
        first = await call(
            "add_expense",
            {
                "amount": 180,
                "category": "Food & Dining",
                "subcategory": "Restaurant",
                "note": f"smoke test lunch {token}",
            },
        )
        if first["category"] != "food" or first["subcategory"] != "restaurants":
            raise SystemExit(f"Category alias normalization failed: {first}")
        request_id = secrets.token_hex(16)
        request_id = (
            f"{request_id[:8]}-{request_id[8:12]}-{request_id[12:16]}-"
            f"{request_id[16:20]}-{request_id[20:32]}"
        )
        second_args = {
            "amount": 50.5,
            "category": category,
            "subcategory": "Delivery",
            "note": f"smoke test delivery {token}",
            "client_request_id": request_id,
        }
        second = await call("add_expense", second_args)
        replay = await call("add_expense", second_args)
        if replay["id"] != second["id"]:
            raise SystemExit("Idempotent replay created a duplicate")
        print(
            f"10. add_expense: {first['amount']} {first['currency']} "
            f"{first['category']} + {second['amount']} {second['currency']} "
            "(idempotent replay OK)"
        )

        listing = await call("list_expenses", {"category": category})
        if len(listing["items"]) != 2:
            raise SystemExit(f"Expected 2 expenses, got {listing}")
        print(
            "11. list_expenses:",
            len(listing["items"]),
            "items;",
            "next_cursor:",
            listing["next_cursor"],
        )

        summary = await call("get_spending_summary", {"group_by": "category"})
        matching = [b for b in summary["buckets"] if b["key"] == category]
        if matching != [
            {
                "key": category,
                "currency": "INR",
                "total": "230.50",
                "count": 2,
            }
        ]:
            raise SystemExit(f"Unexpected summary bucket: {summary}")
        print("12. get_spending_summary bucket:", matching[0])
        print("    totals_by_currency:", summary["totals_by_currency"])

        sub_summary = await call(
            "get_spending_summary", {"group_by": "subcategory", "category": category}
        )
        sub_buckets = {
            (b["key"], b["currency"], b["total"], b["count"])
            for b in sub_summary["buckets"]
        }
        if sub_buckets != {
            ("food / restaurants", "INR", "180.00", 1),
            ("food / food delivery", "INR", "50.50", 1),
        }:
            raise SystemExit(f"Unexpected subcategory buckets: {sub_summary}")
        print("    subcategory buckets:", sorted(sub_buckets))

        found = await call("search_expenses", {"query": token})
        if {item["id"] for item in found["items"]} != {first["id"], second["id"]}:
            raise SystemExit(f"Search failed: {found}")
        print("    search_expenses: both smoke expenses found by note token")

        trends = await call("get_monthly_trends", {"months": 2, "category": category})
        if not trends["buckets"] or trends["totals_by_currency"].get("INR") is None:
            raise SystemExit(f"Unexpected monthly trends: {trends}")
        print(
            "    get_monthly_trends:",
            trends["from_month"],
            "->",
            trends["to_month"],
            "totals:",
            trends["totals_by_currency"],
        )

        income = await call(
            "add_income",
            {
                "amount": 2500,
                "category": "Paycheck",
                "note": f"smoke salary {token}",
            },
        )
        if income["category"] != "salary" or income["amount"] != "2500.00":
            raise SystemExit(f"Income alias normalization failed: {income}")
        income_list = await call("list_incomes", {"category": "salary"})
        if not any(item["id"] == income["id"] for item in income_list["items"]):
            raise SystemExit(f"Income list failed: {income_list}")
        income_summary = await call("get_income_summary", {"group_by": "category"})
        if not any(
            bucket["key"] == "salary" and bucket["currency"] == "INR"
            for bucket in income_summary["buckets"]
        ):
            raise SystemExit(f"Income summary failed: {income_summary}")
        deleted_income = await call("delete_income", {"income_id": income["id"]})
        if not deleted_income.get("deleted"):
            raise SystemExit(f"Income delete failed: {deleted_income}")
        print("    income: add_income/list_incomes/get_income_summary/delete_income OK")

        updated = await call(
            "update_expense",
            {
                "expense_id": first["id"],
                "amount": 200.5,
                "note": "",
            },
        )
        if (
            updated["amount"] != "200.50"
            or updated["note"] is not None
            or updated["subcategory"] != "restaurants"
        ):
            raise SystemExit(f"Update failed: {updated}")
        print(
            "13. update_expense:",
            updated["amount"],
            updated["currency"],
            "note cleared",
        )

        for expense in (first, second):
            deleted = await call("delete_expense", {"expense_id": expense["id"]})
            if not deleted.get("deleted"):
                raise SystemExit(f"Delete failed: {deleted}")
        after = await call("search_expenses", {"query": token})
        if after["items"]:
            raise SystemExit(f"Cleanup failed: {after}")
        print("14. delete_expense: both smoke expenses removed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Base URL of a locally running server (default: %(default)s)",
    )
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")
    access_token = run_oauth_flow(base_url)
    asyncio.run(call_mcp(f"{base_url}/mcp", access_token))
    print("\nLocal OAuth + MCP smoke test passed.")


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError as exc:
        print(f"Request failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
