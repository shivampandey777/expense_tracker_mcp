"""Date and timezone helpers (pure, IANA timezone database via zoneinfo)."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .errors import ValidationError

MIN_EXPENSE_DATE = date(1900, 1, 1)
MAX_EXPENSE_DATE = date(2100, 12, 31)
MAX_SUMMARY_RANGE_DAYS = 3660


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
