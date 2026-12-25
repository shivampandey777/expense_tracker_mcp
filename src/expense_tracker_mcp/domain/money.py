"""Money rules: ISO 4217 currencies, integer minor units, and exact formatting."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from moneyed import CurrencyDoesNotExist, get_currency

from .errors import ValidationError

MAX_AMOUNT_MAJOR = Decimal("1000000000")
_UNSUPPORTED_CURRENCY_CODES = frozenset({"XXX", "XTS"})


def normalize_currency(code: str) -> str:
    """Return an uppercase ISO 4217 code, rejecting unknown and test currencies."""
    cleaned = code.strip().upper()
    if len(cleaned) != 3 or not cleaned.isalpha():
        raise ValidationError(
            "Currency must be a three-letter ISO 4217 code such as USD or INR"
        )
    if cleaned in _UNSUPPORTED_CURRENCY_CODES:
        raise ValidationError(f"Currency {cleaned} is not a spendable currency")
    try:
        get_currency(cleaned)
    except CurrencyDoesNotExist as exc:
        raise ValidationError(f"Unknown ISO 4217 currency code: {cleaned}") from exc
    return cleaned


def currency_exponent(code: str) -> int:
    """Number of decimal places in the currency's minor unit (0, 2, 3, ...)."""
    currency = get_currency(normalize_currency(code))
    sub_unit = int(currency.sub_unit)
    exponent = 0
    factor = 1
    while factor < sub_unit:
        factor *= 10
        exponent += 1
    if factor != sub_unit:
        raise ValidationError(f"Unsupported minor unit for currency {currency.code}")
    return exponent


def parse_amount_to_minor(amount: Decimal, currency: str) -> int:
    """Validate a positive major-unit amount and convert it to integer minor units."""
    if not amount.is_finite():
        raise ValidationError("Amount must be a finite number")
    if amount <= 0:
        raise ValidationError("Amount must be greater than zero")
    if amount > MAX_AMOUNT_MAJOR:
        raise ValidationError(
            f"Amount must not exceed {MAX_AMOUNT_MAJOR} in major units"
        )

    exponent = currency_exponent(currency)
    quantum = Decimal(1).scaleb(-exponent)
    try:
        quantized = amount.quantize(quantum)
    except InvalidOperation as exc:
        raise ValidationError(f"Amount is too large or invalid: {amount}") from exc
    if quantized != amount:
        raise ValidationError(
            f"Amount {amount} has too many decimal places for {currency} "
            f"(maximum {exponent})"
        )
    minor = int(quantized.scaleb(exponent))
    if minor <= 0:
        raise ValidationError("Amount must be at least one minor unit")
    return minor


def format_minor(amount_minor: int, currency: str) -> str:
    """Format integer minor units as an exact decimal string, e.g. 1250 -> '12.50'."""
    exponent = currency_exponent(currency)
    quantum = Decimal(1).scaleb(-exponent)
    value = Decimal(amount_minor).scaleb(-exponent).quantize(quantum)
    return format(value, "f")
