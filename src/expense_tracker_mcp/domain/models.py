"""Small domain value objects and normalizers for expenses and pagination."""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from dataclasses import dataclass
from datetime import date

from .categories import normalize_category as normalize_category
from .categories import normalize_income_category as normalize_income_category
from .categories import normalize_subcategory as normalize_subcategory
from .errors import ValidationError

CATEGORY_MAX_LENGTH = 64
NOTE_MAX_LENGTH = 500
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: str) -> str:
    """Neutralize spreadsheet formula injection in exported CSV cells."""
    if value.startswith(_CSV_FORMULA_PREFIXES):
        return "'" + value
    return value


@dataclass(frozen=True, slots=True)
class ExpenseDraft:
    amount_minor: int
    currency: str
    category: str
    note: str | None
    occurred_on: date
    client_request_id: uuid.UUID | None
    subcategory: str | None = None


@dataclass(frozen=True, slots=True)
class IncomeDraft:
    amount_minor: int
    currency: str
    category: str
    note: str | None
    occurred_on: date
    client_request_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class ExpenseCursor:
    occurred_on: date
    expense_id: uuid.UUID


def normalize_note(raw: str | None) -> str | None:
    if raw is None:
        return None
    note = raw.strip()
    if not note:
        return None
    if len(note) > NOTE_MAX_LENGTH:
        raise ValidationError(f"Note must be at most {NOTE_MAX_LENGTH} characters")
    return note


def encode_cursor(cursor: ExpenseCursor) -> str:
    payload = json.dumps(
        {"d": cursor.occurred_on.isoformat(), "i": str(cursor.expense_id)},
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def decode_cursor(raw: str) -> ExpenseCursor:
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = base64.urlsafe_b64decode(padded.encode("ascii"))
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {"d", "i"}:
            raise ValueError("unexpected cursor shape")
        return ExpenseCursor(
            occurred_on=date.fromisoformat(data["d"]),
            expense_id=uuid.UUID(data["i"]),
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        UnicodeEncodeError,
        UnicodeDecodeError,
        binascii.Error,
    ) as exc:
        raise ValidationError("Invalid pagination cursor") from exc
