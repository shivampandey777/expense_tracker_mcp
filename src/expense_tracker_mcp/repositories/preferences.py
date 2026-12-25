"""User preference persistence. Every read/write is scoped to one user_id."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import UserPreference


async def get_preferences(
    session: AsyncSession, user_id: uuid.UUID
) -> UserPreference | None:
    statement = select(UserPreference).where(UserPreference.user_id == user_id)
    return await session.scalar(statement)


async def save_preferences(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    default_currency: str | None,
    timezone: str,
) -> UserPreference:
    insert_statement = insert(UserPreference).values(
        user_id=user_id,
        default_currency=default_currency,
        timezone=timezone,
    )
    upsert_statement = insert_statement.on_conflict_do_update(
        index_elements=[UserPreference.user_id],
        set_={
            "default_currency": insert_statement.excluded.default_currency,
            "timezone": insert_statement.excluded.timezone,
            "updated_at": func.now(),
        },
    ).returning(UserPreference)
    result = await session.execute(upsert_statement)
    preferences = result.scalar_one()
    # The caller may already have loaded this row in the same session; refresh so
    # the returned ORM object reflects the UPDATE rather than the stale identity map.
    await session.refresh(preferences)
    return preferences


async def delete_preferences(session: AsyncSession, user_id: uuid.UUID) -> bool:
    statement = (
        delete(UserPreference)
        .where(UserPreference.user_id == user_id)
        .returning(UserPreference.user_id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None
