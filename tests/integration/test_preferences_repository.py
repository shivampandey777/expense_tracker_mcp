from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from expense_tracker_mcp.auth.identity import UserIdentity
from expense_tracker_mcp.db.models import User
from expense_tracker_mcp.repositories.preferences import (
    get_preferences,
    save_preferences,
)
from expense_tracker_mcp.repositories.users import get_or_create_user


async def _make_user(factory: async_sessionmaker[AsyncSession], subject: str) -> User:
    async with factory() as session, session.begin():
        return await get_or_create_user(
            session,
            UserIdentity(provider="dev", subject=subject, login=subject),
        )


async def test_preferences_are_created_then_updated_per_user(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user = await _make_user(db_session_factory, "prefs-user-1")

    async with db_session_factory() as session:
        assert await get_preferences(session, user.id) is None

    async with db_session_factory() as session, session.begin():
        created = await save_preferences(
            session,
            user.id,
            default_currency="INR",
            timezone="Asia/Kolkata",
        )
        assert created.default_currency == "INR"
        assert created.timezone == "Asia/Kolkata"

    async with db_session_factory() as session, session.begin():
        updated = await save_preferences(
            session,
            user.id,
            default_currency="USD",
            timezone="America/New_York",
        )
        assert updated.user_id == user.id
        assert updated.default_currency == "USD"
        assert updated.timezone == "America/New_York"

    async with db_session_factory() as session:
        stored = await get_preferences(session, user.id)
        assert stored is not None
        assert stored.default_currency == "USD"
        assert stored.timezone == "America/New_York"


async def test_preferences_are_isolated_between_users(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first = await _make_user(db_session_factory, "prefs-user-a")
    second = await _make_user(db_session_factory, "prefs-user-b")

    async with db_session_factory() as session, session.begin():
        await save_preferences(
            session, first.id, default_currency="INR", timezone="Asia/Kolkata"
        )
        await save_preferences(
            session, second.id, default_currency="USD", timezone="America/New_York"
        )

    async with db_session_factory() as session:
        first_prefs = await get_preferences(session, first.id)
        second_prefs = await get_preferences(session, second.id)

    assert first_prefs is not None and second_prefs is not None
    assert first_prefs.default_currency == "INR"
    assert second_prefs.default_currency == "USD"
    assert first_prefs.user_id != second_prefs.user_id


async def test_null_default_currency_can_be_saved_with_timezone(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user = await _make_user(db_session_factory, "prefs-user-tz")
    async with db_session_factory() as session, session.begin():
        saved = await save_preferences(
            session, user.id, default_currency=None, timezone="Europe/London"
        )
    assert saved.default_currency is None
    assert saved.timezone == "Europe/London"


async def test_update_returns_new_values_even_when_row_was_loaded_in_same_session(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user = await _make_user(db_session_factory, "prefs-user-same-session")
    async with db_session_factory() as session, session.begin():
        await save_preferences(
            session, user.id, default_currency="INR", timezone="Asia/Kolkata"
        )
        loaded = await get_preferences(session, user.id)
        assert loaded is not None and loaded.default_currency == "INR"
        updated = await save_preferences(
            session, user.id, default_currency="USD", timezone="America/New_York"
        )
        assert updated.default_currency == "USD"
        assert updated.timezone == "America/New_York"
