from __future__ import annotations

from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from conftest import LiveServer
from expense_tracker_mcp.domain.dates import today_in_timezone


def _extract_redirect(response: httpx.Response, base_url: str) -> str:
    assert response.status_code in (302, 303, 307), response.text[:300]
    return urljoin(base_url, response.headers["location"])


async def test_frontend_next_login_token_cors_and_quick_add(
    dev_server: LiveServer,
) -> None:
    frontend_origin = "http://localhost:5173"
    next_url = f"{frontend_origin}/auth/callback"
    async with httpx.AsyncClient(
        base_url=dev_server.base_url, follow_redirects=False, timeout=20
    ) as client:
        # 1. Login starts on the backend and remembers the allowed frontend URL.
        start = await client.get("/dashboard/login", params={"next": next_url})
        authorize_url = _extract_redirect(start, dev_server.base_url)
        parsed_auth = urlsplit(authorize_url)
        assert parsed_auth.path == "/authorize"
        assert parse_qs(parsed_auth.query)["redirect_uri"] == [
            f"{dev_server.base_url}/dashboard/callback"
        ]

        # 2. Dev provider auto-approves and redirects to our callback.
        approve = await client.get(authorize_url)
        callback_url = _extract_redirect(approve, dev_server.base_url)
        assert urlsplit(callback_url).path == "/dashboard/callback"

        # 3. Callback redirects to the React frontend with the session token
        # in the URL fragment (never sent to servers or logs).
        finished = await client.get(callback_url)
        redirect_target = _extract_redirect(finished, dev_server.base_url)
        parsed_target = urlsplit(redirect_target)
        assert f"{parsed_target.scheme}://{parsed_target.netloc}" == frontend_origin
        assert parsed_target.path == "/auth/callback"
        assert parsed_target.query == ""
        assert parsed_target.fragment.startswith("token=")
        token = parse_qs(parsed_target.fragment)["token"][0]
        assert token
        assert "et_session" not in client.cookies

        headers = {"Authorization": f"Bearer {token}", "Origin": frontend_origin}
        overview = await client.get("/api/dashboard/overview", headers=headers)
        assert overview.status_code == 200, overview.text
        assert overview.headers.get("access-control-allow-origin") == frontend_origin
        data = overview.json()
        assert data["profile"]["login"] == "dev-user"
        assert data["selected_currency"] == "INR"

        # Bearer quick add works cross-origin without a CSRF token.
        today = today_in_timezone("Asia/Kolkata").isoformat()
        added = await client.post(
            "/api/dashboard/transactions",
            headers={**headers, "Content-Type": "application/json"},
            json={
                "kind": "expense",
                "amount": "125",
                "currency": "INR",
                "category": "food",
                "subcategory": "restaurants",
                "occurred_on": today,
                "note": "frontend quick add",
            },
        )
        assert added.status_code == 201, added.text
        refreshed = await client.get("/api/dashboard/overview", headers=headers)
        assert refreshed.json()["summary"]["expenses"] == "125.00"

        # CSV export works with the bearer token and exposes Content-Disposition.
        exported = await client.get("/api/dashboard/export.csv", headers=headers)
        assert exported.status_code == 200
        assert exported.headers.get("access-control-allow-origin") == frontend_origin
        exposed = exported.headers.get("access-control-expose-headers", "")
        assert {item.strip() for item in exposed.split(",")} == {
            "Content-Disposition",
            "X-Request-ID",
            "Retry-After",
        }
        assert "frontend quick add" in exported.text

        invalid = await client.get(
            "/api/dashboard/overview",
            headers={"Authorization": "Bearer not-a-real-token"},
        )
        assert invalid.status_code == 401

        # CORS preflight allows the dev frontend origin and rejects unknown origins.
        preflight = await client.options(
            "/api/dashboard/overview",
            headers={
                "Origin": frontend_origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == frontend_origin
        assert (
            "authorization"
            in preflight.headers.get("access-control-allow-headers", "").lower()
        )

        evil = await client.options(
            "/api/dashboard/overview",
            headers={
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert evil.headers.get("access-control-allow-origin") != "https://evil.example"


async def test_frontend_login_rejects_disallowed_next_origin(
    dev_server: LiveServer,
) -> None:
    async with httpx.AsyncClient(
        base_url=dev_server.base_url, follow_redirects=False, timeout=20
    ) as client:
        for bad in (
            "https://evil.example/auth/callback",
            "javascript:alert(1)",
            "http://localhost:5173.evil.example/callback",
            "http://user:pass@localhost:5173/callback",
            "http://localhost:5173/callback#fragment",
        ):
            response = await client.get("/dashboard/login", params={"next": bad})
            assert response.status_code == 400, (bad, response.status_code)
            assert "Invalid" in response.text
        no_redirect = await client.get("/dashboard/login")
        assert no_redirect.status_code == 302
        assert no_redirect.headers["location"].startswith(
            f"{dev_server.base_url}/authorize?"
        )


def test_cors_headers_do_not_apply_to_unknown_origin(dev_server: LiveServer) -> None:
    response = httpx.get(
        f"{dev_server.base_url}/api/dashboard/overview",
        headers={"Origin": "https://evil.example"},
    )
    assert response.status_code in (401, 403)
    assert response.headers.get("access-control-allow-origin") is None
