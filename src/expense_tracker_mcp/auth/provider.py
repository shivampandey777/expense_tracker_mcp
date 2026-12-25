"""Build the auth provider for the configured mode."""

from __future__ import annotations

import logging

from cryptography.fernet import Fernet
from fastmcp.server.auth import AuthProvider
from fastmcp.server.auth.providers.github import GitHubProvider
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

from ..config import Settings
from .dev import LocalDevOAuthProvider

logger = logging.getLogger(__name__)


def build_auth_provider(settings: Settings) -> AuthProvider:
    """Return GitHub OAuth in production and the loopback dev provider locally."""
    if settings.auth_mode == "dev":
        logger.warning(
            "AUTH_MODE=dev: using auto-approved local OAuth as %s (loopback only)",
            settings.dev_user_login,
        )
        return LocalDevOAuthProvider(
            base_url=settings.base_url,
            user_subject=settings.dev_user_subject,
            user_login=settings.dev_user_login,
        )

    assert settings.github_client_id is not None
    assert settings.github_client_secret is not None
    assert settings.jwt_signing_key is not None
    assert settings.oauth_store_encryption_key is not None

    # OAuth client registrations, transient OAuth state, and upstream GitHub tokens
    # are persisted in Postgres and encrypted at rest with a key separate from the
    # JWT signing key.
    store = PostgreSQLStore(
        url=settings.asyncpg_database_url,
        table_name=settings.oauth_store_table,
        auto_create=True,
    )
    encrypted_store = FernetEncryptionWrapper(
        key_value=store,
        fernet=Fernet(
            settings.oauth_store_encryption_key.get_secret_value().encode("utf-8")
        ),
        raise_on_decryption_error=False,
    )

    return GitHubProvider(
        client_id=settings.github_client_id.get_secret_value(),
        client_secret=settings.github_client_secret.get_secret_value(),
        base_url=settings.base_url,
        required_scopes=settings.github_scope_list,
        client_storage=encrypted_store,
        jwt_signing_key=settings.jwt_signing_key.get_secret_value(),
        enable_cimd=True,
        client_registration_ttl_seconds=settings.oauth_client_registration_ttl_seconds,
        require_authorization_consent=True,
    )
