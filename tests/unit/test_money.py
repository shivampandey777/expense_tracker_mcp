from __future__ import annotations

from decimal import Decimal, InvalidOperation

import pytest

from expense_tracker_mcp.domain.errors import ValidationError
from expense_tracker_mcp.domain.money import (
    currency_exponent,
    format_minor,
    normalize_currency,
    parse_amount_to_minor,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("inr", "INR"), (" USD ", "USD"), ("eur", "EUR"), ("KWD", "KWD")],
)
def test_normalize_currency_accepts_iso_codes(raw: str, expected: str) -> None:
    assert normalize_currency(raw) == expected


@pytest.mark.parametrize("raw", ["", "US", "USDD", "123", "ZZZ", "BTC", "XXX", "XTS"])
def test_normalize_currency_rejects_bad_codes(raw: str) -> None:
    with pytest.raises(ValidationError):
        normalize_currency(raw)


@pytest.mark.parametrize(
    ("code", "expected"),
    [("USD", 2), ("INR", 2), ("EUR", 2), ("JPY", 0), ("KWD", 3), ("BHD", 3)],
)
def test_currency_exponents(code: str, expected: int) -> None:
    assert currency_exponent(code) == expected


@pytest.mark.parametrize(
    ("amount", "currency", "expected_minor"),
    [
        ("12.5", "USD", 1250),
        ("12.50", "USD", 1250),
        ("10.500", "USD", 1050),
        ("180", "INR", 18000),
        ("1000", "JPY", 1000),
        ("1.234", "KWD", 1234),
        ("0.5", "KWD", 500),
        ("1000000000", "USD", 100000000000),
        ("1E+2", "USD", 10000),
    ],
)
def test_parse_amount_to_minor_exact_conversion(
    amount: str, currency: str, expected_minor: int
) -> None:
    assert parse_amount_to_minor(Decimal(amount), currency) == expected_minor


@pytest.mark.parametrize(
    ("amount", "currency", "message"),
    [
        ("0", "USD", "greater than zero"),
        ("-5", "INR", "greater than zero"),
        ("10.999", "USD", "too many decimal places"),
        ("0.1", "JPY", "too many decimal places"),
        ("1.2345", "KWD", "too many decimal places"),
        ("1000000000.01", "USD", "must not exceed"),
    ],
)
def test_parse_amount_to_minor_rejects_invalid_amounts(
    amount: str, currency: str, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        parse_amount_to_minor(Decimal(amount), currency)


@pytest.mark.parametrize("amount", ["NaN", "Infinity", "-Infinity"])
def test_parse_amount_to_minor_rejects_non_finite_amounts(amount: str) -> None:
    with pytest.raises(ValidationError, match="finite"):
        parse_amount_to_minor(Decimal(amount), "USD")


def test_parse_amount_to_minor_rejects_invalid_currency() -> None:
    with pytest.raises(ValidationError):
        parse_amount_to_minor(Decimal("10"), "ZZZ")


@pytest.mark.parametrize(
    ("minor", "currency", "expected"),
    [
        (1250, "USD", "12.50"),
        (5, "USD", "0.05"),
        (18000, "INR", "180.00"),
        (1000, "JPY", "1000"),
        (1234, "KWD", "1.234"),
        (100000000000, "USD", "1000000000.00"),
    ],
)
def test_format_minor(minor: int, currency: str, expected: str) -> None:
    assert format_minor(minor, currency) == expected


def test_invalid_decimal_edge_does_not_crash() -> None:
    with pytest.raises((ValidationError, InvalidOperation)):
        parse_amount_to_minor(Decimal("1E+1000000"), "USD")
