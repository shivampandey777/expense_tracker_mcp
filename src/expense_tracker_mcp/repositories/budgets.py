"""Budget persistence. Every read/write is scoped to one user_id."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Budget, Expense


async def upsert_budget(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    category: str,
    period_month: date,
    currency: str,
    amount_minor: int,
) -> Budget:
    insert_statement = insert(Budget).values(
        user_id=user_id,
        category=category,
        period_month=period_month,
        currency=currency,
        amount_minor=amount_minor,
    )
    upsert_statement = insert_statement.on_conflict_do_update(
        constraint="uq_budgets_user_category_month",
        set_={
            "currency": insert_statement.excluded.currency,
            "amount_minor": insert_statement.excluded.amount_minor,
            "updated_at": func.now(),
        },
    ).returning(Budget)
    result = await session.execute(upsert_statement)
    budget = result.scalar_one()
    await session.refresh(budget)
    return budget


async def list_budgets(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    period_month: date,
    category: str | None = None,
) -> list[Budget]:
    statement = select(Budget).where(
        Budget.user_id == user_id,
        Budget.period_month == period_month,
    )
    if category is not None:
        statement = statement.where(Budget.category == category)
    statement = statement.order_by(Budget.category.asc())
    result = await session.scalars(statement)
    return list(result.all())


async def spent_for_budget(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    category: str,
    currency: str,
    from_date: date,
    before_date: date,
) -> int:
    statement = (
        select(func.coalesce(func.sum(Expense.amount_minor), 0))
        .select_from(Expense)
        .where(
            Expense.user_id == user_id,
            Expense.category == category,
            Expense.currency == currency,
            Expense.occurred_on >= from_date,
            Expense.occurred_on < before_date,
        )
    )
    return int(await session.scalar(statement) or 0)
