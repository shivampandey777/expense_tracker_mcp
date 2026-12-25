from __future__ import annotations

import uuid
from datetime import date

import pytest

from expense_tracker_mcp.domain.dates import (
    month_start,
    normalize_timezone,
    shift_month,
    today_in_timezone,
    validate_date_range,
    validate_occurred_on,
)
from expense_tracker_mcp.domain.errors import ValidationError
from expense_tracker_mcp.domain.models import (
    ExpenseCursor,
    decode_cursor,
    encode_cursor,
    normalize_category,
    normalize_note,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Food  ", "food"),
        ("EATING   Out", "food"),
        ("Bills", "bills"),
        ("other", "other"),
        ("Food & Dining", "food"),
        ("Transportation", "transport"),
        ("utilities", "bills"),
        ("Misc", "other"),
    ],
)
def test_normalize_category(raw: str, expected: str) -> None:
    assert normalize_category(raw) == expected


@pytest.mark.parametrize("raw", ["", "   "])
def test_normalize_category_rejects_blank(raw: str) -> None:
    with pytest.raises(ValidationError, match="must not be empty"):
        normalize_category(raw)


@pytest.mark.parametrize("raw", ["x" * 65, "groceries", "rent", "unknown-category"])
def test_normalize_category_rejects_unknown_values(raw: str) -> None:
    with pytest.raises(ValidationError, match="Unknown category"):
        normalize_category(raw)


def test_normalize_note() -> None:
    assert normalize_note(None) is None
    assert normalize_note("") is None
    assert normalize_note("   ") is None
    assert normalize_note("  lunch with team  ") == "lunch with team"
    assert normalize_note("x" * 500) == "x" * 500
    with pytest.raises(ValidationError, match="at most 500"):
        normalize_note("x" * 501)


def test_cursor_round_trip() -> None:
    cursor = ExpenseCursor(occurred_on=date(2026, 12, 25), expense_id=uuid.uuid4())
    encoded = encode_cursor(cursor)
    assert "=" not in encoded
    assert decode_cursor(encoded) == cursor


@pytest.mark.parametrize(
    "raw",
    [
        "not-base64!",
        "e30",  # {}
        "eyJkIjoiMjAyNi0xMi0yNSIsImkiOiJub3QtYS11dWlkIn0",
        "eyJkIjoiMjAyNi0xMi0yNSIsImkiOiJ4IiwieCI6MX0",
        "W10",
        "",
    ],
)
def test_decode_cursor_rejects_invalid_values(raw: str) -> None:
    with pytest.raises(ValidationError, match="Invalid pagination cursor"):
        decode_cursor(raw)


@pytest.mark.parametrize(
    "name", ["UTC", "Asia/Kolkata", "Europe/London", "America/New_York"]
)
def test_normalize_timezone_accepts_iana_names(name: str) -> None:
    assert normalize_timezone(name) == name


@pytest.mark.parametrize("name", ["", "   ", "Mars/Olympus", "UTC+5", "x" * 65])
def test_normalize_timezone_rejects_invalid_names(name: str) -> None:
    with pytest.raises(ValidationError, match="timezone|Timezone"):
        normalize_timezone(name)


def test_month_start() -> None:
    assert month_start(date(2026, 12, 25)) == date(2026, 12, 1)
    assert month_start(date(2026, 2, 28)) == date(2026, 2, 1)


def test_shift_month_handles_year_boundaries_and_bounds() -> None:
    assert shift_month(date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert shift_month(date(2026, 12, 1), 1) == date(2027, 1, 1)
    assert shift_month(date(2026, 3, 1), -14) == date(2025, 1, 1)
    with pytest.raises(ValidationError, match="between 2000-01 and 2100-12"):
        shift_month(date(2000, 1, 1), -1)
    with pytest.raises(ValidationError, match="between 2000-01 and 2100-12"):
        shift_month(date(2100, 12, 1), 1)


def test_today_in_timezone_is_a_date() -> None:
    today = today_in_timezone("Asia/Kolkata")
    assert isinstance(today, date)


def test_occurred_on_bounds() -> None:
    assert validate_occurred_on(date(2026, 12, 25)) == date(2026, 12, 25)
    with pytest.raises(ValidationError):
        validate_occurred_on(date(1899, 12, 31))
    with pytest.raises(ValidationError):
        validate_occurred_on(date(2101, 1, 1))


def test_date_range_validation() -> None:
    validate_date_range(date(2026, 12, 1), date(2026, 12, 1))
    with pytest.raises(ValidationError, match="on or before"):
        validate_date_range(date(2026, 12, 2), date(2026, 12, 1))


def test_parse_and_format_month() -> None:
    from expense_tracker_mcp.domain.dates import (
        format_month,
        next_month_start,
        parse_month,
    )

    assert parse_month("2026-12") == date(2026, 12, 1)
    assert format_month(date(2026, 12, 1)) == "2026-12"
    assert next_month_start(date(2026, 12, 1)) == date(2027, 1, 1)
    assert next_month_start(date(2026, 2, 1)) == date(2026, 3, 1)
    for bad in ("2026-13", "2026-00", "2026-1", "26-12", "abc", "1999-12", "2101-01"):
        with pytest.raises(ValidationError):
            parse_month(bad)


def test_csv_formula_injection_cells_are_neutralized() -> None:
    from expense_tracker_mcp.domain.models import sanitize_csv_cell

    assert sanitize_csv_cell("normal") == "normal"
    for dangerous in ("=1+1", "+cmd", "-2+3", "@SUM", "\tfoo", "\rbar"):
        assert sanitize_csv_cell(dangerous) == "'" + dangerous
