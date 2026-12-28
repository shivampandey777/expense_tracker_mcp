"""Expense persistence. Every function requires a user_id and scopes queries to it."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Literal

from sqlalchemy import Date, and_, cast, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Expense
from ..domain.models import ExpenseCursor, ExpenseDraft

PeriodGrouping = Literal["day", "month"]


async def create_expense(
    session: AsyncSession,
    user_id: uuid.UUID,
    draft: ExpenseDraft,
) -> tuple[Expense, bool]:
    """Create an expense; replaying the same client_request_id returns the original.

    Returns ``(expense, created)``. The unique index is per user, so one user's
    request ID can never collide with or reveal another user's expense.
    """
    values = {
        "user_id": user_id,
        "amount_minor": draft.amount_minor,
        "currency": draft.currency,
        "category": draft.category,
        "subcategory": draft.subcategory,
        "note": draft.note,
        "occurred_on": draft.occurred_on,
        "client_request_id": draft.client_request_id,
    }
    if draft.client_request_id is not None:
        statement = (
            insert(Expense)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_expenses_user_client_request")
            .returning(Expense)
        )
        result = await session.execute(statement)
        created_expense = result.scalar_one_or_none()
        if created_expense is not None:
            return created_expense, True
        existing = await session.scalar(
            select(Expense).where(
                Expense.user_id == user_id,
                Expense.client_request_id == draft.client_request_id,
            )
        )
        if existing is None:
            raise RuntimeError("Idempotent expense insert conflicted without a row")
        return existing, False

    expense = Expense(**values)
    session.add(expense)
    await session.flush()
    return expense, True


async def get_expense(
    session: AsyncSession, user_id: uuid.UUID, expense_id: uuid.UUID
) -> Expense | None:
    return await session.scalar(
        select(Expense).where(
            Expense.user_id == user_id,
            Expense.id == expense_id,
        )
    )


async def list_expenses(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date | None,
    to_date: date | None,
    category: str | None,
    limit: int,
    cursor: ExpenseCursor | None,
    subcategory: str | None = None,
    query: str | None = None,
    currency: str | None = None,
) -> list[Expense]:
    """Return up to ``limit`` rows in stable (occurred_on DESC, id DESC) order."""
    statement = select(Expense).where(Expense.user_id == user_id)
    if from_date is not None:
        statement = statement.where(Expense.occurred_on >= from_date)
    if to_date is not None:
        statement = statement.where(Expense.occurred_on <= to_date)
    if category is not None:
        statement = statement.where(Expense.category == category)
    if subcategory is not None:
        statement = statement.where(Expense.subcategory == subcategory)
    if currency is not None:
        statement = statement.where(Expense.currency == currency)
    if query is not None:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                Expense.note.ilike(pattern, escape="\\"),
                Expense.category.ilike(pattern, escape="\\"),
                Expense.subcategory.ilike(pattern, escape="\\"),
            )
        )
    if cursor is not None:
        statement = statement.where(
            or_(
                Expense.occurred_on < cursor.occurred_on,
                and_(
                    Expense.occurred_on == cursor.occurred_on,
                    Expense.id < cursor.expense_id,
                ),
            )
        )
    statement = statement.order_by(Expense.occurred_on.desc(), Expense.id.desc()).limit(
        limit
    )
    result = await session.scalars(statement)
    return list(result.all())


async def delete_expense(
    session: AsyncSession, user_id: uuid.UUID, expense_id: uuid.UUID
) -> bool:
    statement = (
        delete(Expense)
        .where(Expense.user_id == user_id, Expense.id == expense_id)
        .returning(Expense.id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none() is not None


async def list_expense_currencies(
    session: AsyncSession, user_id: uuid.UUID
) -> list[str]:
    statement = (
        select(Expense.currency)
        .where(Expense.user_id == user_id)
        .distinct()
        .order_by(Expense.currency.asc())
    )
    result = await session.scalars(statement)
    return [str(currency) for currency in result.all()]


async def count_expenses(session: AsyncSession, user_id: uuid.UUID) -> int:
    statement = (
        select(func.count()).select_from(Expense).where(Expense.user_id == user_id)
    )
    return int(await session.scalar(statement) or 0)


async def delete_all_expenses(session: AsyncSession, user_id: uuid.UUID) -> int:
    statement = delete(Expense).where(Expense.user_id == user_id).returning(Expense.id)
    result = await session.execute(statement)
    return len(result.scalars().all())


async def aggregate_by_category(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date,
    to_date: date,
    category: str | None = None,
    subcategory: str | None = None,
) -> list[tuple[str, str, int, int]]:
    total = func.sum(Expense.amount_minor)
    conditions = [
        Expense.user_id == user_id,
        Expense.occurred_on >= from_date,
        Expense.occurred_on <= to_date,
    ]
    if category is not None:
        conditions.append(Expense.category == category)
    if subcategory is not None:
        conditions.append(Expense.subcategory == subcategory)
    statement = (
        select(Expense.category, Expense.currency, total, func.count(Expense.id))
        .where(*conditions)
        .group_by(Expense.category, Expense.currency)
        .order_by(Expense.currency.asc(), total.desc(), Expense.category.asc())
    )
    rows = (await session.execute(statement)).all()
    return [
        (str(category_name), str(currency), int(total_minor), int(count))
        for category_name, currency, total_minor, count in rows
    ]


async def aggregate_by_subcategory(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date,
    to_date: date,
    category: str | None = None,
    subcategory: str | None = None,
) -> list[tuple[str, str | None, str, int, int]]:
    total = func.sum(Expense.amount_minor)
    conditions = [
        Expense.user_id == user_id,
        Expense.occurred_on >= from_date,
        Expense.occurred_on <= to_date,
    ]
    if category is not None:
        conditions.append(Expense.category == category)
    if subcategory is not None:
        conditions.append(Expense.subcategory == subcategory)
    statement = (
        select(
            Expense.category,
            Expense.subcategory,
            Expense.currency,
            total,
            func.count(Expense.id),
        )
        .where(*conditions)
        .group_by(Expense.category, Expense.subcategory, Expense.currency)
        .order_by(
            Expense.currency.asc(),
            Expense.category.asc(),
            Expense.subcategory.asc().nulls_last(),
        )
    )
    rows = (await session.execute(statement)).all()
    return [
        (
            str(category_name),
            str(subcategory_name) if subcategory_name is not None else None,
            str(currency),
            int(total_minor),
            int(count),
        )
        for category_name, subcategory_name, currency, total_minor, count in rows
    ]


async def aggregate_by_period(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    from_date: date,
    to_date: date,
    group_by: PeriodGrouping,
    category: str | None = None,
    subcategory: str | None = None,
) -> list[tuple[date, str, int, int]]:
    period = (
        Expense.occurred_on
        if group_by == "day"
        else cast(func.date_trunc("month", Expense.occurred_on), Date)
    ).label("period")
    total = func.sum(Expense.amount_minor)
    conditions = [
        Expense.user_id == user_id,
        Expense.occurred_on >= from_date,
        Expense.occurred_on <= to_date,
    ]
    if category is not None:
        conditions.append(Expense.category == category)
    if subcategory is not None:
        conditions.append(Expense.subcategory == subcategory)
    statement = (
        select(period, Expense.currency, total, func.count(Expense.id))
        .where(*conditions)
        .group_by(period, Expense.currency)
        .order_by(period.asc(), Expense.currency.asc())
    )
    rows = (await session.execute(statement)).all()
    return [
        (row_period, str(currency), int(total_minor), int(count))
        for row_period, currency, total_minor, count in rows
    ]
