"""Recurring-expense templates and idempotent monthly posting."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..db.models import RecurringExpense
from ..db.rls import enforce_user_scope
from ..domain.dates import (
    format_month,
    month_start,
    parse_month,
    today_in_timezone,
)
from ..domain.errors import NotFoundError, ValidationError
from ..domain.models import (
    ExpenseDraft,
    normalize_category,
    normalize_note,
    normalize_subcategory,
)
from ..domain.money import format_minor, normalize_currency, parse_amount_to_minor
from ..repositories.expenses import count_expenses, create_expense
from ..repositories.preferences import get_preferences
from ..repositories.recurring import (
    create_recurring,
    delete_recurring,
    list_recurring,
    mark_recurring_run,
)
from ..repositories.users import get_or_create_user

RECURRING_NAMESPACE = uuid.uuid5(
    uuid.NAMESPACE_URL, "https://expense-tracker-mcp/recurring"
)


class RecurringOut(BaseModel):
    id: str
    amount: str
    currency: str
    category: str
    subcategory: str | None = None
    note: str | None
    day_of_month: int
    active: bool
    last_run_month: str | None

    @classmethod
    def from_model(cls, recurring: RecurringExpense) -> RecurringOut:
        return cls(
            id=str(recurring.id),
            amount=format_minor(recurring.amount_minor, recurring.currency),
            currency=recurring.currency,
            category=recurring.category,
            subcategory=recurring.subcategory,
            note=recurring.note,
            day_of_month=recurring.day_of_month,
            active=recurring.active,
            last_run_month=(
                format_month(recurring.last_run_month)
                if recurring.last_run_month is not None
                else None
            ),
        )


class RecurringListOut(BaseModel):
    items: list[RecurringOut]


class DeleteRecurringOut(BaseModel):
    deleted: bool
    recurring_id: str


class RunRecurringItem(BaseModel):
    recurring_id: str
    expense_id: str
    occurred_on: date
    created: bool


class RunRecurringOut(BaseModel):
    month: str
    processed: int
    created: int
    skipped_existing: int
    deferred: int
    items: list[RunRecurringItem]


class RecurringService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        default_currency: str = "INR",
        max_expenses_per_user: int = 10000,
    ) -> None:
        self._session_factory = session_factory
        self._default_currency = normalize_currency(default_currency)
        self._max_expenses_per_user = max_expenses_per_user

    async def add_recurring(
        self,
        identity: UserIdentity,
        *,
        amount: Decimal,
        category: str,
        day_of_month: int,
        currency: str | None = None,
        note: str | None = None,
        subcategory: str | None = None,
    ) -> RecurringOut:
        if day_of_month < 1 or day_of_month > 28:
            raise ValidationError("day_of_month must be between 1 and 28")
        normalized_category = normalize_category(category)
        normalized_subcategory = normalize_subcategory(normalized_category, subcategory)
        normalized_note = normalize_note(note)

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            profile_currency = (
                preferences.default_currency
                if preferences is not None and preferences.default_currency
                else self._default_currency
            )
            effective_currency = normalize_currency(currency or profile_currency)
            amount_minor = parse_amount_to_minor(amount, effective_currency)
            recurring = await create_recurring(
                session,
                user.id,
                amount_minor=amount_minor,
                currency=effective_currency,
                category=normalized_category,
                subcategory=normalized_subcategory,
                note=normalized_note,
                day_of_month=day_of_month,
            )
            return RecurringOut.from_model(recurring)

    async def list_recurring(self, identity: UserIdentity) -> RecurringListOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            templates = await list_recurring(session, user.id)
            return RecurringListOut(
                items=[RecurringOut.from_model(item) for item in templates]
            )

    async def delete_recurring(
        self, identity: UserIdentity, *, recurring_id: uuid.UUID
    ) -> DeleteRecurringOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            deleted = await delete_recurring(session, user.id, recurring_id)
            if not deleted:
                raise NotFoundError("Recurring expense not found")
            return DeleteRecurringOut(deleted=True, recurring_id=str(recurring_id))

    async def run_due_recurring(
        self, identity: UserIdentity, *, month: str | None = None
    ) -> RunRecurringOut:
        requested_month: date | None = parse_month(month) if month is not None else None

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            today = today_in_timezone(timezone)
            current_month = month_start(today)
            target_month = requested_month or current_month
            if target_month > current_month:
                raise ValidationError(
                    "Cannot run recurring expenses for a future month"
                )

            templates = await list_recurring(session, user.id, active_only=True)
            items: list[RunRecurringItem] = []
            created_count = 0
            skipped_existing = 0
            deferred = 0

            for template in templates:
                if (
                    template.last_run_month is not None
                    and template.last_run_month >= target_month
                ):
                    continue
                due_date = target_month.replace(day=template.day_of_month)
                if target_month == current_month and due_date > today:
                    deferred += 1
                    continue
                if (
                    await count_expenses(session, user.id)
                    >= self._max_expenses_per_user
                ):
                    raise ValidationError(
                        "Expense limit reached for this account "
                        f"({self._max_expenses_per_user} expenses)."
                    )
                request_id = uuid.uuid5(
                    RECURRING_NAMESPACE,
                    f"recurring:{template.id}:{target_month.isoformat()}",
                )
                draft = ExpenseDraft(
                    amount_minor=template.amount_minor,
                    currency=template.currency,
                    category=template.category,
                    subcategory=template.subcategory,
                    note=template.note,
                    occurred_on=due_date,
                    client_request_id=request_id,
                )
                expense, created = await create_expense(session, user.id, draft)
                await mark_recurring_run(session, user.id, template.id, target_month)
                if created:
                    created_count += 1
                else:
                    skipped_existing += 1
                items.append(
                    RunRecurringItem(
                        recurring_id=str(template.id),
                        expense_id=str(expense.id),
                        occurred_on=due_date,
                        created=created,
                    )
                )

            return RunRecurringOut(
                month=format_month(target_month),
                processed=len(items),
                created=created_count,
                skipped_existing=skipped_existing,
                deferred=deferred,
                items=items,
            )
