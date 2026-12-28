"""Income persistence. Every function requires a user_id and scopes queries to it."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from sqlalchemy import Date, and_, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Income
from ..domain.models import ExpenseCursor, IncomeDraft

PeriodGrouping = Literal["day", "month"]


async def create_income(
    session: AsyncSession,
    user_id: uuid.UUID,
    draft: IncomeDraft,
) -> tuple[Income, bool]:
    """Create an income entry; replaying the same client_request_id is idempotent."""
    values = {
        "user_id": user_id,
        "amount_minor": draft.amount_minor,
        "currency": draft.currency,
        "category": draft.category,
        "note": draft.note,
        "occurred_on": draft.occurred_on,
        "client_request_id": draft.client_request_id,
    }
    if draft.client_request_id is not None:
        statement = (
            insert(Income)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_incomes_user_client_request")
            .returning(Income)
        )
        result = await session.execute(statement)
        created_income = result.scalar_one_or_none()
        if created_income is not None:
            return created_income, True
        existing = await session.scalar(
            select(Income).where(
                Income.user_id == user_id,
                Income.client_request_id == draft.client_request_id,
            )
        )
        if existing is None:
            raise RuntimeError("Idempotent income insert conflicted without a row")
        return existing, False

    income = Income(**values)
    session.add(income)
    await session.flush()
    return income, True


async def get_income(
    session: AsyncSession, user_id: uuid.UUID, income_id: uuid.UUID
) -> Income | None:
    return await session.scalar(
        select(Income).where(
            Income.user_id == user_id,
            Income.id == income_id,
        )
    )


async def list_incomes(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date | None,
    to_date: date | None,
    category: str | None,
    limit: int,
    cursor: ExpenseCursor | None,
    currency: str | None = None,
) -> list[Income]:
    """Return up to ``limit`` rows in stable (occurred_on DESC, id DESC) order."""
    statement = select(Income).where(Income.user_id == user_id)
    if from_date is not None:
        statement = statement.where(Income.occurred_on >= from_date)
    if to_date is not None:
        statement = statement.where(Income.occurred_on <= to_date)
    if category is not None:
        statement = statement.where(Income.category == category)
    if currency is not None:
        statement = statement.where(Income.currency == currency)
    if cursor is not None:
        statement = statement.where(
            or_(
                Income.occurred_on < cursor.occurred_on,
                and_(
                    Income.occurred_on == cursor.occurred_on,
                    Income.id < cursor.expense_id,
                ),
            )
        )
    statement = statement.order_by(Income.occurred_on.desc(), Income.id.desc()).limit(
        limit
    )
    result = await session.scalars(statement)
    return list(result.all())


async def delete_income(
    session: AsyncSession, user_id: uuid.UUID, income_id: uuid.UUID
) -> bool:
    statement = (
        delete(Income)
        .where(Income.user_id == user_id, Income.id == income_id)
        .returning(Income.id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def count_incomes(session: AsyncSession, user_id: uuid.UUID) -> int:
    statement = (
        select(func.count()).select_from(Income).where(Income.user_id == user_id)
    )
    return int(await session.scalar(statement) or 0)


async def delete_all_incomes(session: AsyncSession, user_id: uuid.UUID) -> int:
    statement = delete(Income).where(Income.user_id == user_id).returning(Income.id)
    result = await session.execute(statement)
    return len(result.scalars().all())


async def list_income_currencies(
    session: AsyncSession, user_id: uuid.UUID
) -> list[str]:
    statement = (
        select(Income.currency)
        .where(Income.user_id == user_id)
        .distinct()
        .order_by(Income.currency.asc())
    )
    result = await session.scalars(statement)
    return [str(currency) for currency in result.all()]


async def aggregate_income_by_category(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date,
    to_date: date,
    category: str | None = None,
) -> list[tuple[str, str, int, int]]:
    total = func.sum(Income.amount_minor)
    conditions = [
        Income.user_id == user_id,
        Income.occurred_on >= from_date,
        Income.occurred_on <= to_date,
    ]
    if category is not None:
        conditions.append(Income.category == category)
    statement = (
        select(Income.category, Income.currency, total, func.count(Income.id))
        .where(*conditions)
        .group_by(Income.category, Income.currency)
        .order_by(Income.currency.asc(), total.desc(), Income.category.asc())
    )
    rows = (await session.execute(statement)).all()
    return [
        (str(category_name), str(currency), int(total_minor), int(count))
        for category_name, currency, total_minor, count in rows
    ]


async def aggregate_income_by_period(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date,
    to_date: date,
    group_by: PeriodGrouping,
    category: str | None = None,
) -> list[tuple[date, str, int, int]]:
    period = (
        Income.occurred_on
        if group_by == "day"
        else cast(func.date_trunc("month", Income.occurred_on), Date)
    ).label("period")
    total = func.sum(Income.amount_minor)
    conditions = [
        Income.user_id == user_id,
        Income.occurred_on >= from_date,
        Income.occurred_on <= to_date,
    ]
    if category is not None:
        conditions.append(Income.category == category)
    statement = (
        select(period, Income.currency, total, func.count(Income.id))
        .where(*conditions)
        .group_by(period, Income.currency)
        .order_by(period.asc(), Income.currency.asc())
    )
    rows = (await session.execute(statement)).all()
    return [
        (row_period, str(currency), int(total_minor), int(count))
        for row_period, currency, total_minor, count in rows
    ]
