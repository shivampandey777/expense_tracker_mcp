from __future__ import annotations

import secrets

import asyncpg
from cryptography.fernet import Fernet
from key_value.aio.stores.postgresql import PostgreSQLStore
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper


def _asyncpg_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return "postgresql://" + url.removeprefix("postgresql+asyncpg://")
    return url


async def test_oauth_store_encrypts_values_and_survives_restart(
    test_database_url: str,
) -> None:
    table = f"test_oauth_kv_{secrets.token_hex(4)}"
    key = Fernet.generate_key()
    secret_value = {"access_token": "gho_super_secret_upstream_token"}
    url = _asyncpg_url(test_database_url)

    try:
        async with PostgreSQLStore(url=url, table_name=table) as store:
            encrypted = FernetEncryptionWrapper(key_value=store, fernet=Fernet(key))
            await encrypted.put("upstream", secret_value, collection="tokens")

        connection = await asyncpg.connect(url)
        try:
            raw = await connection.fetchval(f"SELECT value::text FROM {table}")
            assert raw is not None
            assert "gho_super_secret_upstream_token" not in raw
            assert "__encrypted_data__" in raw
        finally:
            await connection.close()

        # A new store instance simulates a process restart with the same key.
        async with PostgreSQLStore(url=url, table_name=table) as reopened:
            encrypted_again = FernetEncryptionWrapper(
                key_value=reopened, fernet=Fernet(key)
            )
            restored = await encrypted_again.get("upstream", collection="tokens")
            assert restored == secret_value
    finally:
        connection = await asyncpg.connect(url)
        try:
            await connection.execute(f"DROP TABLE IF EXISTS {table}")
        finally:
            await connection.close()


async def test_oauth_store_uses_separate_encryption_keys(
    test_database_url: str,
) -> None:
    table = f"test_oauth_kv_{secrets.token_hex(4)}"
    url = _asyncpg_url(test_database_url)
    secret_value = {"refresh_token": "secret-refresh-token"}

    try:
        async with PostgreSQLStore(url=url, table_name=table) as store:
            encrypted = FernetEncryptionWrapper(
                key_value=store, fernet=Fernet(Fernet.generate_key())
            )
            await encrypted.put("refresh", secret_value, collection="tokens")

        async with PostgreSQLStore(url=url, table_name=table) as reopened:
            wrong_key = FernetEncryptionWrapper(
                key_value=reopened,
                fernet=Fernet(Fernet.generate_key()),
                raise_on_decryption_error=False,
            )
            assert await wrong_key.get("refresh", collection="tokens") is None
    finally:
        connection = await asyncpg.connect(url)
        try:
            await connection.execute(f"DROP TABLE IF EXISTS {table}")
        finally:
            await connection.close()
