"""Environment-backed application settings, validated before startup."""

from __future__ import annotations

import ipaddress
import re
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

from cryptography.fernet import Fernet
from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .domain.money import normalize_currency

Environment = Literal["development", "test", "production"]
AuthMode = Literal["github", "dev"]

_ALLOWED_DB_SCHEMES = {"postgresql", "postgresql+asyncpg", "postgres"}
# libpq option emitted by some providers (e.g. Neon) that asyncpg rejects.
_UNSUPPORTED_ASYNCPG_QUERY_PARAMS = frozenset({"channel_binding"})


def _rebuild_url(url: str, query: list[tuple[str, str]]) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
    )


def _clean_asyncpg_url(url: str) -> str:
    """Drop unsupported libpq params for a plain asyncpg DSN (sslmode stays)."""
    parts = urlsplit(url)
    if not parts.query:
        return url
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key not in _UNSUPPORTED_ASYNCPG_QUERY_PARAMS
    ]
    return _rebuild_url(url, query)


def _clean_sqlalchemy_url(url: str) -> str:
    """Prepare a SQLAlchemy asyncpg URL: SQLAlchemy passes query params as kwargs.

    asyncpg's connect() accepts ``ssl`` but not ``sslmode`` or ``channel_binding``,
    so translate ``sslmode`` to ``ssl`` and drop ``channel_binding``.
    """
    parts = urlsplit(url)
    if not parts.query:
        return url
    params = parse_qsl(parts.query, keep_blank_values=True)
    has_sslmode = any(key == "sslmode" for key, _ in params)
    query: list[tuple[str, str]] = []
    for key, value in params:
        if key in _UNSUPPORTED_ASYNCPG_QUERY_PARAMS:
            continue
        if key == "sslmode":
            query.append(("ssl", value))
        elif key == "ssl" and has_sslmode:
            continue
        else:
            query.append((key, value))
    return _rebuild_url(url, query)


def _is_loopback_host(hostname: str | None) -> bool:
    if not hostname:
        return False
    host = hostname.rstrip(".").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseSettings):
    """All runtime configuration comes from environment variables (or a local .env)."""

    model_config = SettingsConfigDict(
        # .env.local is optional and overrides linked/production values in .env
        # for local development (both files are gitignored).
        env_file=(".env", ".env.local"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Expense Tracker MCP"
    environment: Environment = "development"
    auth_mode: AuthMode = "github"

    host: str = "127.0.0.1"
    port: int = 8000
    base_url: str = "http://127.0.0.1:8000"
    stateless_http: bool = False
    extra_allowed_hosts: str = ""
    # Deployment default until a user picks their own currency (INR for this app).
    default_currency: str = "INR"
    trust_proxy_headers: bool = False
    rate_limit_ip_per_minute: int = 120
    rate_limit_user_per_minute: int = 60
    max_expenses_per_user: int = 10000
    max_incomes_per_user: int = 10000
    max_export_rows: int = 5000
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    database_url: SecretStr

    # GitHub OAuth App (used when auth_mode == "github")
    github_client_id: SecretStr | None = None
    github_client_secret: SecretStr | None = None
    github_scopes: str = "read:user"
    jwt_signing_key: SecretStr | None = None
    oauth_store_encryption_key: SecretStr | None = None
    oauth_store_table: str = "oauth_kv_store"
    oauth_client_registration_ttl_seconds: int = 30 * 24 * 60 * 60

    # Optional separate React frontend origin (for example a Vercel deployment).
    # Also allowed for dashboard login "next" redirects and CORS API access.
    frontend_url: str | None = None

    # Local-only development OAuth identity (used when auth_mode == "dev")
    dev_user_subject: str = "dev-user-1"
    dev_user_login: str = "dev-user"

    @field_validator("log_level", mode="before")
    @classmethod
    def _validate_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().upper()
            if normalized in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
                return normalized
            raise ValueError(
                "LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL"
            )
        return value

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("BASE_URL must be an absolute http(s) URL with a hostname")
        if parsed.username or parsed.password:
            raise ValueError("BASE_URL must not contain credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("BASE_URL must not contain a query string or fragment")
        return value.strip().rstrip("/")

    @field_validator("frontend_url")
    @classmethod
    def _validate_frontend_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        parsed = urlparse(cleaned)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError(
                "FRONTEND_URL must be an absolute http(s) URL with a hostname"
            )
        if parsed.username or parsed.password:
            raise ValueError("FRONTEND_URL must not contain credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("FRONTEND_URL must not contain a query string or fragment")
        return cleaned.rstrip("/")

    @field_validator("default_currency")
    @classmethod
    def _validate_default_currency(cls, value: str) -> str:
        return normalize_currency(value)

    @field_validator(
        "rate_limit_ip_per_minute",
        "rate_limit_user_per_minute",
        "max_expenses_per_user",
        "max_incomes_per_user",
        "max_export_rows",
    )
    @classmethod
    def _validate_positive_limits(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Rate limits and quotas must be positive integers")
        return value

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value().strip()
        parsed = urlparse(raw)
        if parsed.scheme not in _ALLOWED_DB_SCHEMES or not parsed.hostname:
            raise ValueError(
                "DATABASE_URL must be a postgresql:// (or postgresql+asyncpg://) URL"
            )
        return SecretStr(raw)

    @field_validator("oauth_store_table")
    @classmethod
    def _validate_oauth_store_table(cls, value: str) -> str:
        table = value.strip()
        if (
            not table.replace("_", "").isalnum()
            or table[0].isdigit()
            or len(table) > 63
        ):
            raise ValueError("OAUTH_STORE_TABLE must be a valid Postgres identifier")
        return table

    @field_validator("port")
    @classmethod
    def _validate_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("PORT must be between 1 and 65535")
        return value

    @field_validator("dev_user_subject", "dev_user_login")
    @classmethod
    def _validate_dev_identity(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DEV_USER_SUBJECT and DEV_USER_LOGIN must not be blank")
        return cleaned

    @field_validator("oauth_client_registration_ttl_seconds")
    @classmethod
    def _validate_registration_ttl(cls, value: int) -> int:
        if value < 0:
            raise ValueError("OAUTH_CLIENT_REGISTRATION_TTL_SECONDS must be >= 0")
        return value

    @model_validator(mode="after")
    def _validate_auth_configuration(self) -> Settings:
        if self.auth_mode == "dev":
            if self.environment == "production":
                raise ValueError("AUTH_MODE=dev is not allowed in production")
            if not _is_loopback_host(urlparse(self.base_url).hostname):
                raise ValueError("AUTH_MODE=dev requires a loopback BASE_URL")
            if not _is_loopback_host(self.host):
                raise ValueError("AUTH_MODE=dev requires a loopback HOST")
            return self

        # auth_mode == "github"
        missing = [
            name
            for name, value in (
                ("GITHUB_CLIENT_ID", self.github_client_id),
                ("GITHUB_CLIENT_SECRET", self.github_client_secret),
                ("JWT_SIGNING_KEY", self.jwt_signing_key),
                ("OAUTH_STORE_ENCRYPTION_KEY", self.oauth_store_encryption_key),
            )
            if value is None or not value.get_secret_value().strip()
        ]
        if missing:
            raise ValueError("AUTH_MODE=github requires: " + ", ".join(missing))
        assert self.jwt_signing_key is not None
        assert self.oauth_store_encryption_key is not None
        if len(self.jwt_signing_key.get_secret_value()) < 32:
            raise ValueError("JWT_SIGNING_KEY must be at least 32 characters")
        try:
            Fernet(self.oauth_store_encryption_key.get_secret_value().encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise ValueError(
                "OAUTH_STORE_ENCRYPTION_KEY must be a valid Fernet key"
            ) from exc
        if not self.github_scope_list:
            raise ValueError("GITHUB_SCOPES must contain at least one scope")
        if self.environment == "production" and not self.base_url.startswith(
            "https://"
        ):
            raise ValueError("Production BASE_URL must use https://")
        return self

    @property
    def sqlalchemy_database_url(self) -> str:
        raw = self.database_url.get_secret_value()
        if not raw.startswith("postgresql+asyncpg://"):
            _, _, rest = raw.partition("://")
            raw = f"postgresql+asyncpg://{rest}"
        return _clean_sqlalchemy_url(raw)

    @property
    def asyncpg_database_url(self) -> str:
        raw = self.database_url.get_secret_value()
        if raw.startswith("postgresql+asyncpg://"):
            raw = "postgresql://" + raw.removeprefix("postgresql+asyncpg://")
        elif raw.startswith("postgres://"):
            raw = "postgresql://" + raw.removeprefix("postgres://")
        return _clean_asyncpg_url(raw)

    @property
    def github_scope_list(self) -> list[str]:
        return [
            scope for scope in re.split(r"[,\s]+", self.github_scopes.strip()) if scope
        ]

    @property
    def auth_provider_name(self) -> str:
        """Stable provider key stored next to the subject in the users table."""
        return "github" if self.auth_mode == "github" else "dev"

    def _origin(self, url: str) -> str:
        parsed = urlparse(url)
        scheme = (parsed.scheme or "http").lower()
        hostname = (parsed.hostname or "").lower()
        port = f":{parsed.port}" if parsed.port is not None else ""
        return f"{scheme}://{hostname}{port}"

    @property
    def frontend_origins(self) -> list[str]:
        """Origins allowed for frontend login redirects and CORS API calls."""
        origins = [self._origin(self.base_url)]
        if self.frontend_url:
            origins.append(self._origin(self.frontend_url))
        if self.auth_mode == "dev":
            origins.extend(["http://localhost:5173", "http://127.0.0.1:5173"])
        return list(dict.fromkeys(origins))

    @property
    def allowed_hosts(self) -> list[str]:
        hostname = urlparse(self.base_url).hostname
        hosts = [hostname] if hostname else []
        hosts.extend(
            host.strip() for host in self.extra_allowed_hosts.split(",") if host.strip()
        )
        return list(dict.fromkeys(hosts))
