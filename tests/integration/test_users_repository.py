from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from expense_tracker_mcp.auth.identity import UserIdentity
from expense_tracker_mcp.db.models import User
from expense_tracker_mcp.repositories.users import get_or_create_user


def _sqlalchemy_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        return url
    _, _, rest = url.partition("://")
    return f"postgresql+asyncpg://{rest}"


@pytest.fixture
async def session_factory(
    test_database_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(_sqlalchemy_url(test_database_url))
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    try:
        yield factory
    finally:
        await engine.dispose()


async def _count_users(factory: async_sessionmaker[AsyncSession]) -> int:
    async with factory() as session:
        result = await session.execute(select(func.count()).select_from(User))
        return int(result.scalar_one())


async def test_first_call_provisions_user_and_repeat_returns_same_row(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    identity = UserIdentity(provider="github", subject="12345", login="octocat")

    async with session_factory() as session, session.begin():
        first = await get_or_create_user(session, identity)
        first_id = first.id
        assert first.provider == "github"
        assert first.provider_subject == "12345"
        assert first.login == "octocat"
        assert first.created_at is not None

    renamed = UserIdentity(provider="github", subject="12345", login="octocat-new")
    async with session_factory() as session, session.begin():
        second = await get_or_create_user(session, renamed)

    assert second.id == first_id
    assert second.login == "octocat-new"
    assert await _count_users(session_factory) == 1


async def test_same_subject_on_different_providers_are_distinct_users(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    github_user = UserIdentity(provider="github", subject="42", login="same")
    dev_user = UserIdentity(provider="dev", subject="42", login="same")

    async with session_factory() as session, session.begin():
        first = await get_or_create_user(session, github_user)
        second = await get_or_create_user(session, dev_user)

    assert first.id != second.id
    assert await _count_users(session_factory) == 2


async def test_concurrent_first_calls_create_exactly_one_user(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    identity = UserIdentity(provider="github", subject="999", login="racer")

    async def provision() -> str:
        async with session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            return str(user.id)

    user_ids = await asyncio.gather(*(provision() for _ in range(5)))

    assert len(set(user_ids)) == 1
    assert await _count_users(session_factory) == 1
