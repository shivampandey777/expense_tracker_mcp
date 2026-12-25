"""Recurring-expense template persistence, always scoped to one user_id."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import RecurringExpense


async def create_recurring(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    amount_minor: int,
    currency: str,
    category: str,
    note: str | None,
    day_of_month: int,
    subcategory: str | None = None,
) -> RecurringExpense:
    recurring = RecurringExpense(
        user_id=user_id,
        amount_minor=amount_minor,
        currency=currency,
        category=category,
        subcategory=subcategory,
        note=note,
        day_of_month=day_of_month,
    )
    session.add(recurring)
    await session.flush()
    return recurring


async def list_recurring(
    session: AsyncSession, user_id: uuid.UUID, *, active_only: bool = False
) -> list[RecurringExpense]:
    statement = select(RecurringExpense).where(RecurringExpense.user_id == user_id)
    if active_only:
        statement = statement.where(RecurringExpense.active.is_(True))
    statement = statement.order_by(
        RecurringExpense.day_of_month.asc(), RecurringExpense.created_at.asc()
    )
    result = await session.scalars(statement)
    return list(result.all())


async def delete_recurring(
    session: AsyncSession, user_id: uuid.UUID, recurring_id: uuid.UUID
) -> bool:
    statement = (
        delete(RecurringExpense)
        .where(
            RecurringExpense.user_id == user_id,
            RecurringExpense.id == recurring_id,
        )
        .returning(RecurringExpense.id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def mark_recurring_run(
    session: AsyncSession,
    user_id: uuid.UUID,
    recurring_id: uuid.UUID,
    period_month: date,
) -> None:
    statement = (
        update(RecurringExpense)
        .where(
            RecurringExpense.user_id == user_id,
            RecurringExpense.id == recurring_id,
        )
        .values(last_run_month=period_month, updated_at=func.now())
    )
    await session.execute(statement)
