"""Shared test fixtures: real Postgres, migrations, and a live local MCP server."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import secrets
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import asyncpg
import httpx
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from expense_tracker_mcp.app import create_http_app
from expense_tracker_mcp.config import Settings

ROOT = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://expense:expense@127.0.0.1:5432/expense_tracker_test",
)
DEFAULT_REDIRECT_URI = "http://127.0.0.1:9999/callback"
MCP_INITIALIZE_BODY = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2026-07-28",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}
MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def to_sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return url
    _, _, rest = url.partition("://")
    return f"postgresql+asyncpg://{rest}"


def to_asyncpg_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url.removeprefix("postgresql+asyncpg://")
    if url.startswith("postgres://"):
        return "postgresql://" + url.removeprefix("postgres://")
    return url


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return TEST_DATABASE_URL


@pytest.fixture(scope="session", autouse=True)
def _migrated_test_database() -> Iterator[None]:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", to_sqlalchemy_url(TEST_DATABASE_URL))
    command.upgrade(config, "head")
    yield


async def _truncate_tables() -> None:
    connection = await asyncpg.connect(to_asyncpg_url(TEST_DATABASE_URL))
    try:
        await connection.execute("TRUNCATE TABLE users CASCADE")
        kv_table = await connection.fetchval(
            "SELECT to_regclass('public.oauth_kv_store') IS NOT NULL"
        )
        if kv_table:
            await connection.execute("TRUNCATE TABLE oauth_kv_store")
    finally:
        await connection.close()


@pytest.fixture(autouse=True)
def _clean_database(_migrated_test_database: None) -> Iterator[None]:
    asyncio.run(_truncate_tables())
    yield


@pytest.fixture
async def db_session_factory(
    test_database_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(to_sqlalchemy_url(test_database_url))
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@dataclass(frozen=True)
class LiveServer:
    base_url: str
    mcp_url: str
    settings: Settings


@pytest.fixture
def server_factory(
    _clean_database: None,
) -> Iterator[Callable[[Settings], LiveServer]]:
    started: list[tuple[uvicorn.Server, threading.Thread]] = []

    def start(settings: Settings) -> LiveServer:
        app = create_http_app(settings)
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=settings.port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(
            target=server.run, daemon=True, name=f"uvicorn-test-{settings.port}"
        )
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("local test server did not start")
            time.sleep(0.02)
        started.append((server, thread))
        return LiveServer(
            base_url=settings.base_url,
            mcp_url=f"{settings.base_url}/mcp",
            settings=settings,
        )

    yield start

    for server, thread in started:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def dev_settings_factory(
    test_database_url: str,
) -> Callable[..., Settings]:
    def make(**overrides: Any) -> Settings:
        port = overrides.pop("port", free_port())
        values: dict[str, Any] = {
            "environment": "test",
            "auth_mode": "dev",
            "host": "127.0.0.1",
            "port": port,
            "base_url": f"http://127.0.0.1:{port}",
            "database_url": test_database_url,
            "dev_user_subject": "dev-user-1",
            "dev_user_login": "dev-user",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    return make


@pytest.fixture
def dev_server(
    server_factory: Callable[[Settings], LiveServer],
    dev_settings_factory: Callable[..., Settings],
) -> LiveServer:
    return server_factory(dev_settings_factory())


@dataclass(frozen=True)
class OAuthTokens:
    access_token: str
    refresh_token: str | None
    client_id: str
    token_endpoint: str
    resource: str


def _extract_header_param(header: str, name: str) -> str:
    match = re.search(rf'{name}="([^"]+)"', header)
    if match is None:
        raise AssertionError(f"{name} missing from header: {header!r}")
    return match.group(1)


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def perform_oauth_flow(
    base_url: str,
    *,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    client_name: str = "pytest-client",
) -> OAuthTokens:
    """Run discovery -> DCR -> PKCE authorize -> token against a local server."""
    with httpx.Client(timeout=15, follow_redirects=False) as client:
        challenge_response = client.post(
            f"{base_url}/mcp",
            json=MCP_INITIALIZE_BODY,
            headers=MCP_HEADERS,
        )
        assert challenge_response.status_code == 401
        www_authenticate = challenge_response.headers["www-authenticate"]
        assert www_authenticate.startswith("Bearer ")
        resource_metadata_url = _extract_header_param(
            www_authenticate, "resource_metadata"
        )

        prm_response = client.get(resource_metadata_url)
        assert prm_response.status_code == 200
        prm = prm_response.json()
        resource = prm["resource"]
        assert resource == f"{base_url}/mcp"

        issuer = prm["authorization_servers"][0].rstrip("/")
        metadata_response = client.get(
            f"{issuer}/.well-known/oauth-authorization-server"
        )
        assert metadata_response.status_code == 200
        metadata = metadata_response.json()
        assert "S256" in metadata["code_challenge_methods_supported"]

        registration_response = client.post(
            metadata["registration_endpoint"],
            json={
                "client_name": client_name,
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert registration_response.status_code in (200, 201), (
            registration_response.text
        )
        client_id = registration_response.json()["client_id"]

        verifier, code_challenge = _pkce_pair()
        state = secrets.token_urlsafe(16)
        authorize_response = client.get(
            metadata["authorization_endpoint"],
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
                "resource": resource,
            },
        )
        assert authorize_response.status_code in (302, 303, 307), (
            authorize_response.status_code,
            authorize_response.text[:200],
        )
        callback = urlparse(authorize_response.headers["location"])
        callback_params = parse_qs(callback.query)
        assert callback_params["state"] == [state]
        code = callback_params["code"][0]

        token_response = client.post(
            metadata["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
                "resource": resource,
            },
        )
        assert token_response.status_code == 200, token_response.text
        token_data = token_response.json()
        return OAuthTokens(
            access_token=token_data["access_token"],
            refresh_token=token_data.get("refresh_token"),
            client_id=client_id,
            token_endpoint=metadata["token_endpoint"],
            resource=resource,
        )


@pytest.fixture
def oauth_tokens(dev_server: LiveServer) -> OAuthTokens:
    return perform_oauth_flow(dev_server.base_url)
