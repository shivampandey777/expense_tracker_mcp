"""Canonical expense categories and subcategories with common aliases.

Stored values are always canonical lowercase names from this taxonomy. Incoming
natural-language variants are mapped through aliases so reports stay consistent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from .errors import ValidationError


class CategoryCatalogEntry(TypedDict):
    category: str
    description: str
    subcategories: list[str]


@dataclass(frozen=True, slots=True)
class CategoryDefinition:
    name: str
    description: str
    subcategories: tuple[str, ...]


CATEGORY_TAXONOMY: tuple[CategoryDefinition, ...] = (
    CategoryDefinition(
        "food",
        "Food, groceries, and dining out",
        ("groceries", "restaurants", "coffee", "food delivery", "snacks"),
    ),
    CategoryDefinition(
        "transport",
        "Getting around",
        (
            "fuel",
            "public transit",
            "cab",
            "parking",
            "vehicle maintenance",
            "tolls",
        ),
    ),
    CategoryDefinition(
        "bills",
        "Household bills and utilities",
        (
            "rent",
            "electricity",
            "water",
            "internet",
            "mobile",
            "gas",
            "home maintenance",
        ),
    ),
    CategoryDefinition(
        "shopping",
        "Clothing, electronics, home, and gifts",
        ("clothing", "electronics", "home", "personal care", "gifts"),
    ),
    CategoryDefinition(
        "health",
        "Medical, fitness, and health insurance",
        ("pharmacy", "doctor", "gym", "health insurance", "dental", "lab tests"),
    ),
    CategoryDefinition(
        "entertainment",
        "Movies, games, events, and hobbies",
        ("movies", "games", "events", "hobbies"),
    ),
    CategoryDefinition(
        "education",
        "Courses, books, and tuition",
        ("courses", "books", "tuition", "school supplies"),
    ),
    CategoryDefinition(
        "travel",
        "Hotels, flights, and trips",
        ("hotels", "flights", "activities"),
    ),
    CategoryDefinition(
        "subscriptions",
        "Recurring subscriptions and memberships",
        ("streaming", "software", "memberships", "news", "cloud storage"),
    ),
    CategoryDefinition(
        "personal",
        "Family, pets, and personal commitments",
        ("childcare", "pets", "family support", "donations"),
    ),
    CategoryDefinition("other", "Everything else", ("other",)),
)

CATEGORY_BY_NAME: dict[str, CategoryDefinition] = {
    category.name: category for category in CATEGORY_TAXONOMY
}

_CATEGORY_ALIASES: dict[str, str] = {
    "food & dining": "food",
    "food and dining": "food",
    "dining": "food",
    "meals": "food",
    "meal": "food",
    "eating out": "food",
    "eat out": "food",
    "foods": "food",
    "transportation": "transport",
    "commute": "transport",
    "commuting": "transport",
    "utilities": "bills",
    "utility bills": "bills",
    "household bills": "bills",
    "household expenses": "bills",
    "home bills": "bills",
    "gas bill": "bills",
    "shop": "shopping",
    "shopping & gifts": "shopping",
    "purchases": "shopping",
    "medical": "health",
    "healthcare": "health",
    "health care": "health",
    "fun": "entertainment",
    "leisure": "entertainment",
    "recreation": "entertainment",
    "learning": "education",
    "studies": "education",
    "study": "education",
    "trips": "travel",
    "trip": "travel",
    "vacation": "travel",
    "vacations": "travel",
    "subscription": "subscriptions",
    "recurring": "subscriptions",
    "recurring payments": "subscriptions",
    "family": "personal",
    "personal & family": "personal",
    "personal and family": "personal",
    "kids": "personal",
    "misc": "other",
    "miscellaneous": "other",
    "uncategorized": "other",
    "general": "other",
}

_SUBCATEGORY_ALIASES: dict[str, dict[str, str]] = {
    "food": {
        "grocery": "groceries",
        "restaurant": "restaurants",
        "dining out": "restaurants",
        "cafe": "coffee",
        "cafes": "coffee",
        "delivery": "food delivery",
        "takeout": "food delivery",
        "take away": "food delivery",
        "swiggy": "food delivery",
        "zomato": "food delivery",
        "snack": "snacks",
    },
    "transport": {
        "petrol": "fuel",
        "gasoline": "fuel",
        "diesel": "fuel",
        "gas": "fuel",
        "metro": "public transit",
        "bus": "public transit",
        "train": "public transit",
        "subway": "public transit",
        "taxi": "cab",
        "cabs": "cab",
        "uber": "cab",
        "ola": "cab",
        "ride": "cab",
        "car service": "vehicle maintenance",
        "car repair": "vehicle maintenance",
        "repair": "vehicle maintenance",
        "toll": "tolls",
    },
    "bills": {
        "house rent": "rent",
        "power": "electricity",
        "electric bill": "electricity",
        "light bill": "electricity",
        "wifi": "internet",
        "broadband": "internet",
        "phone": "mobile",
        "recharge": "mobile",
        "mobile recharge": "mobile",
        "lpg": "gas",
        "piped gas": "gas",
        "repairs": "home maintenance",
        "home repair": "home maintenance",
        "maintenance": "home maintenance",
    },
    "shopping": {
        "clothes": "clothing",
        "apparel": "clothing",
        "gadgets": "electronics",
        "home decor": "home",
        "furniture": "home",
        "toiletries": "personal care",
        "grooming": "personal care",
        "gift": "gifts",
    },
    "health": {
        "medicines": "pharmacy",
        "medicine": "pharmacy",
        "medication": "pharmacy",
        "hospital": "doctor",
        "clinic": "doctor",
        "fitness": "gym",
        "workout": "gym",
        "insurance": "health insurance",
        "dentist": "dental",
        "diagnostics": "lab tests",
        "lab test": "lab tests",
        "tests": "lab tests",
    },
    "entertainment": {
        "movie": "movies",
        "cinema": "movies",
        "gaming": "games",
        "game": "games",
        "concerts": "events",
        "concert": "events",
        "hobby": "hobbies",
    },
    "education": {
        "course": "courses",
        "online course": "courses",
        "classes": "courses",
        "book": "books",
        "fees": "tuition",
        "school fees": "tuition",
        "college fees": "tuition",
        "stationery": "school supplies",
    },
    "travel": {
        "hotel": "hotels",
        "stay": "hotels",
        "accommodation": "hotels",
        "flight": "flights",
        "airfare": "flights",
        "air ticket": "flights",
        "sightseeing": "activities",
        "tours": "activities",
        "tour": "activities",
    },
    "subscriptions": {
        "ott": "streaming",
        "ott subscription": "streaming",
        "saas": "software",
        "app subscription": "software",
        "membership": "memberships",
        "newspaper": "news",
        "magazine": "news",
        "storage": "cloud storage",
        "cloud": "cloud storage",
    },
    "personal": {
        "daycare": "childcare",
        "babysitting": "childcare",
        "pet": "pets",
        "pet care": "pets",
        "family": "family support",
        "donation": "donations",
        "charity": "donations",
    },
    "other": {
        "misc": "other",
        "miscellaneous": "other",
    },
}


INCOME_CATEGORY_TAXONOMY: tuple[CategoryDefinition, ...] = (
    CategoryDefinition("salary", "Salary, wages, and bonuses", ()),
    CategoryDefinition("freelance", "Freelance and consulting income", ()),
    CategoryDefinition("business", "Business and client income", ()),
    CategoryDefinition(
        "investments", "Interest, dividends, and investment returns", ()
    ),
    CategoryDefinition("rental", "Rental income", ()),
    CategoryDefinition("gifts", "Gifts, awards, and prizes", ()),
    CategoryDefinition("refunds", "Refunds and reimbursements", ()),
    CategoryDefinition("other", "Other income", ()),
)

INCOME_CATEGORY_BY_NAME: dict[str, CategoryDefinition] = {
    category.name: category for category in INCOME_CATEGORY_TAXONOMY
}

_INCOME_CATEGORY_ALIASES: dict[str, str] = {
    "paycheck": "salary",
    "pay check": "salary",
    "wages": "salary",
    "wage": "salary",
    "pay": "salary",
    "bonus": "salary",
    "stipend": "salary",
    "salary income": "salary",
    "consulting": "freelance",
    "consultancy": "freelance",
    "contract": "freelance",
    "contract work": "freelance",
    "side project": "freelance",
    "gig": "freelance",
    "gigs": "freelance",
    "freelance income": "freelance",
    "client payment": "business",
    "sales": "business",
    "revenue": "business",
    "business income": "business",
    "investment": "investments",
    "interest": "investments",
    "dividend": "investments",
    "dividends": "investments",
    "returns": "investments",
    "capital gains": "investments",
    "stocks": "investments",
    "mutual funds": "investments",
    "fd interest": "investments",
    "rent received": "rental",
    "rent income": "rental",
    "rental income": "rental",
    "gift": "gifts",
    "award": "gifts",
    "prize": "gifts",
    "lucky draw": "gifts",
    "refund": "refunds",
    "reimbursement": "refunds",
    "reimbursement received": "refunds",
    "cashback": "refunds",
    "cash back": "refunds",
    "cash-back": "refunds",
    "misc": "other",
    "miscellaneous": "other",
    "uncategorized": "other",
    "general": "other",
}


def _clean(raw: str) -> str:
    return " ".join(raw.strip().lower().split())


def normalize_category(raw: str) -> str:
    """Map a category or common alias to its canonical taxonomy name."""
    cleaned = _clean(raw)
    if not cleaned:
        raise ValidationError("Category must not be empty")
    canonical = _CATEGORY_ALIASES.get(cleaned, cleaned)
    if canonical not in CATEGORY_BY_NAME:
        valid = ", ".join(CATEGORY_BY_NAME)
        raise ValidationError(
            f"Unknown category {cleaned!r}. Use one of: {valid} "
            "(call get_categories for subcategories)."
        )
    return canonical


def normalize_subcategory(category: str, raw: str | None) -> str | None:
    """Validate/map a subcategory within its canonical category; blank clears it."""
    if raw is None:
        return None
    cleaned = _clean(raw)
    if not cleaned:
        return None
    canonical_category = normalize_category(category)
    aliases = _SUBCATEGORY_ALIASES.get(canonical_category, {})
    canonical = aliases.get(cleaned, cleaned)
    definition = CATEGORY_BY_NAME[canonical_category]
    if canonical not in definition.subcategories:
        valid = ", ".join(definition.subcategories)
        raise ValidationError(
            f"Unknown subcategory {cleaned!r} for category {canonical_category!r}. "
            f"Valid subcategories: {valid}."
        )
    return canonical


def category_catalog() -> list[CategoryCatalogEntry]:
    return [
        {
            "category": definition.name,
            "description": definition.description,
            "subcategories": list(definition.subcategories),
        }
        for definition in CATEGORY_TAXONOMY
    ]


def normalize_income_category(raw: str) -> str:
    """Map an income category or common alias to its canonical name."""
    cleaned = _clean(raw)
    if not cleaned:
        raise ValidationError("Income category must not be empty")
    canonical = _INCOME_CATEGORY_ALIASES.get(cleaned, cleaned)
    if canonical not in INCOME_CATEGORY_BY_NAME:
        valid = ", ".join(INCOME_CATEGORY_BY_NAME)
        raise ValidationError(
            f"Unknown income category {cleaned!r}. Use one of: {valid} "
            "(call get_income_categories for the full list)."
        )
    return canonical


def income_category_catalog() -> list[CategoryCatalogEntry]:
    return [
        {
            "category": definition.name,
            "description": definition.description,
            "subcategories": list(definition.subcategories),
        }
        for definition in INCOME_CATEGORY_TAXONOMY
    ]
