from __future__ import annotations

import pytest

from expense_tracker_mcp.domain.categories import (
    CATEGORY_BY_NAME,
    CATEGORY_TAXONOMY,
    INCOME_CATEGORY_BY_NAME,
    INCOME_CATEGORY_TAXONOMY,
    category_catalog,
    income_category_catalog,
    normalize_category,
    normalize_income_category,
    normalize_subcategory,
)
from expense_tracker_mcp.domain.errors import ValidationError


def test_taxonomy_names_and_subcategories_are_unique_and_consistent() -> None:
    names = [definition.name for definition in CATEGORY_TAXONOMY]
    assert names == list(CATEGORY_BY_NAME)
    assert len(names) == len(set(names))
    for definition in CATEGORY_TAXONOMY:
        assert definition.description
        assert definition.subcategories
        assert len(definition.subcategories) == len(set(definition.subcategories))
        for subcategory in definition.subcategories:
            assert subcategory == " ".join(subcategory.lower().split())


@pytest.mark.parametrize(
    "alias",
    [
        "food",
        "food & dining",
        "Dining",
        "eating out",
        "MEALS",
    ],
)
def test_food_aliases_map_to_canonical_food(alias: str) -> None:
    assert normalize_category(alias) == "food"


@pytest.mark.parametrize(
    ("category", "raw", "expected"),
    [
        ("food", "Restaurant", "restaurants"),
        ("food", "  GROCERY ", "groceries"),
        ("food", "swiggy", "food delivery"),
        ("food", "", None),
        ("food", "   ", None),
        ("transport", "Petrol", "fuel"),
        ("transport", "uber", "cab"),
        ("bills", "Wifi", "internet"),
        ("health", "Medicines", "pharmacy"),
        ("subscriptions", "OTT", "streaming"),
        ("travel", "Airfare", "flights"),
    ],
)
def test_normalize_subcategory_maps_aliases_within_category(
    category: str, raw: str, expected: str | None
) -> None:
    assert normalize_subcategory(category, raw) == expected


def test_normalize_subcategory_accepts_canonical_value_directly() -> None:
    assert normalize_subcategory("food", "food delivery") == "food delivery"
    assert normalize_subcategory("transport", "public transit") == "public transit"


def test_normalize_subcategory_rejects_wrong_category_and_unknown() -> None:
    with pytest.raises(ValidationError, match="Valid subcategories"):
        normalize_subcategory("food", "fuel")
    with pytest.raises(ValidationError, match="Valid subcategories"):
        normalize_subcategory("transport", "groceries")
    with pytest.raises(ValidationError, match="Unknown subcategory"):
        normalize_subcategory("food", "nonexistent")
    with pytest.raises(ValidationError, match="Unknown category"):
        normalize_subcategory("not-a-category", "other")


def test_normalize_subcategory_none_stays_none() -> None:
    assert normalize_subcategory("food", None) is None


def test_category_catalog_shape_matches_taxonomy() -> None:
    catalog = category_catalog()
    assert [entry["category"] for entry in catalog] == [
        definition.name for definition in CATEGORY_TAXONOMY
    ]
    food = next(entry for entry in catalog if entry["category"] == "food")
    assert food["description"] == CATEGORY_BY_NAME["food"].description
    assert "groceries" in food["subcategories"]
    assert "restaurants" in food["subcategories"]
    assert all(isinstance(entry["subcategories"], list) for entry in catalog)


def test_income_taxonomy_is_canonical_and_unique() -> None:
    names = [definition.name for definition in INCOME_CATEGORY_TAXONOMY]
    assert names == [
        "salary",
        "freelance",
        "business",
        "investments",
        "rental",
        "gifts",
        "refunds",
        "other",
    ]
    assert names == list(INCOME_CATEGORY_BY_NAME)
    assert len(names) == len(set(names))
    catalog = income_category_catalog()
    assert [entry["category"] for entry in catalog] == names
    assert all(entry["description"] for entry in catalog)
    assert all(entry["subcategories"] == [] for entry in catalog)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Salary ", "salary"),
        ("paycheck", "salary"),
        ("Wages", "salary"),
        ("freelance", "freelance"),
        ("consulting", "freelance"),
        ("side project", "freelance"),
        ("client payment", "business"),
        ("dividend", "investments"),
        ("FD Interest", "investments"),
        ("rent received", "rental"),
        ("prize", "gifts"),
        ("cashback", "refunds"),
        ("refund", "refunds"),
        ("misc", "other"),
    ],
)
def test_normalize_income_category_maps_aliases(raw: str, expected: str) -> None:
    assert normalize_income_category(raw) == expected


@pytest.mark.parametrize("raw", ["", "   "])
def test_normalize_income_category_rejects_blank(raw: str) -> None:
    with pytest.raises(ValidationError, match="Income category must not be empty"):
        normalize_income_category(raw)


@pytest.mark.parametrize("raw", ["food", "rent", "bonus-invalid", "x" * 65])
def test_normalize_income_category_rejects_unknown(raw: str) -> None:
    with pytest.raises(ValidationError, match="Unknown income category"):
        normalize_income_category(raw)
