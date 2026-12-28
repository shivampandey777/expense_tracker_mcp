"""Signed cookie sessions for the web dashboard (no server-side session store)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any

from ..auth.identity import UserIdentity
from ..config import Settings

SESSION_COOKIE = "et_session"
LOGIN_COOKIE = "et_login"
SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
LOGIN_TTL_SECONDS = 10 * 60


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(raw: str) -> bytes:
    padded = raw + "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


@dataclass(frozen=True, slots=True)
class WebSession:
    identity: UserIdentity
    csrf_token: str
    expires_at: int


class SessionManager:
    """Signs and verifies short-lived login state and dashboard session cookies."""

    def __init__(self, *, signing_key: bytes) -> None:
        self._key = signing_key

    @classmethod
    def from_settings(cls, settings: Settings) -> SessionManager:
        if settings.jwt_signing_key is not None:
            secret = settings.jwt_signing_key.get_secret_value()
            if secret:
                key = hmac.new(
                    secret.encode("utf-8"),
                    b"expense-tracker-web-session-v1",
                    hashlib.sha256,
                ).digest()
                return cls(signing_key=key)
        # Dev/test fallback: a random key valid for this process only.
        return cls(signing_key=secrets.token_bytes(32))

    def encode(self, payload: dict[str, Any]) -> str:
        body = _b64encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        signature = hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest()
        return f"{body}.{_b64encode(signature)}"

    def decode(self, token: str | None, *, max_age: int) -> dict[str, Any] | None:
        if not token or "." not in token:
            return None
        body, separator, signature = token.partition(".")
        if not separator or not body or not signature:
            return None
        expected = _b64encode(
            hmac.new(self._key, body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(expected, signature):
            return None
        try:
            data = json.loads(_b64decode(body))
        except (ValueError, UnicodeDecodeError, TypeError):
            return None
        if not isinstance(data, dict):
            return None
        issued_at = data.get("iat")
        if not isinstance(issued_at, int) or issued_at + max_age < int(time.time()):
            return None
        return data

    def create_session(self, identity: UserIdentity) -> tuple[WebSession, str]:
        now = int(time.time())
        expires_at = now + SESSION_TTL_SECONDS
        csrf_token = secrets.token_urlsafe(24)
        session = WebSession(
            identity=identity, csrf_token=csrf_token, expires_at=expires_at
        )
        token = self.encode(
            {
                "sub": identity.subject,
                "login": identity.login,
                "provider": identity.provider,
                "csrf": csrf_token,
                "iat": now,
                "exp": expires_at,
            }
        )
        return session, token

    def load_session(self, token: str | None, *, provider: str) -> WebSession | None:
        data = self.decode(token, max_age=SESSION_TTL_SECONDS)
        if data is None:
            return None
        subject = data.get("sub")
        login = data.get("login")
        stored_provider = data.get("provider")
        csrf = data.get("csrf")
        expires_at = data.get("exp")
        if (
            not isinstance(subject, str)
            or not subject
            or not isinstance(login, str)
            or not login
            or stored_provider != provider
            or not isinstance(csrf, str)
            or not csrf
            or not isinstance(expires_at, int)
        ):
            return None
        if expires_at < int(time.time()):
            return None
        return WebSession(
            identity=UserIdentity(
                provider=stored_provider, subject=subject, login=login
            ),
            csrf_token=csrf,
            expires_at=expires_at,
        )

    def create_login_state(
        self,
        *,
        state: str,
        verifier: str,
        redirect_uri: str,
        client_id: str,
        next_url: str | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "purpose": "login",
            "state": state,
            "verifier": verifier,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "iat": int(time.time()),
        }
        if next_url is not None:
            payload["next"] = next_url
        return self.encode(payload)

    def load_login_state(self, token: str | None) -> dict[str, str] | None:
        data = self.decode(token, max_age=LOGIN_TTL_SECONDS)
        if data is None or data.get("purpose") != "login":
            return None
        values: dict[str, str] = {}
        for key in ("state", "verifier", "redirect_uri", "client_id"):
            raw = data.get(key)
            if not isinstance(raw, str) or not raw:
                return None
            values[key] = raw
        next_url = data.get("next")
        if next_url is not None:
            if not isinstance(next_url, str) or not next_url:
                return None
            values["next"] = next_url
        return values
