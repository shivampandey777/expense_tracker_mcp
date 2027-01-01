from __future__ import annotations

import re

from cryptography.fernet import Fernet
from starlette.testclient import TestClient

from conftest import MCP_HEADERS, MCP_INITIALIZE_BODY, ROOT
from expense_tracker_mcp.app import create_http_app
from expense_tracker_mcp.config import Settings

PUBLIC_BASE_URL = "https://expense-mcp.onrender.com"
CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"


def make_github_settings(test_database_url: str) -> Settings:
    return Settings(
        _env_file=None,
        environment="production",
        auth_mode="github",
        base_url=PUBLIC_BASE_URL,
        database_url=test_database_url,
        github_client_id="test-client-id",
        github_client_secret="test-client-secret",
        jwt_signing_key="j" * 48,
        oauth_store_encryption_key=Fernet.generate_key().decode(),
        stateless_http=True,
    )


def test_github_mode_serves_prm_as_metadata_and_dcr(
    test_database_url: str,
) -> None:
    settings = make_github_settings(test_database_url)
    app = create_http_app(settings)

    with TestClient(app, base_url=PUBLIC_BASE_URL) as client:
        challenge = client.post("/mcp", json=MCP_INITIALIZE_BODY, headers=MCP_HEADERS)
        assert challenge.status_code == 401
        header = challenge.headers["www-authenticate"]
        assert 'scope="read:user"' in header
        match = re.search(r'resource_metadata="([^"]+)"', header)
        assert match is not None
        assert match.group(1) == (
            f"{PUBLIC_BASE_URL}/.well-known/oauth-protected-resource/mcp"
        )

        prm = client.get(match.group(1))
        assert prm.status_code == 200
        assert prm.json()["resource"] == f"{PUBLIC_BASE_URL}/mcp"
        assert prm.json()["authorization_servers"] == [f"{PUBLIC_BASE_URL}/"]

        metadata = client.get("/.well-known/oauth-authorization-server")
        assert metadata.status_code == 200
        metadata_json = metadata.json()
        assert metadata_json["authorization_endpoint"].startswith(PUBLIC_BASE_URL)
        assert metadata_json["token_endpoint"].startswith(PUBLIC_BASE_URL)
        assert metadata_json["registration_endpoint"] == f"{PUBLIC_BASE_URL}/register"
        assert "S256" in metadata_json["code_challenge_methods_supported"]

        registration = client.post(
            "/register",
            json={
                "client_name": "Claude",
                "redirect_uris": [CLAUDE_CALLBACK],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert registration.status_code in (200, 201), registration.text
        assert registration.json()["client_id"]


def test_production_host_header_guard_rejects_unknown_host(
    test_database_url: str,
) -> None:
    settings = make_github_settings(test_database_url)
    app = create_http_app(settings)

    with TestClient(app, base_url=PUBLIC_BASE_URL) as client:
        rejected = client.get("/healthz", headers={"Host": "evil.example"})
    assert rejected.status_code == 421


def test_github_mode_healthz_checks_database(test_database_url: str) -> None:
    app = create_http_app(make_github_settings(test_database_url))
    with TestClient(app, base_url=PUBLIC_BASE_URL) as client:
        response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["request_id"] == response.headers["x-request-id"]


def test_github_provider_receives_dcr_registration_ttl(
    test_database_url: str,
) -> None:
    from fastmcp.server.auth.providers.github import GitHubProvider

    from expense_tracker_mcp.auth import build_auth_provider

    settings = make_github_settings(test_database_url)
    provider = build_auth_provider(settings)
    assert isinstance(provider, GitHubProvider)
    assert provider._client_registration_ttl_seconds == 2592000


def test_github_mode_serves_project_logo(test_database_url: str) -> None:
    from expense_tracker_mcp.branding import LOGO_SVG

    app = create_http_app(make_github_settings(test_database_url))
    with TestClient(app, base_url=PUBLIC_BASE_URL) as client:
        response = client.get("/logo.svg")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.text == LOGO_SVG
    assert (ROOT / "assets" / "logo.svg").read_text(encoding="utf-8") == LOGO_SVG


async def test_mcp_advertises_logo_icon(test_database_url: str) -> None:
    from expense_tracker_mcp.app import build_mcp

    mcp, engine = build_mcp(make_github_settings(test_database_url))
    try:
        assert mcp.icons is not None
        assert [(icon.src, icon.mime_type) for icon in mcp.icons] == [
            (f"{PUBLIC_BASE_URL}/logo.svg", "image/svg+xml")
        ]
    finally:
        await engine.dispose()
