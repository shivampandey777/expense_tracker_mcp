"""Database-level tenant isolation tests, independent of repository WHERE clauses."""

from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from expense_tracker_mcp.auth.identity import UserIdentity
from expense_tracker_mcp.db.models import (
    Budget,
    Expense,
    Income,
    RecurringExpense,
    User,
    UserPreference,
)
from expense_tracker_mcp.db.rls import enforce_user_scope
from expense_tracker_mcp.repositories.users import get_or_create_user


async def _seed_two_users(
    factory: async_sessionmaker[AsyncSession],
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    async with factory() as session, session.begin():
        user_a = await get_or_create_user(
            session, UserIdentity(provider="github", subject="rls-a", login="alice")
        )
        user_b = await get_or_create_user(
            session, UserIdentity(provider="github", subject="rls-b", login="bob")
        )
        session.add_all(
            [
                UserPreference(
                    user_id=user_a.id, default_currency="INR", timezone="Asia/Kolkata"
                ),
                UserPreference(
                    user_id=user_b.id, default_currency="USD", timezone="UTC"
                ),
            ]
        )
        expense_a = Expense(
            user_id=user_a.id,
            amount_minor=1111,
            currency="INR",
            category="alice-secret",
            occurred_on=date(2026, 12, 25),
        )
        expense_b = Expense(
            user_id=user_b.id,
            amount_minor=2222,
            currency="USD",
            category="bob-own",
            occurred_on=date(2026, 12, 25),
        )
        session.add_all([expense_a, expense_b])
        await session.flush()
        return user_a.id, user_b.id, expense_a.id, expense_b.id


async def test_app_role_sees_only_its_own_rows_even_without_where_filters(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, user_b, expense_a, _expense_b = await _seed_two_users(db_session_factory)

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)

        # Deliberately unscoped raw SQL: RLS must still isolate the tenant.
        expenses = (
            await session.execute(text("SELECT user_id, category FROM expenses"))
        ).all()
        preferences = (
            await session.execute(text("SELECT user_id FROM user_preferences"))
        ).all()
        users = (await session.execute(text("SELECT id FROM users"))).all()

        assert [row.user_id for row in expenses] == [user_a]
        assert [row.user_id for row in preferences] == [user_a]
        assert [row.id for row in users] == [user_a]

    # Scoped to B, unscoped UPDATE/DELETE against A's id affect zero rows.
    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_b)
        updated = await session.execute(
            update(Expense).where(Expense.id == expense_a).values(amount_minor=1)
        )
        deleted = await session.execute(delete(Expense).where(Expense.id == expense_a))
        assert updated.rowcount == 0
        assert deleted.rowcount == 0

    # The real expense was not changed by the blocked update/delete.
    async with db_session_factory() as session:
        stored = await session.scalar(select(Expense).where(Expense.id == expense_a))
        assert stored is not None and stored.amount_minor == 1111


async def test_app_role_cannot_insert_or_update_rows_for_another_user(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, user_b, _expense_a, expense_b = await _seed_two_users(db_session_factory)

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session.begin_nested():
                await session.execute(
                    insert(Expense).values(
                        user_id=user_b,
                        amount_minor=999,
                        currency="USD",
                        category="forged",
                        occurred_on=date(2026, 12, 25),
                    )
                )

    # Reassigning one's own row to another user violates the WITH CHECK policy.
    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_b)
        with pytest.raises(DBAPIError, match="row-level security"):
            await session.execute(
                update(Expense).where(Expense.id == expense_b).values(user_id=user_a)
            )

    # A's attempt to update B's row is filtered out by the USING policy.
    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        result = await session.execute(
            update(Expense).where(Expense.id == expense_b).values(amount_minor=1)
        )
        assert result.rowcount == 0

    async with db_session_factory() as session:
        stored = await session.scalar(select(Expense).where(Expense.id == expense_b))
        assert stored is not None
        assert stored.amount_minor == 2222
        assert stored.user_id == user_b


async def test_no_user_context_means_no_rows_are_visible(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, _user_b, expense_a, _expense_b = await _seed_two_users(db_session_factory)

    async with db_session_factory() as session, session.begin():
        await session.execute(text("SET LOCAL ROLE expense_app"))
        assert (await session.execute(text("SELECT * FROM expenses"))).all() == []
        assert (
            await session.execute(text("SELECT * FROM user_preferences"))
        ).all() == []
        assert (await session.execute(text("SELECT * FROM users"))).all() == []

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        assert (
            await session.scalar(select(Expense).where(Expense.id == expense_a))
            is not None
        )


async def test_role_scope_resets_after_transaction_ends(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, user_b, _expense_a, _expense_b = await _seed_two_users(db_session_factory)

    async with db_session_factory() as session:
        async with session.begin():
            await enforce_user_scope(session, user_a)
        async with session.begin():
            # Next transaction starts back in owner context (RLS bypassed for
            # provisioning/migrations), then is scoped again explicitly.
            assert (
                await session.scalar(select(User).where(User.id == user_b)) is not None
            )


async def test_budgets_and_recurring_templates_follow_the_same_rls(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, user_b, _expense_a, _expense_b = await _seed_two_users(db_session_factory)
    async with db_session_factory() as session, session.begin():
        session.add_all(
            [
                Budget(
                    user_id=user_a,
                    category="food",
                    period_month=date(2026, 12, 1),
                    currency="INR",
                    amount_minor=10000,
                ),
                Budget(
                    user_id=user_b,
                    category="food",
                    period_month=date(2026, 12, 1),
                    currency="USD",
                    amount_minor=20000,
                ),
                RecurringExpense(
                    user_id=user_a,
                    amount_minor=5000,
                    currency="INR",
                    category="bills",
                    day_of_month=5,
                ),
                RecurringExpense(
                    user_id=user_b,
                    amount_minor=5000,
                    currency="USD",
                    category="bills",
                    day_of_month=5,
                ),
                Income(
                    user_id=user_a,
                    amount_minor=100000,
                    currency="INR",
                    category="salary",
                    occurred_on=date(2026, 12, 1),
                ),
                Income(
                    user_id=user_b,
                    amount_minor=200000,
                    currency="USD",
                    category="salary",
                    occurred_on=date(2026, 12, 1),
                ),
            ]
        )

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        budgets = (await session.execute(text("SELECT user_id FROM budgets"))).all()
        templates = (
            await session.execute(text("SELECT user_id FROM recurring_expenses"))
        ).all()
        incomes = (await session.execute(text("SELECT user_id FROM incomes"))).all()
        assert [row.user_id for row in budgets] == [user_a]
        assert [row.user_id for row in templates] == [user_a]
        assert [row.user_id for row in incomes] == [user_a]

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session.begin_nested():
                await session.execute(
                    insert(Budget).values(
                        user_id=user_b,
                        category="forged",
                        period_month=date(2026, 12, 1),
                        currency="USD",
                        amount_minor=1,
                    )
                )


async def test_incomes_follow_rls_for_reads_and_writes(
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    user_a, user_b, _expense_a, _expense_b = await _seed_two_users(db_session_factory)
    async with db_session_factory() as session, session.begin():
        session.add_all(
            [
                Income(
                    user_id=user_a,
                    amount_minor=1000,
                    currency="INR",
                    category="salary",
                    occurred_on=date(2026, 12, 25),
                ),
                Income(
                    user_id=user_b,
                    amount_minor=2000,
                    currency="USD",
                    category="gifts",
                    occurred_on=date(2026, 12, 25),
                ),
            ]
        )

    async with db_session_factory() as session, session.begin():
        await enforce_user_scope(session, user_a)
        rows = (await session.execute(text("SELECT user_id FROM incomes"))).all()
        assert [row.user_id for row in rows] == [user_a]
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session.begin_nested():
                await session.execute(
                    insert(Income).values(
                        user_id=user_b,
                        amount_minor=1,
                        currency="USD",
                        category="gifts",
                        occurred_on=date(2026, 12, 25),
                    )
                )
