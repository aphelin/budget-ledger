from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from ledger import auth, cadence, db, fx
from ledger.config import Settings
from ledger.schemas import CategoryBudget, DraftValues, Subscription
from ledger.subscriptions.repository import summarize_subscriptions
from tests.core.test_api_and_db import _client_with_state


def _draft(amount: str, currency: str) -> DraftValues:
    return DraftValues(
        direction="expense",
        status="paid",
        counterparty="Tokyo Electric",
        description="Electricity",
        category="utilities",
        amount=Decimal(amount),
        currency=currency,
        issued_on="2026-12-01",
        paid_on="2026-12-01",
    )


def test_conversion_divides_once_instead_of_multiplying_by_the_rounded_rate():
    # The 6-decimal KRW->GBP display rate (0.000575) would give 57500.00.
    assert fx.convert_amount(Decimal("100000000.00"), "KRW", "GBP") == Decimal("57480.31")
    assert fx.convert_amount(Decimal("10000000"), "JPY", "GBP") == Decimal("52755.91")
    assert fx.rate_between("KRW", "GBP") == Decimal("0.000575")


def test_half_cents_round_half_up_like_postgres_round():
    # 1.50 GBP is exactly 1.905 USD; banker's rounding would give 1.90.
    assert fx.convert_amount(Decimal("1.50"), "GBP", "USD") == Decimal("1.91")
    amount, rate = fx.safe_rate_and_convert(Decimal("1.50"), "GBP", "USD")
    assert (amount, rate) == (Decimal("1.91"), Decimal("1.270000"))


@pytest.mark.parametrize("currency", ["JPY", "KRW"])
def test_zero_decimal_currencies_convert_to_whole_units(currency):
    converted = fx.convert_amount(Decimal("10.00"), "USD", currency)
    assert converted == converted.to_integral_value()
    assert converted.as_tuple().exponent == 0
    assert fx.convert_amount(Decimal("10.00"), "USD", "JPY") == Decimal("1493")
    assert fx.safe_rate_and_convert(Decimal("1.00"), "XYZ", currency)[0].as_tuple().exponent == 0


def test_two_decimal_currencies_keep_cents():
    assert fx.convert_amount(Decimal("10.00"), "USD", "EUR") == Decimal("9.26")
    assert fx.convert_amount(Decimal("1492.54"), "JPY", "JPY") == Decimal("1493")
    assert fx.convert_amount(Decimal("17.99"), "USD", "USD") == Decimal("17.99")
    assert fx.minor_unit("huf") == 2
    assert fx.minor_unit("jpy") == 0


def test_confirmed_amount_uses_the_currency_minor_unit():
    assert _draft("1492.54", "JPY").confirmed().amount == Decimal("1493")
    assert _draft("1492.50", "KRW").confirmed().amount == Decimal("1493")
    assert _draft("17.99", "USD").confirmed().amount == Decimal("17.99")
    assert _draft("17.9", "EUR").confirmed().amount == Decimal("17.90")
    with pytest.raises(ValueError, match="rounds to zero in JPY"):
        _draft("0.40", "JPY").confirmed()


def test_fx_payload_lists_minor_units_for_every_supported_currency():
    payload = fx.fx_payload("usd")
    assert set(payload["minor_units"]) == set(fx.RATES_TO_USD)
    assert payload["minor_units"]["JPY"] == 0
    assert payload["minor_units"]["KRW"] == 0
    assert payload["minor_units"]["EUR"] == 2


def test_an_amount_that_rounds_past_the_stored_maximum_is_refused():
    # numeric(11, 2) holds 999999999.99; half-up rounding to whole yen would overflow it.
    with pytest.raises(ValueError, match="above the largest storable amount"):
        _draft("999999999.50", "JPY").confirmed()
    assert _draft("999999999.49", "JPY").confirmed().amount == Decimal("999999999")
    assert _draft("999999999.99", "USD").confirmed().amount == Decimal("999999999.99")


def test_budgets_are_stored_in_the_base_currency_minor_unit():
    saved: list[tuple] = []
    conn = SimpleNamespace(
        execute=lambda sql, params=None: saved.append(params) or SimpleNamespace()
    )
    budgets = [
        CategoryBudget(category="Groceries", monthly_limit=Decimal("1500.50")),
        CategoryBudget(category="fuel", monthly_limit=Decimal("800")),
    ]

    stored = db.replace_budgets(conn, budgets, currency="JPY", user_id=auth.DEMO_USER_ID)

    assert stored == [
        {"category": "fuel", "monthly_limit": "800"},
        {"category": "groceries", "monthly_limit": "1501"},
    ]
    assert [params[2] for params in saved if params and len(params) == 3] == [
        Decimal("800"),
        Decimal("1501"),
    ]
    with pytest.raises(ValueError, match="rounds to zero in JPY"):
        db.replace_budgets(
            conn,
            [CategoryBudget(category="tips", monthly_limit=Decimal("0.40"))],
            currency="JPY",
            user_id=auth.DEMO_USER_ID,
        )


def test_budgets_that_cannot_be_shown_in_the_base_currency_are_left_out(caplog):
    # Saved under another base currency: 0.40 rounds to zero yen and the other to 10^9.
    rows = [
        {"category": "coffee", "monthly_limit": Decimal("0.40")},
        {"category": "fuel", "monthly_limit": Decimal("800.00")},
        {"category": "house", "monthly_limit": Decimal("999999999.50")},
    ]
    conn = SimpleNamespace(execute=lambda sql, params=None: SimpleNamespace(fetchall=lambda: rows))

    assert db.list_budgets(conn, currency="JPY", user_id=auth.DEMO_USER_ID) == [
        {"category": "fuel", "monthly_limit": "800"}
    ]
    assert db.list_budgets(conn, currency="USD", user_id=auth.DEMO_USER_ID) == [
        {"category": "coffee", "monthly_limit": "0.40"},
        {"category": "fuel", "monthly_limit": "800.00"},
        {"category": "house", "monthly_limit": "999999999.50"},
    ]
    assert "Hiding the coffee budget" in caplog.text


def test_budget_api_refuses_a_limit_that_rounds_to_zero():
    client, _app = _client_with_state(
        settings=Settings(_env_file=None, llm_provider="fixture", currency="KRW")
    )

    response = client.put(
        "/api/budgets", json={"budgets": [{"category": "tips", "monthly_limit": "0.30"}]}
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "The amount rounds to zero in KRW."


def _weekly_subscription(**overrides) -> Subscription:
    values = {
        "id": "8f0e7a6c-2b1d-4c3e-9f8a-7b6c5d4e3f2a",
        "direction": "expense",
        "status": "active",
        "counterparty": "Bento Box",
        "description": "Weekly lunch",
        "category": "dining",
        "amount": Decimal("1493"),
        "currency": "JPY",
        "base_amount": Decimal("1493"),
        "base_currency": "JPY",
        "fx_rate": Decimal("1"),
        "monthly_equivalent": Decimal("6470"),
        "cadence_unit": "week",
        "cadence_interval": 1,
        "cadence_label": "Weekly",
        "schedule_summary": "Charged weekly",
        "start_on": date(2026, 1, 1),
        "next_charge_on": date(2026, 12, 20),
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    return Subscription.model_validate(values | overrides)


def test_subscription_run_rates_round_to_the_base_currency_minor_unit():
    assert cadence.monthly_equivalent_amount(
        Decimal("1000"), "week", 1, currency="JPY"
    ) == Decimal("4333")
    assert cadence.annual_equivalent_amount(
        Decimal("980"), "month", 1, currency="KRW"
    ) == Decimal("11760")
    # Half-up like every other money path: 1.005 is a tie that banker's rounding sends down.
    assert (
        cadence.monthly_equivalent_amount(Decimal("12.06"), "year", 1, currency="USD")
        == Decimal("1.01")
    )

    summary = summarize_subscriptions(
        [_weekly_subscription()], currency="JPY", today=date(2026, 12, 16)
    )
    assert summary.monthly_recurring_expenses.as_tuple().exponent == 0
    assert summary.annual_recurring_expenses == Decimal("77636")
    assert summary.upcoming_30d_total == Decimal("5972")


def test_upcoming_charges_are_the_same_before_and_after_due_cycles_are_billed():
    today = date(2026, 12, 16)
    billed = _weekly_subscription(next_charge_on=date(2026, 12, 23), last_charged_on=today)
    # The same subscription before the billing run: two cycles are due and not billed yet.
    unbilled = _weekly_subscription(next_charge_on=date(2026, 12, 9))

    before = summarize_subscriptions([unbilled], currency="JPY", today=today)
    after = summarize_subscriptions([billed], currency="JPY", today=today)

    assert before == after
    assert after.upcoming_count == 1
    assert after.upcoming_30d_total == Decimal("1493") * 4
