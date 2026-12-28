"""Income use cases: validation, ownership scoping, summaries, pagination."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..db.models import Income
from ..db.rls import enforce_user_scope
from ..domain.dates import (
    MAX_SUMMARY_RANGE_DAYS,
    month_start,
    today_in_timezone,
    validate_date_range,
    validate_occurred_on,
)
from ..domain.errors import NotFoundError, ValidationError
from ..domain.models import (
    ExpenseCursor,
    IncomeDraft,
    decode_cursor,
    encode_cursor,
    normalize_income_category,
    normalize_note,
    sanitize_csv_cell,
)
from ..domain.money import format_minor, normalize_currency, parse_amount_to_minor
from ..repositories.incomes import (
    aggregate_income_by_category,
    aggregate_income_by_period,
    count_incomes,
    create_income,
    delete_income,
    list_incomes,
)
from ..repositories.preferences import get_preferences
from ..repositories.users import get_or_create_user

IncomeGroupBy = Literal["category", "day", "month"]
IncomeExportFormat = Literal["json", "csv"]
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 50


class IncomeOut(BaseModel):
    id: str
    amount: str
    currency: str
    category: str
    note: str | None
    occurred_on: date

    @classmethod
    def from_income(cls, income: Income) -> IncomeOut:
        return cls(
            id=str(income.id),
            amount=format_minor(income.amount_minor, income.currency),
            currency=income.currency,
            category=income.category,
            note=income.note,
            occurred_on=income.occurred_on,
        )


class IncomeListOut(BaseModel):
    items: list[IncomeOut]
    next_cursor: str | None


class IncomeSummaryBucketOut(BaseModel):
    key: str
    currency: str
    total: str
    count: int


class IncomeSummaryOut(BaseModel):
    from_date: date
    to_date: date
    group_by: IncomeGroupBy
    buckets: list[IncomeSummaryBucketOut]
    totals_by_currency: dict[str, str]


class DeleteIncomeOut(BaseModel):
    deleted: bool
    income_id: str


class ExportIncomesOut(BaseModel):
    format: IncomeExportFormat
    count: int
    filename: str
    content: str


class IncomeService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        default_currency: str = "INR",
        max_incomes_per_user: int = 10000,
        max_export_rows: int = 5000,
    ) -> None:
        self._session_factory = session_factory
        self._default_currency = normalize_currency(default_currency)
        if max_incomes_per_user < 1 or max_export_rows < 1:
            raise ValueError("Quota limits must be positive")
        self._max_incomes_per_user = max_incomes_per_user
        self._max_export_rows = max_export_rows

    async def add_income(
        self,
        identity: UserIdentity,
        *,
        amount: Decimal,
        category: str,
        currency: str | None = None,
        occurred_on: date | None = None,
        note: str | None = None,
        client_request_id: uuid.UUID | None = None,
    ) -> IncomeOut:
        normalized_category = normalize_income_category(category)
        normalized_note = normalize_note(note)

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            if await count_incomes(session, user.id) >= self._max_incomes_per_user:
                raise ValidationError(
                    "Income limit reached for this account "
                    f"({self._max_incomes_per_user} entries). Delete old income "
                    "entries or export and clear your data before adding more."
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

            draft = IncomeDraft(
                amount_minor=amount_minor,
                currency=normalized_currency,
                category=normalized_category,
                note=normalized_note,
                occurred_on=occurred_on,
                client_request_id=client_request_id,
            )
            income, _created = await create_income(session, user.id, draft)
            return IncomeOut.from_income(income)

    async def list_incomes(
        self,
        identity: UserIdentity,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        category: str | None = None,
        limit: int = DEFAULT_PAGE_SIZE,
        cursor: str | None = None,
    ) -> IncomeListOut:
        if limit < 1 or limit > MAX_PAGE_SIZE:
            raise ValidationError(f"limit must be between 1 and {MAX_PAGE_SIZE}")
        if from_date is not None and to_date is not None:
            validate_date_range(from_date, to_date)
        normalized_category = (
            normalize_income_category(category) if category is not None else None
        )
        parsed_cursor = decode_cursor(cursor) if cursor is not None else None

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            rows = await list_incomes(
                session,
                user.id,
                from_date=from_date,
                to_date=to_date,
                category=normalized_category,
                limit=limit + 1,
                cursor=parsed_cursor,
            )
            has_more = len(rows) > limit
            page = rows[:limit]
            next_cursor = (
                encode_cursor(ExpenseCursor(page[-1].occurred_on, page[-1].id))
                if has_more and page
                else None
            )
            return IncomeListOut(
                items=[IncomeOut.from_income(income) for income in page],
                next_cursor=next_cursor,
            )

    async def get_income_summary(
        self,
        identity: UserIdentity,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        group_by: IncomeGroupBy = "category",
    ) -> IncomeSummaryOut:
        if group_by not in ("category", "day", "month"):
            raise ValidationError("group_by must be one of: category, day, month")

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
            buckets: list[IncomeSummaryBucketOut] = []

            if group_by == "category":
                category_rows = await aggregate_income_by_category(
                    session,
                    user.id,
                    from_date=effective_from,
                    to_date=effective_to,
                )
                for key, currency, total_minor, count in category_rows:
                    totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
                    buckets.append(
                        IncomeSummaryBucketOut(
                            key=key,
                            currency=currency,
                            total=format_minor(total_minor, currency),
                            count=count,
                        )
                    )
            else:
                period_rows = await aggregate_income_by_period(
                    session,
                    user.id,
                    from_date=effective_from,
                    to_date=effective_to,
                    group_by=group_by,
                )
                for period, currency, total_minor, count in period_rows:
                    totals_minor[currency] = totals_minor.get(currency, 0) + total_minor
                    key = (
                        period.isoformat()
                        if group_by == "day"
                        else period.strftime("%Y-%m")
                    )
                    buckets.append(
                        IncomeSummaryBucketOut(
                            key=key,
                            currency=currency,
                            total=format_minor(total_minor, currency),
                            count=count,
                        )
                    )

            return IncomeSummaryOut(
                from_date=effective_from,
                to_date=effective_to,
                group_by=group_by,
                buckets=buckets,
                totals_by_currency={
                    currency: format_minor(total_minor, currency)
                    for currency, total_minor in sorted(totals_minor.items())
                },
            )

    async def delete_income(
        self, identity: UserIdentity, *, income_id: uuid.UUID
    ) -> DeleteIncomeOut:
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            deleted = await delete_income(session, user.id, income_id)
            if not deleted:
                raise NotFoundError("Income not found")
            return DeleteIncomeOut(deleted=True, income_id=str(income_id))

    async def export_incomes(
        self,
        identity: UserIdentity,
        *,
        format: IncomeExportFormat = "json",
        from_date: date | None = None,
        to_date: date | None = None,
        category: str | None = None,
    ) -> ExportIncomesOut:
        if format not in ("json", "csv"):
            raise ValidationError("format must be 'json' or 'csv'")
        if from_date is not None and to_date is not None:
            validate_date_range(from_date, to_date)
        normalized_category = (
            normalize_income_category(category) if category is not None else None
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            rows = await list_incomes(
                session,
                user.id,
                from_date=from_date,
                to_date=to_date,
                category=normalized_category,
                limit=self._max_export_rows + 1,
                cursor=None,
            )
            if len(rows) > self._max_export_rows:
                raise ValidationError(
                    f"Export supports up to {self._max_export_rows} income entries; "
                    "narrow the date range and try again"
                )
            records = [
                {
                    "id": str(income.id),
                    "amount": format_minor(income.amount_minor, income.currency),
                    "currency": income.currency,
                    "category": income.category,
                    "note": income.note,
                    "occurred_on": income.occurred_on.isoformat(),
                    "created_at": income.created_at.isoformat(),
                }
                for income in rows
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

        return ExportIncomesOut(
            format=format,
            count=len(records),
            filename=f"incomes.{format}",
            content=content,
        )
