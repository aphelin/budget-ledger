"""Currency symbols and signed amounts in model drafts."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from ledger import actions
from ledger.providers import base, fields, sanitizers
from ledger.schemas import DraftValues
from tests.ai.fakes import USER_ID, ScriptedLLM, empty_pool


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("R$", "BRL"),
        ("R$ 500,00", "BRL"),
        ("MX$", "MXN"),
        ("NT$", "TWD"),
        ("CAD$", "CAD"),
        ("CA$", "CAD"),
        ("C$", "CAD"),
        ("A$", "AUD"),
        ("HK$", "HKD"),
        ("US$", "USD"),
        ("CN¥", "CNY"),
        ("¥ RMB", "CNY"),
        ("$ CAD", "CAD"),
        ("₪", "ILS"),
        ("zł", "PLN"),
        ("$", "USD"),
        ("¥", "JPY"),
        ("dollars", "USD"),
    ],
)
def test_clean_currency_prefers_specific_symbols_over_bare_dollar_and_yen(raw, expected):
    assert fields._clean_currency(raw) == expected


def test_clean_currency_returns_none_for_ambiguous_or_unsupported_symbols():
    assert fields._clean_currency("kr") is None
    assert fields._clean_currency("BR$") is None
    assert fields._clean_currency("VND") is None


def test_lenient_parse_keeps_brazilian_real_instead_of_usd():
    parsed = base._parse_structured(
        DraftValues,
        json.dumps(
            {
                "direction": "expense",
                "counterparty": "Loja Central",
                "amount": "500,00",
                "currency": "R$",
                "issued_on": "2026-05-01",
            }
        ),
    )
    assert (parsed.currency, parsed.amount) == ("BRL", Decimal("500.00"))


class _DraftLLM(ScriptedLLM):
    def __init__(self, currency: str | None, amount: str = "500.00") -> None:
        super().__init__()
        self.currency = currency
        self.amount = Decimal(amount)

    def structured(self, schema, system, text):
        return DraftValues(
            direction="expense",
            status="paid",
            counterparty="Vendor",
            amount=self.amount,
            currency=self.currency,
            issued_on=date(2026, 5, 1),
            paid_on=date(2026, 5, 1),
        )


@pytest.mark.parametrize(
    ("document", "model_currency", "expected"),
    [
        ("Loja Central\nTotal: R$ 500,00\n", "USD", "BRL"),
        ("Taqueria\nTotal: $500.00\nAll prices in MXN\n", "USD", "MXN"),
        ("Invoice 1001\nCurrency: CAD\nTotal: $500.00\n", "USD", "CAD"),
        ("Currency: AUD\nAmount due $500.00\n", "USD", "AUD"),
        ("Night market\nTotal: NT$500\n", "USD", "TWD"),
        ("Shanghai Tea House\nTotal: ¥500 RMB\n", "JPY", "CNY"),
        ("Wissol\nTotal: GEL 500.00\n", "USD", "GEL"),
        ("Wissol\n500.00GEL\n", "USD", "GEL"),
        ("Lojas Centro\nValores em R$\nTotal 500,00\n", "USD", "BRL"),
        ("Corner Cafe\nTotal: $500.00\n", "USD", "USD"),
        ("AMD Ryzen 7 CPU\nTotal: $500.00\n", "USD", "USD"),
        ("Hotel\nTotal: 500.00 EUR (approx. 540.00 USD)\n", "USD", "EUR"),
        ("Hotel\nTotal: 500.00 EUR (approx. 540.00 USD)\n", "GBP", "EUR"),
        ("Invoice\nSubtotal 500.00 EUR\nTotal 500.00 USD\n", "GBP", None),
        ("Vendor: Acme\nAmount: 500.00\n", "USD", "USD"),
    ],
)
def test_extract_grounds_currency_in_what_the_document_names(document, model_currency, expected):
    assert _DraftLLM(model_currency).extract(document).currency == expected


@pytest.mark.parametrize(
    ("document", "amount"),
    [
        ("WALGREENS\nSHOWER GEL 4.99\nTOTAL $4.99\n", "4.99"),
        ("WALGREENS\nSHOWER GEL 4.99\nTOTAL 4.99\n", "4.99"),
        ("Total $12.99\nCVS SHOWER GEL 2 PK\n", "12.99"),
        ("AMD 9800X3D 8-Core Processor 479.00\nOrder total: $479.00\n", "479.00"),
        ("CAD 3D modelling services 1200.00\nTotal due $1,200.00\n", "1200.00"),
        ("TRY 2 FOR $5 promo\nTotal $5.00\n", "5.00"),
        ("Total: $540.00 (approx. 500.00 EUR)\n", "540.00"),
        ("Amount charged: $45.00\nReference rate 1 EUR = 1.08\n", "45.00"),
    ],
)
def test_iso_looking_words_and_converted_amounts_never_replace_the_model_currency(
    document, amount
):
    assert _DraftLLM("USD", amount).extract(document).currency == "USD"


@pytest.mark.parametrize(
    "document",
    [
        "Foreign currency: EUR 45.00\nCharged to card: $48.60\n",
        "Original currency: EUR\nOriginal amount: 45.00\nAmount charged: $48.60\n",
    ],
)
def test_a_foreign_original_never_relabels_the_dollar_charge(document):
    assert _DraftLLM("USD", "48.60").extract(document).currency == "USD"


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ("Invoice 1001\nCurrency: CAD\nTotal: $48.60", "CAD"),
        ("Currency: AUD\nAmount due $48.60", "AUD"),
        ("Foreign currency: EUR 45.00\nCharged to card: $48.60\n", "USD"),
        ("Original currency: EUR\nOriginal amount: 45.00\nAmount charged: $48.60\n", "USD"),
    ],
)
def test_a_currency_label_corrects_a_bare_dollar_unless_it_describes_a_foreign_original(
    document, expected
):
    draft = DraftValues(currency="USD", amount=Decimal("48.60"))

    assert fields._ground_draft_currency(draft, document).currency == expected


def test_clean_amount_keeps_the_sign_of_credits():
    assert fields._clean_amount("-45.00") == Decimal("-45.00")
    assert fields._clean_amount("-0.001") is None


def test_negative_amount_never_silently_becomes_an_expense():
    credit_note = {
        "direction": "expense",
        "status": "paid",
        "counterparty": "Acorn Hosting",
        "category": "hosting",
        "amount": "-45.00",
        "currency": "EUR",
        "paid_on": "2026-05-09",
    }
    sanitized = sanitizers._sanitize_draft_payload(credit_note)
    assert sanitized["amount"] == Decimal("45.00")
    assert sanitized["direction"] is None

    refund = sanitizers._sanitize_draft_payload({**credit_note, "category": "refund"})
    assert (refund["amount"], refund["direction"]) == (Decimal("45.00"), "income")

    charge = sanitizers._sanitize_draft_payload({**credit_note, "amount": "45.00"})
    assert (charge["amount"], charge["direction"]) == (Decimal("45.00"), "expense")


@pytest.mark.parametrize(
    ("command", "currency", "counterparty"),
    [
        ("Add R$50 expense at Loja Central", "BRL", "Loja Central"),
        ("add a Netflix subscription MX$199 monthly", "MXN", "Netflix"),
        ("Set groceries budget to C$400", "CAD", None),
        ("Add $50 expense at Corner Cafe", "USD", "Corner Cafe"),
    ],
)
def test_chat_commands_read_prefixed_dollar_symbols(command, currency, counterparty):
    reply = actions.plan_proposed_action(
        empty_pool(), command, "2026-12", currency="GEL", user_id=USER_ID,
    )
    action = reply["proposed_actions"][0]
    assert action["currency"] == currency
    assert action["counterparty"] == counterparty


def test_model_action_arguments_map_currency_symbols():
    for raw, expected in (("R$", "BRL"), ("$", "USD"), ("ZZZ", "ZZZ"), ("kr", None)):
        args = actions.normalize_action_plan_args({"action_type": "create_entry", "currency": raw})
        assert args["currency"] == expected
