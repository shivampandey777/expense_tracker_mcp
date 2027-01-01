from __future__ import annotations

import re

import asyncpg
import httpx
import pytest
from fastmcp import Client

from conftest import (
    MCP_HEADERS,
    MCP_INITIALIZE_BODY,
    LiveServer,
    OAuthTokens,
    perform_oauth_flow,
)


def _asyncpg_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url.removeprefix("postgresql+asyncpg://")
    return url


async def _whoami(server: LiveServer, token: str) -> dict[str, object]:
    async with Client(server.mcp_url, auth=token) as client:
        result = await client.call_tool("whoami", {})
        assert result.structured_content is not None
        return dict(result.structured_content)


async def test_healthz_is_public(dev_server: LiveServer) -> None:
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{dev_server.base_url}/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "Expense Tracker MCP"
    assert payload["version"]
    assert payload["request_id"] == response.headers["x-request-id"]


async def test_mcp_requires_auth_and_advertises_oauth_metadata(
    dev_server: LiveServer,
) -> None:
    async with httpx.AsyncClient(follow_redirects=False) as client:
        challenge = await client.post(
            dev_server.mcp_url, json=MCP_INITIALIZE_BODY, headers=MCP_HEADERS
        )
        assert challenge.status_code == 401
        header = challenge.headers["www-authenticate"]
        assert header.startswith("Bearer ")
        match = re.search(r'resource_metadata="([^"]+)"', header)
        assert match is not None
        prm_response = await client.get(match.group(1))
        assert prm_response.status_code == 200
        prm = prm_response.json()
        assert prm["resource"] == dev_server.mcp_url
        assert prm["authorization_servers"]

        issuer = prm["authorization_servers"][0].rstrip("/")
        metadata_response = await client.get(
            f"{issuer}/.well-known/oauth-authorization-server"
        )
        assert metadata_response.status_code == 200
        metadata = metadata_response.json()
        assert metadata["authorization_endpoint"].endswith("/authorize")
        assert metadata["token_endpoint"].endswith("/token")
        assert metadata["registration_endpoint"].endswith("/register")
        assert "S256" in metadata["code_challenge_methods_supported"]


async def test_full_oauth_flow_calls_whoami_and_provisions_one_user(
    dev_server: LiveServer,
    oauth_tokens: OAuthTokens,
    test_database_url: str,
) -> None:
    first = await _whoami(dev_server, oauth_tokens.access_token)
    second = await _whoami(dev_server, oauth_tokens.access_token)

    assert first == second
    assert first["provider"] == "dev"
    assert first["login"] == "dev-user"
    assert isinstance(first["user_id"], str) and first["user_id"]

    connection = await asyncpg.connect(_asyncpg_url(test_database_url))
    try:
        rows = await connection.fetch(
            "SELECT id::text, provider, provider_subject, login FROM users"
        )
    finally:
        await connection.close()
    assert [dict(row) for row in rows] == [
        {
            "id": first["user_id"],
            "provider": "dev",
            "provider_subject": "dev-user-1",
            "login": "dev-user",
        }
    ]


async def test_tool_schema_exposes_no_user_id_argument(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    async with Client(dev_server.mcp_url, auth=oauth_tokens.access_token) as client:
        tools = await client.list_tools()
    whoami = next(tool for tool in tools if tool.name == "whoami")
    assert whoami.input_schema.get("properties", {}) == {}
    for tool in tools:
        properties = tool.input_schema.get("properties", {})
        assert "user_id" not in properties, tool.name


async def test_invalid_bearer_token_is_rejected(dev_server: LiveServer) -> None:
    async with httpx.AsyncClient() as client:
        response = await client.post(
            dev_server.mcp_url,
            json=MCP_INITIALIZE_BODY,
            headers={**MCP_HEADERS, "Authorization": "Bearer not-a-real-token"},
        )
    assert response.status_code == 401
    assert "Bearer" in response.headers["www-authenticate"]


async def test_refresh_token_issues_a_new_working_access_token(
    dev_server: LiveServer, oauth_tokens: OAuthTokens
) -> None:
    assert oauth_tokens.refresh_token is not None
    async with httpx.AsyncClient() as client:
        response = await client.post(
            oauth_tokens.token_endpoint,
            data={
                "grant_type": "refresh_token",
                "refresh_token": oauth_tokens.refresh_token,
                "client_id": oauth_tokens.client_id,
                "resource": oauth_tokens.resource,
            },
        )
    assert response.status_code == 200, response.text
    refreshed = response.json()
    assert refreshed["access_token"] != oauth_tokens.access_token
    whoami = await _whoami(dev_server, refreshed["access_token"])
    assert whoami["login"] == "dev-user"


async def test_identity_follows_the_configured_dev_user_not_hardcoded(
    dev_server: LiveServer,
    server_factory,
    dev_settings_factory,
) -> None:
    second_server = server_factory(
        dev_settings_factory(dev_user_subject="dev-user-2", dev_user_login="second")
    )
    first_tokens = perform_oauth_flow(dev_server.base_url)
    second_tokens = perform_oauth_flow(second_server.base_url)

    first = await _whoami(dev_server, first_tokens.access_token)
    second = await _whoami(second_server, second_tokens.access_token)

    assert first["user_id"] != second["user_id"]
    assert first["login"] == "dev-user"
    assert second["login"] == "second"


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        ({"Host": "evil.example"}, 421),
        ({"Origin": "https://evil.example"}, 403),
    ],
)
async def test_host_and_origin_protection_rejects_untrusted_headers(
    dev_server: LiveServer,
    headers: dict[str, str],
    expected_status: int,
) -> None:
    async with httpx.AsyncClient() as client:
        response = await client.get(f"{dev_server.base_url}/healthz", headers=headers)
    assert response.status_code == expected_status
