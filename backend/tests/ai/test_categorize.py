"""Regression tests for deterministic categorization and UI taxonomy parity."""

import pytest

from ledger.categorize import (
    _GENERIC_CATEGORIES,
    ALL_CATEGORIES,
    UI_SUBCATEGORIES,
    infer_category,
)


def test_income_is_not_generic_and_preserves_explicit_income_category():
    assert "income" not in _GENERIC_CATEGORIES
    assert infer_category("Uber", "Driver payout", "income", existing="income") == "income"
    assert infer_category("Acme Corp", "Misc deposit", "income", existing="income") == "income"


@pytest.mark.parametrize(
    ("counterparty", "description"),
    [
        ("Uber", "Driver payout"),
        ("Amazon", "Affiliate earnings"),
        ("Starbucks", "Partner bonus"),
        ("Shell", "Partner rebate credit"),
    ],
)
def test_income_direction_never_runs_expense_keyword_patterns(counterparty, description):
    result = infer_category(counterparty, description, "income", existing=None)
    assert result not in {"transport", "shopping", "dining", "fuel"}


def test_income_patterns_still_classify_income_entries():
    assert infer_category("Acme Corp", "May payroll salary", "income", None) == "salary"
    assert infer_category("Stripe", "Customer refund cashback", "income", None) == "refund"
    assert infer_category("Vanguard", "Quarterly dividend payout", "income", None) == "dividends"
    assert infer_category("Uber", "Ride refund", "income", None) == "refund"


def test_all_49_ui_taxonomy_subcategories_are_registered_and_preserved():
    assert len(ALL_CATEGORIES) == 49
    for sub_id in UI_SUBCATEGORIES:
        assert infer_category("Some Vendor", "Some item", "expense", existing=sub_id) == sub_id

    # Spot-check UI subcategories that previously collapsed via _CATEGORY_SYNONYMS.
    for sub_id in (
        "takeout",
        "bakery",
        "drinks",
        "internet",
        "maintenance",
        "home_insurance",
        "parking",
        "vehicle_service",
        "auto_insurance",
        "pharmacy",
        "fitness",
        "dental_vision",
        "wellness",
        "clothing",
        "home_goods",
        "gifts",
        "personal_care",
        "pets",
        "ai_apis",
        "domains",
        "streaming",
        "events",
        "hobbies",
        "taxes_fees",
        "marketing",
        "dividends",
    ):
        assert infer_category("Vendor", "Desc", "expense", existing=sub_id) == sub_id
