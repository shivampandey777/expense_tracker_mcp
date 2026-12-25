"""Account and preference use cases."""

from __future__ import annotations

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..domain.dates import normalize_timezone
from ..domain.errors import ValidationError
from ..domain.money import normalize_currency
from ..repositories.preferences import get_preferences, save_preferences
from ..repositories.users import get_or_create_user


class AccountInfo(BaseModel):
    """Public account details returned by the whoami tool."""

    user_id: str
    provider: str
    login: str


class ProfileOut(BaseModel):
    """Per-user defaults. A null default_currency means the user must set one."""

    default_currency: str | None
    timezone: str


class AccountService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def whoami(self, identity: UserIdentity) -> AccountInfo:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            return AccountInfo(
                user_id=str(user.id),
                provider=user.provider,
                login=user.login,
            )

    async def get_profile(self, identity: UserIdentity) -> ProfileOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            preferences = await get_preferences(session, user.id)
            if preferences is None:
                return ProfileOut(default_currency=None, timezone="UTC")
            return ProfileOut(
                default_currency=preferences.default_currency,
                timezone=preferences.timezone,
            )

    async def set_preferences(
        self,
        identity: UserIdentity,
        *,
        default_currency: str | None = None,
        timezone: str | None = None,
    ) -> ProfileOut:
        if default_currency is None and timezone is None:
            raise ValidationError("Provide default_currency, timezone, or both")
        currency = (
            normalize_currency(default_currency)
            if default_currency is not None
            else None
        )
        tz = normalize_timezone(timezone) if timezone is not None else None

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            existing = await get_preferences(session, user.id)
            final_currency = (
                currency
                if currency is not None
                else (existing.default_currency if existing is not None else None)
            )
            final_timezone = (
                tz
                if tz is not None
                else (existing.timezone if existing is not None else "UTC")
            )
            preferences = await save_preferences(
                session,
                user.id,
                default_currency=final_currency,
                timezone=final_timezone,
            )
            return ProfileOut(
                default_currency=preferences.default_currency,
                timezone=preferences.timezone,
            )
