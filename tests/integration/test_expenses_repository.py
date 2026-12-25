from __future__ import annotations

import asyncio
import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from expense_tracker_mcp.auth.identity import UserIdentity
from expense_tracker_mcp.db.models import Expense
from expense_tracker_mcp.domain.models import ExpenseCursor, ExpenseDraft
from expense_tracker_mcp.repositories.expenses import (
    aggregate_by_category,
    aggregate_by_period,
    create_expense,
    delete_expense,
    get_expense,
    list_expenses,
)
from expense_tracker_mcp.repositories.users import get_or_create_user


async def _make_user(
    factory: async_sessionmaker[AsyncSession], subject: str
) -> uuid.UUID:
    async with factory() as session, session.begin():
        user = await get_or_create_user(
            session,
            UserIdentity(provider="dev", subject=subject, login=subject),
        )
        return user.id


def _draft(
    *,
    amount_minor: int = 1000,
    currency: str = "INR",
    category: str = "food",
    occurred_on: date = date(2026, 12, 25),
    note: str | None = None,
    client_request_id: uuid.UUID | None = None,
) -> ExpenseDraft:
    return ExpenseDraft(
        amount_minor=amount_minor,
        currency=currency,
        category=category,
        note=note,
        occurred_on=occurred_on,
        client_request_id=client_request_id,
    )


async def _add(
    factory: async_sessionmaker[AsyncSession],
    user_id: uuid.UUID,
    **overrides: object,
) -> tuple[Expense, bool]:
    async with factory() as session, session.begin():
        return await create_expense(session, user_id, _draft(**overrides))


async def _count_for_user(
    factory: async_sessionmaker[AsyncSession], user_id: uuid.UUID
) -> int:
    async with factory() as session:
        count = await session.scalar(
            select(func.count()).select_from(Expense).where(Expense.user_id == user_id)
        )
        return int(count or 0)


async def test_client_request_id_makes_creates_idempotent_per_user(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    first_user = await _make_user(db_session_factory, "exp-user-a")
    second_user = await _make_user(db_session_factory, "exp-user-b")
    request_id = uuid.uuid4()

    created, is_new = await _add(
        db_session_factory, first_user, client_request_id=request_id
    )
    replayed, is_new_replay = await _add(
        db_session_factory, first_user, client_request_id=request_id
    )
    other_user_expense, is_new_other = await _add(
        db_session_factory, second_user, client_request_id=request_id
    )

    assert is_new is True
    assert is_new_replay is False
    assert replayed.id == created.id
    assert is_new_other is True
    assert other_user_expense.id != created.id
    assert await _count_for_user(db_session_factory, first_user) == 1
    assert await _count_for_user(db_session_factory, second_user) == 1


async def test_creates_without_request_id_are_never_deduplicated(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_id = await _make_user(db_session_factory, "exp-user-dup")
    first, _ = await _add(db_session_factory, user_id)
    second, _ = await _add(db_session_factory, user_id)
    assert first.id != second.id
    assert await _count_for_user(db_session_factory, user_id) == 2


async def test_concurrent_idempotent_creates_produce_one_row(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_id = await _make_user(db_session_factory, "exp-user-race")
    request_id = uuid.uuid4()

    async def add_once() -> tuple[uuid.UUID, bool]:
        expense, created = await _add(
            db_session_factory, user_id, client_request_id=request_id
        )
        return expense.id, created

    results = await asyncio.gather(*(add_once() for _ in range(5)))
    ids = {expense_id for expense_id, _ in results}
    assert len(ids) == 1
    assert sum(1 for _, created in results if created) == 1
    assert await _count_for_user(db_session_factory, user_id) == 1


async def test_list_is_user_scoped_ordered_and_cursor_paginated(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a = await _make_user(db_session_factory, "exp-list-a")
    user_b = await _make_user(db_session_factory, "exp-list-b")

    for day, category in [
        (date(2026, 12, 25), "food"),
        (date(2026, 12, 24), "transport"),
        (date(2026, 12, 24), "food"),
        (date(2026, 12, 20), "food"),
        (date(2026, 11, 30), "food"),
    ]:
        await _add(
            db_session_factory,
            user_a,
            occurred_on=day,
            category=category,
        )
    await _add(db_session_factory, user_b, occurred_on=date(2026, 12, 24))

    async with db_session_factory() as session:
        first_page = await list_expenses(
            session,
            user_a,
            from_date=None,
            to_date=None,
            category=None,
            limit=3,
            cursor=None,
        )
    assert len(first_page) == 3
    assert first_page[0].occurred_on == date(2026, 12, 25)

    collected: list[Expense] = []
    cursor = None
    for _ in range(5):
        async with db_session_factory() as session:
            page = await list_expenses(
                session,
                user_a,
                from_date=None,
                to_date=None,
                category=None,
                limit=2,
                cursor=cursor,
            )
        assert len(page) <= 2
        collected.extend(page)
        if len(page) < 2:
            break
        cursor = ExpenseCursor(page[-1].occurred_on, page[-1].id)

    assert len(collected) == 5
    assert len({item.id for item in collected}) == 5
    assert all(item.user_id == user_a for item in collected)
    ordered_keys = [(item.occurred_on, item.id) for item in collected]
    assert ordered_keys == sorted(ordered_keys, reverse=True)

    async with db_session_factory() as session:
        food_only = await list_expenses(
            session,
            user_a,
            from_date=None,
            to_date=None,
            category="food",
            limit=50,
            cursor=None,
        )
        ranged = await list_expenses(
            session,
            user_a,
            from_date=date(2026, 12, 21),
            to_date=date(2026, 12, 25),
            category=None,
            limit=50,
            cursor=None,
        )
        ranged_food = await list_expenses(
            session,
            user_a,
            from_date=date(2026, 12, 21),
            to_date=date(2026, 12, 25),
            category="food",
            limit=50,
            cursor=None,
        )
    assert len(food_only) == 4
    assert {item.user_id for item in food_only} == {user_a}
    assert len(ranged) == 3
    assert len(ranged_food) == 2


async def test_get_and_delete_are_owner_scoped(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    owner = await _make_user(db_session_factory, "exp-owner")
    intruder = await _make_user(db_session_factory, "exp-intruder")
    expense, _ = await _add(db_session_factory, owner)

    async with db_session_factory() as session:
        assert await get_expense(session, owner, expense.id) is not None
        assert await get_expense(session, intruder, expense.id) is None

    async with db_session_factory() as session, session.begin():
        assert await delete_expense(session, intruder, expense.id) is False
    assert await _count_for_user(db_session_factory, owner) == 1

    async with db_session_factory() as session, session.begin():
        assert await delete_expense(session, owner, expense.id) is True
        assert await delete_expense(session, owner, expense.id) is False
    assert await _count_for_user(db_session_factory, owner) == 0


async def test_aggregates_are_user_scoped_and_keep_currencies_separate(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a = await _make_user(db_session_factory, "exp-agg-a")
    user_b = await _make_user(db_session_factory, "exp-agg-b")

    rows = [
        (date(2026, 12, 24), "food", "INR", 10000),
        (date(2026, 12, 25), "food", "INR", 5000),
        (date(2026, 12, 25), "transport", "INR", 2500),
        (date(2026, 12, 25), "food", "USD", 1000),
        (date(2026, 11, 30), "food", "INR", 7000),
    ]
    for day, category, currency, amount_minor in rows:
        await _add(
            db_session_factory,
            user_a,
            occurred_on=day,
            category=category,
            currency=currency,
            amount_minor=amount_minor,
        )
    await _add(
        db_session_factory,
        user_b,
        occurred_on=date(2026, 12, 25),
        amount_minor=99999,
    )

    async with db_session_factory() as session:
        by_category = await aggregate_by_category(
            session,
            user_a,
            from_date=date(2026, 12, 1),
            to_date=date(2026, 12, 31),
        )
        by_day = await aggregate_by_period(
            session,
            user_a,
            from_date=date(2026, 12, 1),
            to_date=date(2026, 12, 31),
            group_by="day",
        )
        by_month = await aggregate_by_period(
            session,
            user_a,
            from_date=date(2026, 11, 1),
            to_date=date(2026, 12, 31),
            group_by="month",
        )

    assert by_category == [
        ("food", "INR", 15000, 2),
        ("transport", "INR", 2500, 1),
        ("food", "USD", 1000, 1),
    ]
    assert by_day == [
        (date(2026, 12, 24), "INR", 10000, 1),
        (date(2026, 12, 25), "INR", 7500, 2),
        (date(2026, 12, 25), "USD", 1000, 1),
    ]
    assert by_month == [
        (date(2026, 11, 1), "INR", 7000, 1),
        (date(2026, 12, 1), "INR", 17500, 3),
        (date(2026, 12, 1), "USD", 1000, 1),
    ]
