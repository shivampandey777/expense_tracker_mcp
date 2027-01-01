from __future__ import annotations

import base64
import hashlib
import time
from types import SimpleNamespace

import pytest

from expense_tracker_mcp.auth.identity import UserIdentity
from expense_tracker_mcp.web import routes


class FakeCodeStore:
    def __init__(self, model: object | None) -> None:
        self.model = model
        self.deleted: list[str] = []
        self.delete_result = True

    async def get(self, *, key: str) -> object | None:
        return self.model

    async def delete(self, *, key: str) -> bool:
        self.deleted.append(key)
        return self.delete_result


class FakeProvider:
    def __init__(self, store: FakeCodeStore | None) -> None:
        if store is not None:
            self._code_store = store


def _pkce(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _state(verifier: str = "verifier-123") -> dict[str, str]:
    return {
        "state": "state-1",
        "verifier": verifier,
        "redirect_uri": "https://expense-mcp.onrender.com/dashboard/callback",
        "client_id": "expense-tracker-dashboard-test",
    }


def _code_model(
    *,
    verifier: str = "verifier-123",
    expires_at: float | None = None,
    client_id: str = "expense-tracker-dashboard-test",
) -> SimpleNamespace:
    return SimpleNamespace(
        client_id=client_id,
        redirect_uri="https://expense-mcp.onrender.com/dashboard/callback",
        expires_at=expires_at if expires_at is not None else time.time() + 60,
        idp_tokens={"access_token": "github-token-value"},
        code_challenge=_pkce(verifier),
    )


async def test_fast_github_login_consumes_code_and_returns_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeCodeStore(_code_model())
    provider = FakeProvider(store)

    async def fake_identity(token: str, *, provider_name: str) -> UserIdentity:
        assert token == "github-token-value"
        assert provider_name == "github"
        return UserIdentity(provider=provider_name, subject="42", login="octocat")

    monkeypatch.setattr(routes, "_github_identity_from_access_token", fake_identity)
    identity = await routes._try_fast_github_login(
        provider,  # type: ignore[arg-type]
        code="code-1",
        login_state=_state(),
        provider_name="github",
    )
    assert identity == UserIdentity(provider="github", subject="42", login="octocat")
    assert store.deleted == ["code-1"]


async def test_fast_github_login_falls_back_without_proxy_store() -> None:
    assert (
        await routes._try_fast_github_login(
            FakeProvider(None),  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="dev",
        )
        is None
    )


async def test_fast_github_login_rejects_bad_pkce_and_expired_codes() -> None:
    provider = FakeProvider(FakeCodeStore(_code_model(verifier="other-verifier")))
    with pytest.raises(ValueError, match="PKCE"):
        await routes._try_fast_github_login(
            provider,  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="github",
        )
    assert provider._code_store.deleted == []

    expired = FakeProvider(FakeCodeStore(_code_model(expires_at=time.time() - 1)))
    with pytest.raises(ValueError, match="expired"):
        await routes._try_fast_github_login(
            expired,  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="github",
        )


async def test_fast_github_login_rejects_client_redirect_and_replay() -> None:
    wrong_client = FakeProvider(FakeCodeStore(_code_model(client_id="someone-else")))
    with pytest.raises(ValueError, match="client mismatch"):
        await routes._try_fast_github_login(
            wrong_client,  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="github",
        )

    replay_store = FakeCodeStore(_code_model())
    replay_store.delete_result = False
    replay = FakeProvider(replay_store)
    with pytest.raises(ValueError, match="already used"):
        await routes._try_fast_github_login(
            replay,  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="github",
        )

    missing = FakeProvider(FakeCodeStore(None))
    with pytest.raises(ValueError, match="expired"):
        await routes._try_fast_github_login(
            missing,  # type: ignore[arg-type]
            code="code-1",
            login_state=_state(),
            provider_name="github",
        )


async def test_github_identity_from_access_token_parses_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"id": 12345, "login": "octocat"}

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def get(self, url: str, headers: dict[str, str]) -> FakeResponse:
            assert url == "https://api.github.com/user"
            assert headers["Authorization"] == "Bearer tok"
            return FakeResponse()

    monkeypatch.setattr(routes.httpx, "AsyncClient", lambda **_: FakeClient())
    identity = await routes._github_identity_from_access_token(
        "tok", provider_name="github"
    )
    assert identity == UserIdentity(provider="github", subject="12345", login="octocat")


async def test_github_identity_retries_transient_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    class FakeResponse:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"id": 9, "login": "retried"}

    class FakeClient:
        async def __aenter__(self) -> FakeClient:
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        async def get(self, url: str, headers: dict[str, str]) -> FakeResponse:
            nonlocal calls
            calls += 1
            assert url == "https://api.github.com/user"
            if calls == 1:
                raise routes.httpx.ConnectError("temporary network failure")
            return FakeResponse()

    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(routes.httpx, "AsyncClient", lambda **_: FakeClient())
    monkeypatch.setattr(routes.asyncio, "sleep", no_sleep)
    identity = await routes._github_identity_from_access_token(
        "tok", provider_name="github"
    )
    assert calls == 2
    assert identity == UserIdentity(provider="github", subject="9", login="retried")
