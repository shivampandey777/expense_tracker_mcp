from __future__ import annotations

from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from expense_tracker_mcp.config import Settings

DB_URL = "postgresql://user:pass@db.example.com/expense?sslmode=require"


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "development",
        "auth_mode": "dev",
        "base_url": "http://127.0.0.1:8000",
        "database_url": DB_URL,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def github_overrides(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "environment": "production",
        "auth_mode": "github",
        "base_url": "https://expense-mcp.onrender.com",
        "github_client_id": "client-id",
        "github_client_secret": "client-secret",
        "jwt_signing_key": "j" * 48,
        "oauth_store_encryption_key": Fernet.generate_key().decode(),
    }
    values.update(overrides)
    return values


def test_dev_settings_are_valid_on_loopback() -> None:
    settings = make_settings()
    assert settings.auth_provider_name == "dev"
    assert settings.port == 8000


@pytest.mark.parametrize(
    "overrides",
    [
        {"environment": "production", "base_url": "https://example.onrender.com"},
        {"environment": "development", "base_url": "https://example.onrender.com"},
        {"environment": "test", "base_url": "http://0.0.0.0:8000"},
        {"environment": "development", "host": "0.0.0.0"},
        {"environment": "development", "host": "::"},
    ],
)
def test_dev_mode_is_rejected_outside_loopback_or_in_production(
    overrides: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError, match="AUTH_MODE=dev"):
        make_settings(**overrides)


def test_github_mode_requires_all_secrets() -> None:
    with pytest.raises(ValidationError) as exc_info:
        make_settings(environment="production", auth_mode="github")
    message = str(exc_info.value)
    for name in (
        "GITHUB_CLIENT_ID",
        "GITHUB_CLIENT_SECRET",
        "JWT_SIGNING_KEY",
        "OAUTH_STORE_ENCRYPTION_KEY",
    ):
        assert name in message


def test_github_mode_rejects_short_jwt_key() -> None:
    with pytest.raises(ValidationError, match="at least 32"):
        make_settings(**github_overrides(jwt_signing_key="too-short"))


def test_github_mode_rejects_invalid_fernet_key() -> None:
    with pytest.raises(ValidationError, match="Fernet key"):
        make_settings(**github_overrides(oauth_store_encryption_key="not-a-fernet-key"))


def test_github_mode_rejects_non_https_production_url() -> None:
    with pytest.raises(ValidationError, match="https://"):
        make_settings(**github_overrides(base_url="http://expense-mcp.onrender.com"))


def test_github_mode_accepts_valid_production_settings() -> None:
    settings = make_settings(**github_overrides())
    assert settings.auth_provider_name == "github"
    assert settings.github_scope_list == ["read:user"]
    assert settings.allowed_hosts == ["expense-mcp.onrender.com"]


def test_database_url_forms_are_derived_correctly() -> None:
    settings = make_settings(port=8765, base_url="http://127.0.0.1:8765/")
    assert settings.base_url == "http://127.0.0.1:8765"
    assert settings.sqlalchemy_database_url == (
        "postgresql+asyncpg://user:pass@db.example.com/expense?ssl=require"
    )
    assert settings.asyncpg_database_url == DB_URL

    already_asyncpg = make_settings(
        database_url="postgresql+asyncpg://user:pass@db.example.com/expense"
    )
    assert already_asyncpg.sqlalchemy_database_url.startswith("postgresql+asyncpg://")
    assert already_asyncpg.asyncpg_database_url.startswith("postgresql://")

    postgres_scheme = make_settings(database_url="postgres://u@h/db")
    assert postgres_scheme.sqlalchemy_database_url == "postgresql+asyncpg://u@h/db"
    assert postgres_scheme.asyncpg_database_url == "postgresql://u@h/db"


def test_database_url_scheme_is_validated() -> None:
    with pytest.raises(ValidationError, match="DATABASE_URL"):
        make_settings(database_url="mysql://user:pass@localhost/db")


def test_log_level_is_normalized_and_validated() -> None:
    assert make_settings(log_level="debug").log_level == "DEBUG"
    with pytest.raises(ValidationError, match="LOG_LEVEL"):
        make_settings(log_level="verbose")


def test_scopes_and_allowed_hosts_are_parsed() -> None:
    settings = make_settings(
        **github_overrides(
            github_scopes="read:user, user:email",
            extra_allowed_hosts="mcp.example.com, expense-mcp.onrender.com",
        )
    )
    assert settings.github_scope_list == ["read:user", "user:email"]
    assert settings.allowed_hosts == [
        "expense-mcp.onrender.com",
        "mcp.example.com",
    ]


def test_default_currency_defaults_to_inr_and_is_configurable() -> None:
    assert make_settings().default_currency == "INR"
    assert make_settings(default_currency="usd").default_currency == "USD"
    with pytest.raises(ValidationError, match="Unknown ISO 4217 currency code"):
        make_settings(default_currency="ZZZ")


def test_neon_query_params_are_translated_for_sqlalchemy_and_asyncpg() -> None:
    settings = make_settings(
        database_url=(
            "postgresql://user:pass@ep-test-pooler.aws.neon.tech/neondb"
            "?sslmode=require&channel_binding=require"
        )
    )
    assert "channel_binding" not in settings.sqlalchemy_database_url
    assert "channel_binding" not in settings.asyncpg_database_url
    # SQLAlchemy hands query params to asyncpg.connect() as kwargs: ssl= works.
    assert "ssl=require" in settings.sqlalchemy_database_url
    assert "sslmode=" not in settings.sqlalchemy_database_url
    # Direct asyncpg DSN keeps sslmode (accepted in DSNs).
    assert "sslmode=require" in settings.asyncpg_database_url
    assert "ssl=require" not in settings.asyncpg_database_url

    only_channel_binding = make_settings(
        database_url="postgresql://u@h/db?channel_binding=require"
    )
    assert "?" not in only_channel_binding.asyncpg_database_url
    assert "?" not in only_channel_binding.sqlalchemy_database_url

    explicit_ssl = make_settings(database_url="postgresql://u@h/db?ssl=require")
    assert "ssl=require" in explicit_ssl.sqlalchemy_database_url
    assert "ssl=require" in explicit_ssl.asyncpg_database_url


def test_env_local_overrides_env_file(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ENVIRONMENT=development\n"
        "AUTH_MODE=dev\n"
        "DATABASE_URL=postgresql://first@host-one/db\n"
        "DEFAULT_CURRENCY=INR\n",
        encoding="utf-8",
    )
    local_file = tmp_path / ".env.local"
    local_file.write_text(
        "DATABASE_URL=postgresql://second@host-two/db\nDEFAULT_CURRENCY=USD\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=(env_file, local_file))
    assert settings.auth_mode == "dev"
    assert settings.default_currency == "USD"
    assert "host-two" in settings.asyncpg_database_url
    assert "host-one" not in settings.asyncpg_database_url


def test_rate_limit_and_quota_defaults_and_validation() -> None:
    settings = make_settings()
    assert settings.rate_limit_ip_per_minute == 120
    assert settings.rate_limit_user_per_minute == 60
    assert settings.max_expenses_per_user == 10000
    assert settings.max_incomes_per_user == 10000
    assert settings.max_export_rows == 5000
    assert settings.trust_proxy_headers is False

    custom = make_settings(
        rate_limit_ip_per_minute=10,
        rate_limit_user_per_minute=5,
        max_expenses_per_user=50,
        max_incomes_per_user=40,
        max_export_rows=20,
        trust_proxy_headers=True,
    )
    assert custom.rate_limit_ip_per_minute == 10
    assert custom.max_incomes_per_user == 40
    assert custom.max_export_rows == 20

    for field in (
        "rate_limit_ip_per_minute",
        "rate_limit_user_per_minute",
        "max_expenses_per_user",
        "max_incomes_per_user",
        "max_export_rows",
    ):
        with pytest.raises(ValidationError, match="must be positive"):
            make_settings(**{field: 0})


def test_secrets_are_masked_in_representations() -> None:
    settings = make_settings(**github_overrides(github_client_secret="super-secret"))
    assert "super-secret" not in repr(settings)
    assert "super-secret" not in str(settings)


def test_frontend_url_validation_and_origins() -> None:
    settings = make_settings()
    assert settings.frontend_url is None
    assert "http://127.0.0.1:5173" in settings.frontend_origins
    assert "http://localhost:5173" in settings.frontend_origins

    configured = make_settings(
        frontend_url="https://expense-tracker-mcp-frontend.vercel.app/"
    )
    assert configured.frontend_url == "https://expense-tracker-mcp-frontend.vercel.app"
    assert (
        "https://expense-tracker-mcp-frontend.vercel.app" in configured.frontend_origins
    )

    for bad in (
        "ftp://example.com",
        "https://user:pass@example.com",
        "https://example.com/path?x=1",
    ):
        with pytest.raises(ValidationError, match="FRONTEND_URL"):
            make_settings(frontend_url=bad)
