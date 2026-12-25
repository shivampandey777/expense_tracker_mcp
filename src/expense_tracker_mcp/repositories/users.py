"""User persistence. Provisioning is the only lookup not scoped to an existing user."""

from __future__ import annotations

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth.identity import UserIdentity
from ..db.models import User


async def get_or_create_user(session: AsyncSession, identity: UserIdentity) -> User:
    """Insert the user on first sign-in, or refresh their display login.

    A single INSERT ... ON CONFLICT statement makes concurrent first calls safe.
    """
    insert_statement = insert(User).values(
        provider=identity.provider,
        provider_subject=identity.subject,
        login=identity.login,
    )
    upsert_statement = insert_statement.on_conflict_do_update(
        constraint="uq_users_provider_subject",
        set_={
            "login": insert_statement.excluded.login,
            "updated_at": func.now(),
        },
    ).returning(User)
    result = await session.execute(upsert_statement)
    return result.scalar_one()
