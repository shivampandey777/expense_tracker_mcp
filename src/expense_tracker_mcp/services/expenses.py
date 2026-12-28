"""Expense use cases: validation, ownership scoping, summaries, pagination."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..db.models import Expense
from ..db.rls import enforce_user_scope
from ..domain.dates import (
    MAX_SUMMARY_RANGE_DAYS,
    format_month,
    month_start,
    next_month_start,
    shift_month,
    today_in_timezone,
    validate_date_range,
    validate_occurred_on,
)
from ..domain.errors import NotFoundError, ValidationError
from ..domain.models import (
    ExpenseCursor,
    ExpenseDraft,
    decode_cursor,
    encode_cursor,
    normalize_category,
    normalize_note,
    normalize_subcategory,
    sanitize_csv_cell,
)
from ..domain.money import format_minor, normalize_currency, parse_amount_to_minor
from ..repositories.expenses import (
    aggregate_by_category,
    aggregate_by_period,
    aggregate_by_subcategory,
    count_expenses,
    create_expense,
    delete_all_expenses,
    delete_expense,
    get_expense,
    list_expenses,
)
from ..repositories.incomes import delete_all_incomes
from ..repositories.preferences import delete_preferences, get_preferences
from ..repositories.users import get_or_create_user

GroupBy = Literal["category", "subcategory", "day", "month"]
MAX_SEARCH_QUERY_LENGTH = 100
MAX_TREND_MONTHS = 24
ExportFormat = Literal["json", "csv"]
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


def _normalize_filters(
    category: str | None, subcategory: str | None
) -> tuple[str | None, str | None]:
    normalized_category = normalize_category(category) if category is not None else None
    if subcategory is None:
        return normalized_category, None
    if normalized_category is None:
        raise ValidationError("category is required when subcategory is provided")
    return normalized_category, normalize_subcategory(normalized_category, subcategory)


class ExpenseOut(BaseModel):
    id: str
    amount: str
    currency: str
    category: str
    subcategory: str | None = None
    note: str | None
    occurred_on: date

    @classmethod
    def from_expense(cls, expense: Expense) -> ExpenseOut:
        return cls(
            id=str(expense.id),
            amount=format_minor(expense.amount_minor, expense.currency),
            currency=expense.currency,
            category=expense.category,
            subcategory=expense.subcategory,
            note=expense.note,
            occurred_on=expense.occurred_on,
        )


class ExpenseListOut(BaseModel):
    items: list[ExpenseOut]
    next_cursor: str | None


class SpendingBucketOut(BaseModel):
    key: str
    currency: str
    total: str
    count: int


class SpendingSummaryOut(BaseModel):
    from_date: date
    to_date: date
    group_by: GroupBy
    buckets: list[SpendingBucketOut]
    totals_by_currency: dict[str, str]


class DeleteExpenseOut(BaseModel):
    deleted: bool
    expense_id: str


class ExportExpensesOut(BaseModel):
    format: ExportFormat
    count: int
    filename: str
    content: str


class DeleteAllOut(BaseModel):
    deleted_expenses: int
    deleted_incomes: int = 0
    deleted_profile: bool


class MonthlyTrendBucketOut(BaseModel):
    month: str
    currency: str
    total: str
    count: int


class MonthlyTrendsOut(BaseModel):
    months: int
    from_month: str
    to_month: str
    buckets: list[MonthlyTrendBucketOut]
    totals_by_currency: dict[str, str]


class ExpenseService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        default_currency: str = "INR",
        max_expenses_per_user: int = 10000,
        max_export_rows: int = 5000,
    ) -> None:
        self._session_factory = session_factory
        self._default_currency = normalize_currency(default_currency)
        if max_expenses_per_user < 1 or max_export_rows < 1:
            raise ValueError("Quota limits must be positive")
        self._max_expenses_per_user = max_expenses_per_user
        self._max_export_rows = max_export_rows

    async def add_expense(
        self,
        identity: UserIdentity,
        *,
        amount: Decimal,
        category: str,
        currency: str | None = None,
        occurred_on: date | None = None,
        note: str | None = None,
        client_request_id: uuid.UUID | None = None,
        subcategory: str | None = None,
    ) -> ExpenseOut:
        normalized_category = normalize_category(category)
        normalized_subcategory = normalize_subcategory(normalized_category, subcategory)
        normalized_note = normalize_note(note)

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            if await count_expenses(session, user.id) >= self._max_expenses_per_user:
                raise ValidationError(
                    "Expense limit reached for this account "
                    f"({self._max_expenses_per_user} expenses). Delete old expenses "
                    "or export and clear your data before adding more."
                )
            preferences = await get_preferences(session, user.id)
            profile_currency = (
                preferences.default_currency
                if preferences is not None and preferences.default_currency
                else self._default_currency
            )
            effective_currency = currency or profile_currency
            normalized_currency = normalize_currency(effective_currency)
            amount_minor = parse_amount_to_minor(amount, normalized_currency)

            if occurred_on is None:
                timezone = preferences.timezone if preferences is not None else "UTC"
                occurred_on = today_in_timezone(timezone)
            else:
                validate_occurred_on(occurred_on)

            draft = ExpenseDraft(
                amount_minor=amount_minor,
                currency=normalized_currency,
                category=normalized_category,
                note=normalized_note,
                occurred_on=occurred_on,
                client_request_id=client_request_id,
                subcategory=normalized_subcategory,
            )
            expense, _created = await create_expense(session, user.id, draft)
            return ExpenseOut.from_expense(expense)

    async def list_expenses(
        self,
        identity: UserIdentity,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        category: str | None = None,
        subcategory: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
        query: str | None = None,
    ) -> ExpenseListOut:
        if limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if from_date is not None and to_date is not None:
            validate_date_range(from_date, to_date)
        normalized_category, normalized_subcategory = _normalize_filters(
            category, subcategory
        )
        normalized_query: str | None = None
        if query is not None:
            normalized_query = " ".join(query.split())
            if not normalized_query:
                raise ValidationError("Search query must not be empty")
            if len(normalized_query) > MAX_SEARCH_QUERY_LENGTH:
                raise ValidationError(
                    f"Search query must be at most {MAX_SEARCH_QUERY_LENGTH} characters"
                )
        parsed_cursor = decode_cursor(cursor) if cursor is not None else None

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            rows = await list_expenses(
                session,
                user.id,
                from_date=from_date,
                to_date=to_date,
                category=normalized_category,
                subcategory=normalized_subcategory,
                limit=limit + 1,
                cursor=parsed_cursor,
                query=normalized_query,
            )
            has_more = len(rows) > limit
            page = rows[:limit]
            next_cursor = (
                encode_cursor(ExpenseCursor(page[-1].occurred_on, page[-1].id))
                if has_more and page
                else None
            )
            return ExpenseListOut(
                items=[ExpenseOut.from_expense(expense) for expense in page],
                next_cursor=next_cursor,
            )

    async def search_expenses(
        self,
        identity: UserIdentity,
        *,
        query: str,
        from_date: date | None = None,
        to_date: date | None = None,
        category: str | None = None,
        subcategory: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> ExpenseListOut:
        return await self.list_expenses(
            identity,
            from_date=from_date,
            to_date=to_date,
            category=category,
            subcategory=subcategory,
            limit=limit,
            cursor=cursor,
            query=query,
        )

    async def get_spending_summary(
        self,
        identity: UserIdentity,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        group_by: GroupBy = "category",
        category: str | None = None,
        subcategory: str | None = None,
    ) -> SpendingSummaryOut:
        if group_by not in ("category", "subcategory", "day", "month"):
            raise ValidationError(
                "group_by must be one of: category, subcategory, day, month"
            )
        normalized_category, normalized_subcategory = _normalize_filters(
            category, subcategory
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            today = today_in_timezone(timezone)

            effective_to = to_date if to_date is not None else today
            effective_from = (
                from_date if from_date is not None else month_start(effective_to)
            )
            validate_date_range(effective_from, effective_to)
            span_days = (effective_to - effective_from).days
            if span_days > MAX_SUMMARY_RANGE_DAYS:
                raise ValidationError(
                    f"Summary range must be at most {MAX_SUMMARY_RANGE_DAYS} days"
                )

            totals_minor: dict[str, int] = {}
            buckets: list[SpendingBucketOut] = []

            if group_by == "category":
                category_rows = await aggregate_by_category(
                    session,
                    user.id,
                    from_date=effective_from,
                    to_date=effective_to,
                    category=normalized_category,
                    subcategory=normalized_subcategory,
                )
                for key, currency, total_minor, count in category_rows:
                    totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
                    buckets.append(
                        SpendingBucketOut(
                            key=key,
                            currency=currency,
                            total=format_minor(total_minor, currency),
                            count=count,
                        )
                    )
            elif group_by == "subcategory":
                subcategory_rows = await aggregate_by_subcategory(
                    session,
                    user.id,
                    from_date=effective_from,
                    to_date=effective_to,
                    category=normalized_category,
                    subcategory=normalized_subcategory,
                )
                for (
                    category_name,
                    subcategory_name,
                    currency,
                    total_minor,
                    count,
                ) in subcategory_rows:
                    totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
                    bucket_key = (
                        f"{category_name} / {subcategory_name or 'unspecified'}"
                    )
                    buckets.append(
                        SpendingBucketOut(
                            key=bucket_key,
                            currency=currency,
                            total=format_minor(total_minor, currency),
                            count=count,
                        )
                    )
            else:
                period_rows = await aggregate_by_period(
                    session,
                    user.id,
                    from_date=effective_from,
                    to_date=effective_to,
                    group_by=group_by,
                    category=normalized_category,
                    subcategory=normalized_subcategory,
                )
                for period, currency, total_minor, count in period_rows:
                    totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
                    key = (
                        period.isoformat()
                        if group_by == "day"
                        else format_month(period)
                    )
                    buckets.append(
                        SpendingBucketOut(
                            key=key,
                            currency=currency,
                            total=format_minor(total_minor, currency),
                            count=count,
                        )
                    )

            return SpendingSummaryOut(
                from_date=effective_from,
                to_date=effective_to,
                group_by=group_by,
                buckets=buckets,
                totals_by_currency={
                    currency: format_minor(total_minor, currency)
                    for currency, total_minor in sorted(totals_minor.items())
                },
            )

    async def get_monthly_trends(
        self,
        identity: UserIdentity,
        *,
        months: int = 6,
        category: str | None = None,
        subcategory: str | None = None,
    ) -> MonthlyTrendsOut:
        if months < 1 or months > MAX_TREND_MONTHS:
            raise ValidationError(f"months must be between 1 and {MAX_TREND_MONTHS}")
        normalized_category, normalized_subcategory = _normalize_filters(
            category, subcategory
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            current_month = month_start(today_in_timezone(timezone))
            start_month = shift_month(current_month, -(months - 1))
            end_date = next_month_start(current_month) - timedelta(days=1)
            month_keys = [
                format_month(shift_month(start_month, offset))
                for offset in range(months)
            ]
            rows = await aggregate_by_period(
                session,
                user.id,
                from_date=start_month,
                to_date=end_date,
                group_by="month",
                category=normalized_category,
                subcategory=normalized_subcategory,
            )

        totals_minor: dict[str, int] = {}
        by_month_currency: dict[tuple[str, str], tuple[int, int]] = {}
        for period, currency, total_minor, count in rows:
            month_key = format_month(period)
            totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
            by_month_currency[(month_key, currency)] = (total_minor, count)

        currencies = sorted(totals_minor)
        buckets = [
            MonthlyTrendBucketOut(
                month=month_key,
                currency=currency,
                total=format_minor(
                    by_month_currency.get((month_key, currency), (0, 0))[0], currency
                ),
                count=by_month_currency.get((month_key, currency), (0, 0))[1],
            )
            for month_key in month_keys
            for currency in currencies
        ]
        return MonthlyTrendsOut(
            months=months,
            from_month=month_keys[0],
            to_month=month_keys[-1],
            buckets=buckets,
            totals_by_currency={
                currency: format_minor(total_minor, currency)
                for currency, total_minor in sorted(totals_minor.items())
            },
        )

    async def update_expense(
        self,
        identity: UserIdentity,
        *,
        expense_id: uuid.UUID,
        amount: Decimal | None = None,
        currency: str | None = None,
        category: str | None = None,
        subcategory: str | None = None,
        occurred_on: date | None = None,
        note: str | None = None,
    ) -> ExpenseOut:
        if (
            amount is None
            and currency is None
            and category is None
            and subcategory is None
            and occurred_on is None
            and note is None
        ):
            raise ValidationError(
                "Provide at least one field to update: amount, currency, "
                "category, subcategory, occurred_on, or note"
            )

        normalized_category = (
            normalize_category(category) if category is not None else None
        )
        normalized_note = normalize_note(note) if note is not None else None
        validated_date = (
            validate_occurred_on(occurred_on) if occurred_on is not None else None
        )
        requested_currency = (
            normalize_currency(currency) if currency is not None else None
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            expense = await get_expense(session, user.id, expense_id)
            if expense is None:
                raise NotFoundError("Expense not found")

            final_currency = (
                requested_currency
                if requested_currency is not None
                else expense.currency
            )
            if (
                requested_currency is not None
                and requested_currency != expense.currency
                and amount is None
            ):
                raise ValidationError(
                    "Changing currency requires amount to be provided as well; "
                    "amounts are not converted automatically"
                )

            if amount is not None:
                final_amount_minor = parse_amount_to_minor(amount, final_currency)
            else:
                final_amount_minor = expense.amount_minor

            final_category = (
                normalized_category
                if normalized_category is not None
                else expense.category
            )
            if subcategory is not None:
                final_subcategory = normalize_subcategory(final_category, subcategory)
            elif (
                normalized_category is not None
                and normalized_category != expense.category
            ):
                # A subcategory belongs to its category; clear it on category change
                # unless a new subcategory was provided explicitly.
                final_subcategory = None
            else:
                final_subcategory = expense.subcategory

            expense.amount_minor = final_amount_minor
            expense.currency = final_currency
            expense.category = final_category
            expense.subcategory = final_subcategory
            if validated_date is not None:
                expense.occurred_on = validated_date
            if note is not None:
                expense.note = normalized_note

            await session.flush()
            await session.refresh(expense)
            return ExpenseOut.from_expense(expense)

    async def delete_expense(
        self, identity: UserIdentity, *, expense_id: uuid.UUID
    ) -> DeleteExpenseOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            deleted = await delete_expense(session, user.id, expense_id)
            if not deleted:
                raise NotFoundError("Expense not found")
            return DeleteExpenseOut(deleted=True, expense_id=str(expense_id))

    async def export_expenses(
        self,
        identity: UserIdentity,
        *,
        format: ExportFormat = "json",
        from_date: date | None = None,
        to_date: date | None = None,
        category: str | None = None,
        subcategory: str | None = None,
    ) -> ExportExpensesOut:
        if format not in ("json", "csv"):
            raise ValidationError("format must be 'json' or 'csv'")
        if from_date is not None and to_date is not None:
            validate_date_range(from_date, to_date)
        normalized_category, normalized_subcategory = _normalize_filters(
            category, subcategory
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            rows = await list_expenses(
                session,
                user.id,
                from_date=from_date,
                to_date=to_date,
                category=normalized_category,
                subcategory=normalized_subcategory,
                limit=self._max_export_rows + 1,
                cursor=None,
            )
            if len(rows) > self._max_export_rows:
                raise ValidationError(
                    f"Export supports up to {self._max_export_rows} expenses; "
                    "narrow the date range and try again"
                )

            records = [
                {
                    "id": str(expense.id),
                    "amount": format_minor(expense.amount_minor, expense.currency),
                    "currency": expense.currency,
                    "category": expense.category,
                    "subcategory": expense.subcategory,
                    "note": expense.note,
                    "occurred_on": expense.occurred_on.isoformat(),
                    "created_at": expense.created_at.isoformat(),
                }
                for expense in rows
            ]

        if format == "json":
            content = json.dumps(records, indent=2)
        else:
            buffer = io.StringIO()
            writer = csv.DictWriter(
                buffer,
                fieldnames=[
                    "id",
                    "amount",
                    "currency",
                    "category",
                    "subcategory",
                    "note",
                    "occurred_on",
                    "created_at",
                ],
            )
            writer.writeheader()
            writer.writerows(
                {
                    key: sanitize_csv_cell(str(value)) if value is not None else ""
                    for key, value in record.items()
                }
                for record in records
            )
            content = buffer.getvalue()

        return ExportExpensesOut(
            format=format,
            count=len(records),
            filename=f"expenses.{format}",
            content=content,
        )

    async def delete_all_my_data(self, identity: UserIdentity) -> DeleteAllOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            deleted_expenses = await delete_all_expenses(session, user.id)
            deleted_incomes = await delete_all_incomes(session, user.id)
            deleted_profile = await delete_preferences(session, user.id)
            return DeleteAllOut(
                deleted_expenses=deleted_expenses,
                deleted_incomes=deleted_incomes,
                deleted_profile=deleted_profile,
            )
