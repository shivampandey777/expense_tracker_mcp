"""Monthly category budget use cases."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..db.rls import enforce_user_scope
from ..domain.dates import (
    format_month,
    month_start,
    next_month_start,
    parse_month,
    today_in_timezone,
)
from ..domain.models import normalize_category
from ..domain.money import format_minor, normalize_currency, parse_amount_to_minor
from ..repositories.budgets import list_budgets, spent_for_budget, upsert_budget
from ..repositories.preferences import get_preferences
from ..repositories.users import get_or_create_user


class BudgetOut(BaseModel):
    category: str
    month: str
    currency: str
    limit: str


class BudgetStatusItem(BaseModel):
    category: str
    month: str
    currency: str
    limit: str
    spent: str
    remaining: str
    over_budget: bool


class BudgetStatusOut(BaseModel):
    month: str
    items: list[BudgetStatusItem]


class BudgetService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        default_currency: str = "INR",
    ) -> None:
        self._session_factory = session_factory
        self._default_currency = normalize_currency(default_currency)

    async def set_budget(
        self,
        identity: UserIdentity,
        *,
        category: str,
        amount: Decimal,
        month: str | None = None,
        currency: str | None = None,
    ) -> BudgetOut:
        normalized_category = normalize_category(category)
        requested_month = parse_month(month) if month is not None else None

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            effective_month = requested_month or month_start(
                today_in_timezone(timezone)
            )
            profile_currency = (
                preferences.default_currency
                if preferences is not None and preferences.default_currency
                else self._default_currency
            )
            effective_currency = normalize_currency(currency or profile_currency)
            amount_minor = parse_amount_to_minor(amount, effective_currency)
            budget = await upsert_budget(
                session,
                user.id,
                category=normalized_category,
                period_month=effective_month,
                currency=effective_currency,
                amount_minor=amount_minor,
            )
            return BudgetOut(
                category=budget.category,
                month=format_month(budget.period_month),
                currency=budget.currency,
                limit=format_minor(budget.amount_minor, budget.currency),
            )

    async def get_budget_status(
        self,
        identity: UserIdentity,
        *,
        month: str | None = None,
        category: str | None = None,
    ) -> BudgetStatusOut:
        requested_month: date | None = parse_month(month) if month is not None else None
        normalized_category = (
            normalize_category(category) if category is not None else None
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            effective_month = requested_month or month_start(
                today_in_timezone(timezone)
            )
            before_date = next_month_start(effective_month)
            budgets = await list_budgets(
                session,
                user.id,
                period_month=effective_month,
                category=normalized_category,
            )
            items: list[BudgetStatusItem] = []
            for budget in budgets:
                spent_minor = await spent_for_budget(
                    session,
                    user.id,
                    category=budget.category,
                    currency=budget.currency,
                    from_date=effective_month,
                    before_date=before_date,
                )
                remaining_minor = budget.amount_minor - spent_minor
                items.append(
                    BudgetStatusItem(
                        category=budget.category,
                        month=format_month(effective_month),
                        currency=budget.currency,
                        limit=format_minor(budget.amount_minor, budget.currency),
                        spent=format_minor(spent_minor, budget.currency),
                        remaining=format_minor(remaining_minor, budget.currency),
                        over_budget=spent_minor > budget.amount_minor,
                    )
                )
            return BudgetStatusOut(month=format_month(effective_month), items=items)
