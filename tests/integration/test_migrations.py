from __future__ import annotations

import asyncio

import asyncpg
from alembic import command
from alembic.config import Config

from conftest import ROOT, to_asyncpg_url, to_sqlalchemy_url


async def _table_exists(database_url: str, table_name: str) -> bool:
    connection = await asyncpg.connect(to_asyncpg_url(database_url))
    try:
        exists = await connection.fetchval(
            "SELECT to_regclass($1) IS NOT NULL", f"public.{table_name}"
        )
        return bool(exists)
    finally:
        await connection.close()


def test_users_migration_downgrades_cleanly_and_upgrades_again(
    test_database_url: str,
) -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", to_sqlalchemy_url(test_database_url))

    command.downgrade(config, "base")
    assert not asyncio.run(_table_exists(test_database_url, "users"))

    command.upgrade(config, "head")
    assert asyncio.run(_table_exists(test_database_url, "users"))
