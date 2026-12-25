"""Date and timezone helpers (pure, IANA timezone database via zoneinfo)."""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ValidationError

MIN_EXPENSE_DATE = date(1900, 1, 1)
MAX_EXPENSE_DATE = date(2100, 12, 31)
MIN_MONTH = date(2000, 1, 1)
MAX_MONTH = date(2100, 12, 1)
MAX_SUMMARY_RANGE_DAYS = 3660
_MONTH_PATTERN = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def normalize_timezone(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > 64:
        raise ValidationError("Timezone must be a valid IANA name such as Asia/Kolkata")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError(f"Unknown IANA timezone: {cleaned}") from exc
    return cleaned


def today_in_timezone(timezone: str) -> date:
    return datetime.now(ZoneInfo(timezone)).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def next_month_start(month: date) -> date:
    if month.month == 12:
        return date(month.year + 1, 1, 1)
    return date(month.year, month.month + 1, 1)


def format_month(month: date) -> str:
    return month.strftime("%Y-%m")


def shift_month(month: date, delta: int) -> date:
    """Return the first day of the month ``delta`` months away from ``month``."""
    index = month.year * 12 + (month.month - 1) + delta
    year, month_index = divmod(index, 12)
    result = date(year, month_index + 1, 1)
    if result < MIN_MONTH or result > MAX_MONTH:
        raise ValidationError("Month must be between 2000-01 and 2100-12")
    return result


def parse_month(value: str) -> date:
    """Parse a strict YYYY-MM string into the first day of that month."""
    match = _MONTH_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ValidationError("Month must be in YYYY-MM format, e.g. 2026-12")
    month = date(int(match.group(1)), int(match.group(2)), 1)
    if month < MIN_MONTH or month > MAX_MONTH:
        raise ValidationError("Month must be between 2000-01 and 2100-12")
    return month


def validate_occurred_on(value: date) -> date:
    if value < MIN_EXPENSE_DATE or value > MAX_EXPENSE_DATE:
        raise ValidationError(
            f"Date must be between {MIN_EXPENSE_DATE.isoformat()} and "
            f"{MAX_EXPENSE_DATE.isoformat()}"
        )
    return value


def validate_date_range(from_date: date, to_date: date) -> None:
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
