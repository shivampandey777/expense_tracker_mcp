"""Read-only dashboard data and transaction export for the web dashboard."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth.identity import UserIdentity
from ..db.models import Expense, Income
from ..db.rls import enforce_user_scope
from ..domain.categories import (
    category_catalog,
    income_category_catalog,
)
from ..domain.dates import (
    format_month,
    month_start,
    next_month_start,
    parse_month,
    shift_month,
    today_in_timezone,
)
from ..domain.errors import ValidationError
from ..domain.models import sanitize_csv_cell
from ..domain.money import (
    currency_exponent,
    format_minor,
    normalize_currency,
)
from ..repositories.budgets import list_budgets, spent_for_budget
from ..repositories.expenses import (
    aggregate_by_category,
    aggregate_by_period,
    list_expense_currencies,
    list_expenses,
)
from ..repositories.incomes import (
    aggregate_income_by_category,
    aggregate_income_by_period,
    list_income_currencies,
    list_incomes,
)
from ..repositories.preferences import get_preferences
from ..repositories.users import get_or_create_user

MAX_DASHBOARD_MONTHS = 12
MONTH_OPTIONS_COUNT = 12
MAX_DASHBOARD_EXPORT_ROWS = 5000


def _label(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split())


def _major_value(amount_minor: int, currency: str) -> float:
    exponent = currency_exponent(currency)
    return float(amount_minor / (10**exponent))


class DashboardProfileOut(BaseModel):
    login: str
    default_currency: str
    timezone: str
    today: date
    month: str
    month_label: str


class MonthOptionOut(BaseModel):
    value: str
    label: str


class CurrencySummaryOut(BaseModel):
    expenses: str
    expenses_value: float
    income: str
    income_value: float
    net: str
    net_value: float
    expense_count: int
    income_count: int
    savings_rate: float | None


class CategorySliceOut(BaseModel):
    category: str
    label: str
    amount: str
    value: float
    count: int
    share: float


class BudgetProgressOut(BaseModel):
    category: str
    label: str
    currency: str
    limit: str
    spent: str
    remaining: str
    limit_value: float
    spent_value: float
    remaining_value: float
    percent: float
    over_budget: bool


class TrendPointOut(BaseModel):
    month: str
    label: str
    expenses: str
    expenses_value: float
    income: str
    income_value: float
    net: str
    net_value: float


class TransactionOut(BaseModel):
    id: str
    kind: Literal["expense", "income"]
    amount: str
    value: float
    currency: str
    category: str
    category_label: str
    subcategory: str | None = None
    note: str | None
    occurred_on: date


class CategoryOptionOut(BaseModel):
    category: str
    description: str
    subcategories: list[str]


class DashboardCategoriesOut(BaseModel):
    expense: list[CategoryOptionOut]
    income: list[CategoryOptionOut]


class DashboardOverviewOut(BaseModel):
    profile: DashboardProfileOut
    month: str
    months: int
    currencies: list[str]
    selected_currency: str
    month_options: list[MonthOptionOut]
    summary: CurrencySummaryOut
    expense_categories: list[CategorySliceOut]
    income_categories: list[CategorySliceOut]
    budgets: list[BudgetProgressOut]
    trends: list[TrendPointOut]
    recent_transactions: list[TransactionOut]
    categories: DashboardCategoriesOut
    has_data: bool


class DashboardService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        default_currency: str = "INR",
    ) -> None:
        self._session_factory = session_factory
        self._default_currency = normalize_currency(default_currency)

    async def get_overview(
        self,
        identity: UserIdentity,
        *,
        month: str | None = None,
        months: int = 6,
        currency: str | None = None,
    ) -> DashboardOverviewOut:
        if months < 1 or months > MAX_DASHBOARD_MONTHS:
            raise ValidationError(
                f"months must be between 1 and {MAX_DASHBOARD_MONTHS}"
            )
        requested_month = parse_month(month) if month is not None else None
        requested_currency = (
            normalize_currency(currency) if currency is not None else None
        )

        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            profile_currency = (
                preferences.default_currency
                if preferences is not None and preferences.default_currency
                else self._default_currency
            )
            today = today_in_timezone(timezone)
            current_month = month_start(today)
            effective_month = requested_month or current_month
            if effective_month > current_month:
                raise ValidationError("month cannot be in the future")

            expense_currencies = await list_expense_currencies(session, user.id)
            income_currencies = await list_income_currencies(session, user.id)
            observed = sorted(set(expense_currencies) | set(income_currencies))
            currencies = sorted({profile_currency, *observed})
            if requested_currency is not None:
                selected_currency = requested_currency
            elif not observed or profile_currency in observed:
                selected_currency = profile_currency
            else:
                selected_currency = observed[0]
            if selected_currency not in currencies:
                currencies.append(selected_currency)
                currencies.sort()

            month_from = effective_month
            month_to = next_month_start(effective_month) - timedelta(days=1)

            expense_rows = [
                row
                for row in await aggregate_by_category(
                    session,
                    user.id,
                    from_date=month_from,
                    to_date=month_to,
                )
                if row[1] == selected_currency
            ]
            income_rows = [
                row
                for row in await aggregate_income_by_category(
                    session,
                    user.id,
                    from_date=month_from,
                    to_date=month_to,
                )
                if row[1] == selected_currency
            ]
            expenses_minor = sum(row[2] for row in expense_rows)
            income_minor = sum(row[2] for row in income_rows)
            net_minor = income_minor - expenses_minor
            savings_rate = (
                round(net_minor / income_minor * 100, 1) if income_minor > 0 else None
            )

            def slices(
                rows: list[tuple[str, str, int, int]], total_minor: int
            ) -> list[CategorySliceOut]:
                ordered = sorted(rows, key=lambda row: (-row[2], row[0]))
                return [
                    CategorySliceOut(
                        category=category,
                        label=_label(category),
                        amount=format_minor(total, selected_currency),
                        value=_major_value(total, selected_currency),
                        count=count,
                        share=round(total / total_minor * 100, 1)
                        if total_minor > 0
                        else 0.0,
                    )
                    for category, _currency, total, count in ordered
                ]

            budgets: list[BudgetProgressOut] = []
            for budget in await list_budgets(
                session, user.id, period_month=effective_month
            ):
                if budget.currency != selected_currency:
                    continue
                spent_minor = await spent_for_budget(
                    session,
                    user.id,
                    category=budget.category,
                    currency=budget.currency,
                    from_date=effective_month,
                    before_date=next_month_start(effective_month),
                )
                remaining_minor = budget.amount_minor - spent_minor
                budgets.append(
                    BudgetProgressOut(
                        category=budget.category,
                        label=_label(budget.category),
                        currency=budget.currency,
                        limit=format_minor(budget.amount_minor, budget.currency),
                        spent=format_minor(spent_minor, budget.currency),
                        remaining=format_minor(remaining_minor, budget.currency),
                        limit_value=_major_value(budget.amount_minor, budget.currency),
                        spent_value=_major_value(spent_minor, budget.currency),
                        remaining_value=_major_value(remaining_minor, budget.currency),
                        percent=round(spent_minor / budget.amount_minor * 100, 1),
                        over_budget=spent_minor > budget.amount_minor,
                    )
                )

            trend_start = shift_month(effective_month, -(months - 1))
            trend_end = next_month_start(effective_month) - timedelta(days=1)
            trend_months = [
                shift_month(trend_start, offset) for offset in range(months)
            ]
            trend_expenses = {
                format_month(period): total_minor
                for period, row_currency, total_minor, _count in (
                    await aggregate_by_period(
                        session,
                        user.id,
                        from_date=trend_start,
                        to_date=trend_end,
                        group_by="month",
                    )
                )
                if row_currency == selected_currency
            }
            trend_incomes = {
                format_month(period): total_minor
                for period, row_currency, total_minor, _count in (
                    await aggregate_income_by_period(
                        session,
                        user.id,
                        from_date=trend_start,
                        to_date=trend_end,
                        group_by="month",
                    )
                )
                if row_currency == selected_currency
            }
            trends: list[TrendPointOut] = []
            for trend_month in trend_months:
                key = format_month(trend_month)
                exp_minor = trend_expenses.get(key, 0)
                inc_minor = trend_incomes.get(key, 0)
                net = inc_minor - exp_minor
                trends.append(
                    TrendPointOut(
                        month=key,
                        label=trend_month.strftime("%b %y"),
                        expenses=format_minor(exp_minor, selected_currency),
                        expenses_value=_major_value(exp_minor, selected_currency),
                        income=format_minor(inc_minor, selected_currency),
                        income_value=_major_value(inc_minor, selected_currency),
                        net=format_minor(net, selected_currency),
                        net_value=_major_value(net, selected_currency),
                    )
                )

            recent_expenses = await list_expenses(
                session,
                user.id,
                from_date=None,
                to_date=None,
                category=None,
                limit=8,
                cursor=None,
                currency=selected_currency,
            )
            recent_incomes = await list_incomes(
                session,
                user.id,
                from_date=None,
                to_date=None,
                category=None,
                limit=8,
                cursor=None,
                currency=selected_currency,
            )
            combined: list[tuple[date, datetime, int, str, Expense | Income]] = []
            for expense in recent_expenses:
                combined.append(
                    (
                        expense.occurred_on,
                        expense.created_at,
                        0,
                        str(expense.id),
                        expense,
                    )
                )
            for income in recent_incomes:
                combined.append(
                    (
                        income.occurred_on,
                        income.created_at,
                        1,
                        str(income.id),
                        income,
                    )
                )
            combined.sort(key=lambda row: (row[0], row[1], row[3]), reverse=True)
            recent_transactions: list[TransactionOut] = []
            for _occurred_on, _created_at, _rank, item_id, item in combined[:8]:
                if isinstance(item, Expense):
                    kind: Literal["expense", "income"] = "expense"
                    subcategory: str | None = item.subcategory
                else:
                    kind = "income"
                    subcategory = None
                recent_transactions.append(
                    TransactionOut(
                        id=item_id,
                        kind=kind,
                        amount=format_minor(item.amount_minor, selected_currency),
                        value=_major_value(item.amount_minor, selected_currency),
                        currency=selected_currency,
                        category=item.category,
                        category_label=_label(item.category),
                        subcategory=subcategory,
                        note=item.note,
                        occurred_on=item.occurred_on,
                    )
                )

        month_options: list[MonthOptionOut] = []
        for offset in range(MONTH_OPTIONS_COUNT):
            option_month = shift_month(current_month, -offset)
            month_options.append(
                MonthOptionOut(
                    value=format_month(option_month),
                    label=option_month.strftime("%B %Y"),
                )
            )
        if effective_month not in [
            parse_month(option.value) for option in month_options
        ]:
            month_options.append(
                MonthOptionOut(
                    value=format_month(effective_month),
                    label=effective_month.strftime("%B %Y"),
                )
            )
            month_options.sort(key=lambda option: option.value, reverse=True)

        return DashboardOverviewOut(
            profile=DashboardProfileOut(
                login=identity.login,
                default_currency=profile_currency,
                timezone=timezone,
                today=today,
                month=format_month(effective_month),
                month_label=effective_month.strftime("%B %Y"),
            ),
            month=format_month(effective_month),
            months=months,
            currencies=currencies,
            selected_currency=selected_currency,
            month_options=month_options,
            summary=CurrencySummaryOut(
                expenses=format_minor(expenses_minor, selected_currency),
                expenses_value=_major_value(expenses_minor, selected_currency),
                income=format_minor(income_minor, selected_currency),
                income_value=_major_value(income_minor, selected_currency),
                net=format_minor(net_minor, selected_currency),
                net_value=_major_value(net_minor, selected_currency),
                expense_count=sum(row[3] for row in expense_rows),
                income_count=sum(row[3] for row in income_rows),
                savings_rate=savings_rate,
            ),
            expense_categories=slices(expense_rows, expenses_minor),
            income_categories=slices(income_rows, income_minor),
            budgets=budgets,
            trends=trends,
            recent_transactions=recent_transactions,
            categories=DashboardCategoriesOut(
                expense=[
                    CategoryOptionOut(
                        category=str(item["category"]),
                        description=str(item["description"]),
                        subcategories=[str(name) for name in item["subcategories"]],
                    )
                    for item in category_catalog()
                ],
                income=[
                    CategoryOptionOut(
                        category=str(item["category"]),
                        description=str(item["description"]),
                        subcategories=[str(name) for name in item["subcategories"]],
                    )
                    for item in income_category_catalog()
                ],
            ),
            has_data=bool(observed),
        )

    async def export_transactions_csv(
        self,
        identity: UserIdentity,
        *,
        month: str | None = None,
        currency: str | None = None,
    ) -> tuple[str, str]:
        requested_month = parse_month(month) if month is not None else None
        requested_currency = (
            normalize_currency(currency) if currency is not None else None
        )
        async with self._session_factory() as session, session.begin():
            user = await get_or_create_user(session, identity)
            await enforce_user_scope(session, user.id)
            preferences = await get_preferences(session, user.id)
            timezone = preferences.timezone if preferences is not None else "UTC"
            profile_currency = (
                preferences.default_currency
                if preferences is not None and preferences.default_currency
                else self._default_currency
            )
            today = today_in_timezone(timezone)
            current_month = month_start(today)
            effective_month = requested_month or current_month
            if effective_month > current_month:
                raise ValidationError("month cannot be in the future")
            selected_currency = requested_currency or profile_currency
            month_to = next_month_start(effective_month)

            expenses = await list_expenses(
                session,
                user.id,
                from_date=effective_month,
                to_date=month_to - timedelta(days=1),
                category=None,
                limit=MAX_DASHBOARD_EXPORT_ROWS + 1,
                cursor=None,
                currency=selected_currency,
            )
            incomes = await list_incomes(
                session,
                user.id,
                from_date=effective_month,
                to_date=month_to - timedelta(days=1),
                category=None,
                limit=MAX_DASHBOARD_EXPORT_ROWS + 1,
                cursor=None,
                currency=selected_currency,
            )
            if len(expenses) + len(incomes) > MAX_DASHBOARD_EXPORT_ROWS:
                raise ValidationError(
                    "Export supports up to "
                    f"{MAX_DASHBOARD_EXPORT_ROWS} transactions for one month; "
                    "use the MCP export tools for larger ranges"
                )
            rows: list[tuple[date, str, str, str, str, str, str]] = []
            for expense in expenses:
                rows.append(
                    (
                        expense.occurred_on,
                        "expense",
                        format_minor(expense.amount_minor, expense.currency),
                        expense.currency,
                        expense.category,
                        expense.subcategory or "",
                        expense.note or "",
                    )
                )
            for income in incomes:
                rows.append(
                    (
                        income.occurred_on,
                        "income",
                        format_minor(income.amount_minor, income.currency),
                        income.currency,
                        income.category,
                        "",
                        income.note or "",
                    )
                )
            rows.sort(key=lambda row: (row[0], row[1]), reverse=True)

        buffer = io.StringIO()
        fieldnames = [
            "kind",
            "date",
            "amount",
            "currency",
            "category",
            "subcategory",
            "note",
        ]
        writer = csv.DictWriter(buffer, fieldnames=fieldnames)
        writer.writeheader()
        for occurred_on, kind, amount, row_currency, category, sub, note in rows:
            writer.writerow(
                {
                    "kind": sanitize_csv_cell(kind),
                    "date": sanitize_csv_cell(occurred_on.isoformat()),
                    "amount": sanitize_csv_cell(amount),
                    "currency": sanitize_csv_cell(row_currency),
                    "category": sanitize_csv_cell(category),
                    "subcategory": sanitize_csv_cell(sub),
                    "note": sanitize_csv_cell(note),
                }
            )
        filename = (
            f"expense-tracker-{format_month(effective_month)}-{selected_currency}.csv"
        )
        return filename, buffer.getvalue()
