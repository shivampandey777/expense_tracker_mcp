"""Account use cases."""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..repositories.users import get_or_create_user


class AccountInfo(BaseModel):
    """Public account details returned by the whoami tool."""

    user_id: str
    provider: str
    login: str


class AccountService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def whoami(self, identity: UserIdentity) -> AccountInfo:
        async with self._session_factory() as session:
            async with session.begin():
                user = await get_or_create_user(session, identity)
            return AccountInfo(
                user_id=str(user.id),
                provider=user.provider,
                login=user.login,
            )
