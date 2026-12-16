"""Tests for AI Copilot subscription actions, subscription Q&A, and recurring receipt detection."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from ledger import actions, ask
from ledger.actions import matchers
from ledger.config import Settings
from ledger.providers import (
    FixtureEmbedder,
    FixtureProvider,
    Narrative,
    ToolCall,
    detect_recurring_metadata,
    sanitizers,
)
from ledger.schemas import Answer, DraftValues, ledger_today
from tests.ai.fakes import USER_ID, ScriptedLLM, empty_pool

EXAMPLES_DIR = Path(__file__).resolve().parents[3] / "examples"

NETFLIX_ID = str(uuid4())
ADOBE_ID = str(uuid4())
FIGMA_ID = str(uuid4())
SPOTIFY_ID = str(uuid4())
GYM_ID = str(uuid4())
CLOUDFLARE_ID = str(uuid4())
OREILLY_ID = str(uuid4())
ADOBE_ENTRY_ID = str(uuid4())
DOC_ID = str(uuid4())


def _sample_subscriptions_response() -> dict:
    now_iso = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc).isoformat()
    subs = [
        {
            "id": NETFLIX_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "active",
            "counterparty": "Netflix",
            "description": "Netflix Standard 4K monthly plan",
            "category": "entertainment",
            "amount": "17.99",
            "currency": "USD",
            "base_amount": "17.99",
            "base_currency": "USD",
            "fx_rate": "1.000000",
            "monthly_equivalent": "17.99",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 16th",
            "billing_day": 16,
            "billing_month": None,
            "start_on": "2026-02-16",
            "next_charge_on": "2026-12-16",
            "last_charged_on": "2026-11-16",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 10,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": ADOBE_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "active",
            "counterparty": "Adobe",
            "description": "Adobe Creative Cloud All Apps",
            "category": "software",
            "amount": "62.49",
            "currency": "USD",
            "base_amount": "62.49",
            "base_currency": "USD",
            "fx_rate": "1.000000",
            "monthly_equivalent": "62.49",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 19th",
            "billing_day": 19,
            "billing_month": None,
            "start_on": "2026-10-19",
            "next_charge_on": "2026-12-19",
            "last_charged_on": "2026-11-19",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 2,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": SPOTIFY_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "active",
            "counterparty": "Spotify",
            "description": "Spotify Duo music streaming",
            "category": "entertainment",
            "amount": "14.99",
            "currency": "USD",
            "base_amount": "14.99",
            "base_currency": "USD",
            "fx_rate": "1.000000",
            "monthly_equivalent": "14.99",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 4th",
            "billing_day": 4,
            "billing_month": None,
            "start_on": "2026-01-04",
            "next_charge_on": "2027-01-04",
            "last_charged_on": "2026-12-04",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 12,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": CLOUDFLARE_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "active",
            "counterparty": "Cloudflare",
            "description": "Annual domain registration and DNS",
            "category": "hosting",
            "amount": "120.00",
            "currency": "USD",
            "base_amount": "120.00",
            "base_currency": "USD",
            "fx_rate": "1.000000",
            "monthly_equivalent": "10.00",
            "cadence_unit": "year",
            "cadence_interval": 1,
            "cadence_label": "Yearly · Oct 4",
            "schedule_summary": "Charged every 4th of October",
            "billing_day": 4,
            "billing_month": 10,
            "start_on": "2025-10-04",
            "next_charge_on": "2027-10-04",
            "last_charged_on": "2026-10-04",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 2,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": FIGMA_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "paused",
            "counterparty": "Figma",
            "description": "Figma Professional design seat",
            "category": "design",
            "amount": "15.00",
            "currency": "USD",
            "base_amount": "15.00",
            "base_currency": "USD",
            "fx_rate": "1.000000",
            "monthly_equivalent": "15.00",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 10th",
            "billing_day": 10,
            "billing_month": None,
            "start_on": "2026-06-10",
            "next_charge_on": "2026-11-10",
            "last_charged_on": "2026-10-10",
            "end_on": None,
            "paused_at": now_iso,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 5,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": GYM_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "active",
            "counterparty": "FitClub Gym",
            "description": "All-access gym and pool membership",
            "category": "health",
            "amount": "55.00",
            "currency": "GBP",
            "base_amount": "69.85",
            "base_currency": "USD",
            "fx_rate": "1.270000",
            "monthly_equivalent": "69.85",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 21st",
            "billing_day": 21,
            "billing_month": None,
            "start_on": "2026-05-21",
            "next_charge_on": "2026-12-21",
            "last_charged_on": "2026-11-21",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": None,
            "notes": None,
            "charge_count": 7,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
        {
            "id": OREILLY_ID,
            "source_document_id": None,
            "direction": "expense",
            "status": "cancelled",
            "counterparty": "O'Reilly",
            "description": "O'Reilly learning membership",
            "category": "education",
            "amount": "49.00",
            "currency": "GBP",
            "base_amount": "62.23",
            "base_currency": "USD",
            "fx_rate": "1.270000",
            "monthly_equivalent": "62.23",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "cadence_label": "Monthly",
            "schedule_summary": "Charged monthly on the 14th",
            "billing_day": 14,
            "billing_month": None,
            "start_on": "2026-02-14",
            "next_charge_on": "2026-10-14",
            "last_charged_on": "2026-09-14",
            "end_on": None,
            "paused_at": None,
            "cancelled_at": now_iso,
            "notes": None,
            "charge_count": 8,
            "created_at": now_iso,
            "updated_at": now_iso,
        },
    ]
    return {
        "summary": {
            "currency": "USD",
            "active_count": 5,
            "paused_count": 1,
            "cancelled_count": 1,
            "monthly_recurring_expenses": "175.32",
            "monthly_recurring_income": "0.00",
            "annual_recurring_expenses": "2103.84",
            "upcoming_30d_total": "165.32",
            "upcoming_count": 4,
        },
        "subscriptions": subs,
    }


def _sample_ledger_summary() -> dict:
    return {
        "month": "2026-12",
        "start_date": "2026-12-01",
        "end_date": "2026-12-31",
        "range_label": "December 2026",
        "currency": "USD",
        "income": "4000.00",
        "expenses": "180.00",
        "open_income": "0.00",
        "open_expenses": "62.49",
        "entries": [
            {
                "id": ADOBE_ENTRY_ID,
                "document_id": DOC_ID,
                "counterparty": "Adobe",
                "reference": "ADB-2026-12",
                "direction": "expense",
                "status": "open",
                "category": "software",
                "amount": "62.49",
                "currency": "USD",
                "base_amount": "62.49",
                "base_currency": "USD",
                "issued_on": "2026-12-03",
                "paid_on": None,
                "description": "Creative Cloud invoice",
                "evidence": None,
            }
        ],
    }


def _patch_all(monkeypatch):
    full = _sample_subscriptions_response()
    # No sample cycle is due by this date, so every answer shows the sample's stored dates.
    monkeypatch.setattr(ask, "ledger_today", lambda: date(2026, 12, 15))

    def _fake_list_subs(pool, *, currency="USD", status=None, query=None, user_id=None, **kwargs):
        assert not kwargs.get("materialize"), "reading subscriptions must not bill them"
        items = list(full["subscriptions"])
        if status is not None:
            items = [s for s in items if s["status"] == status]
        if query:
            needle = query.lower()
            items = [
                s
                for s in items
                if needle in s["counterparty"].lower() or needle in s["description"].lower()
            ]
        return {"summary": full["summary"], "subscriptions": items}

    summary = _sample_ledger_summary()
    monkeypatch.setattr(matchers, "list_subscriptions", _fake_list_subs)
    monkeypatch.setattr(ask, "list_subscriptions", _fake_list_subs)
    monkeypatch.setattr(matchers, "summarize", Mock(return_value=summary))
    monkeypatch.setattr(matchers, "summarize_range", Mock(return_value=summary))
    monkeypatch.setattr(matchers, "summarize_all_time", Mock(return_value=summary))
    monkeypatch.setattr(ask, "summarize", Mock(return_value=summary))
    monkeypatch.setattr(ask, "summarize_range", Mock(return_value=summary))
    monkeypatch.setattr(ask, "summarize_all_time", Mock(return_value=summary))
    return full


# ---------------------------------------------------------------------------
# 1. All 6 AI Copilot Subscription Actions (deterministic + LLM + Fixture)
# ---------------------------------------------------------------------------


def test_create_subscription_deterministic_variants(monkeypatch):
    _patch_all(monkeypatch)

    netflix = actions.plan_proposed_action(
        empty_pool(), "add a Netflix subscription $15.99 monthly on the 4th", "2026-12",
        user_id=USER_ID,
    )
    assert netflix is not None
    Answer.model_validate(netflix)
    act = netflix["proposed_actions"][0]
    assert act["action_type"] == "create_subscription"
    assert act["counterparty"] == "Netflix"
    assert act["amount"] == "15.99"
    assert act["currency"] == "USD"
    assert act["category"] == "entertainment"
    assert act["cadence_unit"] == "month"
    assert act["cadence_interval"] == 1
    assert act["billing_day"] == 4
    assert act["billing_month"] is None
    assert act["cadence_label"] == "Monthly"
    assert act["schedule_summary"] == "Charged monthly on the 4th"
    assert act["monthly_equivalent"] == "15.99"
    assert act["subscription_status"] == "active"
    assert act["next_charge_on"] is not None

    domain = actions.plan_proposed_action(
        empty_pool(), "add a domain charge $24 every year on October 4", "2026-12",
        user_id=USER_ID,
    )
    assert domain is not None
    Answer.model_validate(domain)
    d_act = domain["proposed_actions"][0]
    assert d_act["action_type"] == "create_subscription"
    assert d_act["counterparty"] == "Domain"
    assert d_act["amount"] == "24.00"
    assert d_act["currency"] == "USD"
    assert d_act["category"] == "hosting"
    assert d_act["cadence_unit"] == "year"
    assert d_act["cadence_interval"] == 1
    assert d_act["billing_day"] == 4
    assert d_act["billing_month"] == 10
    assert d_act["cadence_label"] == "Yearly · Oct 4"
    assert d_act["schedule_summary"] == "Charged every 4th of October"
    assert d_act["monthly_equivalent"] == "2.00"

    figma = actions.plan_proposed_action(
        empty_pool(), "charge Figma $45 every 3 months", "2026-12",
        user_id=USER_ID,
    )
    assert figma is not None
    Answer.model_validate(figma)
    f_act = figma["proposed_actions"][0]
    assert f_act["action_type"] == "create_subscription"
    assert f_act["counterparty"] == "Figma"
    assert f_act["amount"] == "45.00"
    assert f_act["cadence_unit"] == "month"
    assert f_act["cadence_interval"] == 3
    assert f_act["cadence_label"] == "Every 3 months"
    assert f_act["monthly_equivalent"] == "15.00"

    income_sub = actions.plan_proposed_action(
        empty_pool(), "add $500 monthly retainer income from Acme", "2026-12",
        user_id=USER_ID,
    )
    assert income_sub is not None
    i_act = income_sub["proposed_actions"][0]
    assert i_act["action_type"] == "create_subscription"
    assert i_act["direction"] == "income"
    assert i_act["counterparty"] == "Acme"
    assert i_act["amount"] == "500.00"


def test_update_subscription_cadence_price_day_and_quarterly(monkeypatch):
    _patch_all(monkeypatch)

    # 1. "change Figma to yearly"
    figma_yr = actions.plan_proposed_action(
        empty_pool(), "change Figma to yearly", "2026-12", user_id=USER_ID,
    )
    assert figma_yr is not None
    Answer.model_validate(figma_yr)
    a1 = figma_yr["proposed_actions"][0]
    assert a1["action_type"] == "update_subscription"
    assert a1["subscription_id"] == FIGMA_ID
    assert a1["cadence_unit"] == "year"
    assert a1["cadence_interval"] == 1
    assert a1["previous_cadence_label"] == "Monthly"
    assert a1["cadence_label"].startswith("Yearly")
    assert a1["monthly_equivalent"] == "1.25"
    assert "Cadence: Monthly -> Yearly" in a1["change_summary"]
    assert "Annual impact:" in a1["change_summary"]

    # 2. "make Adobe charge every 3 months"
    adobe_3m = actions.plan_proposed_action(
        empty_pool(), "make Adobe charge every 3 months", "2026-12", user_id=USER_ID,
    )
    assert adobe_3m is not None
    a2 = adobe_3m["proposed_actions"][0]
    assert a2["action_type"] == "update_subscription"
    assert a2["subscription_id"] == ADOBE_ID
    assert a2["cadence_unit"] == "month"
    assert a2["cadence_interval"] == 3
    assert a2["cadence_label"] == "Every 3 months"
    assert a2["previous_cadence_label"] == "Monthly"
    assert a2["monthly_equivalent"] == "20.83"

    # 3. "update Netflix to $22.99"
    netflix_price = actions.plan_proposed_action(
        empty_pool(), "update Netflix to $22.99", "2026-12", user_id=USER_ID,
    )
    assert netflix_price is not None
    a3 = netflix_price["proposed_actions"][0]
    assert a3["action_type"] == "update_subscription"
    assert a3["subscription_id"] == NETFLIX_ID
    assert a3["amount"] == "22.99"
    assert a3["previous_amount"] == "17.99"
    assert a3["monthly_equivalent"] == "22.99"
    assert "$17.99 -> $22.99" in a3["change_summary"]
    assert "+$60.00/yr" in a3["change_summary"]

    # 4. "move Spotify billing day to the 15th"
    spotify_day = actions.plan_proposed_action(
        empty_pool(), "move Spotify billing day to the 15th", "2026-12",
        user_id=USER_ID,
    )
    assert spotify_day is not None
    a4 = spotify_day["proposed_actions"][0]
    assert a4["action_type"] == "update_subscription"
    assert a4["subscription_id"] == SPOTIFY_ID
    assert a4["billing_day"] == 15
    assert a4["cadence_unit"] == "month"
    assert "Billing day: 4 -> 15" in a4["change_summary"]
    assert "Monthly -> Monthly" not in a4["change_summary"]

    # 5. "switch gym to quarterly"
    gym_q = actions.plan_proposed_action(
        empty_pool(), "switch gym to quarterly", "2026-12", user_id=USER_ID,
    )
    assert gym_q is not None
    a5 = gym_q["proposed_actions"][0]
    assert a5["action_type"] == "update_subscription"
    assert a5["subscription_id"] == GYM_ID
    assert a5["counterparty"] == "FitClub Gym"
    assert a5["cadence_unit"] == "month"
    assert a5["cadence_interval"] == 3
    assert a5["cadence_label"] == "Every 3 months"


def test_cancel_pause_resume_delete_subscription_and_guards(monkeypatch):
    _patch_all(monkeypatch)

    # Cancel Netflix
    cancel_nf = actions.plan_proposed_action(
        empty_pool(), "cancel my Netflix subscription", "2026-12", user_id=USER_ID,
    )
    assert cancel_nf is not None
    Answer.model_validate(cancel_nf)
    c1 = cancel_nf["proposed_actions"][0]
    assert c1["action_type"] == "cancel_subscription"
    assert c1["subscription_id"] == NETFLIX_ID
    assert c1["subscription_status"] == "cancelled"
    assert "Frees $215.88/yr" in c1["change_summary"]

    # Stop Spotify renewal
    stop_sp = actions.plan_proposed_action(
        empty_pool(), "stop Spotify renewal", "2026-12", user_id=USER_ID,
    )
    assert stop_sp is not None
    assert stop_sp["proposed_actions"][0]["action_type"] == "cancel_subscription"
    assert stop_sp["proposed_actions"][0]["subscription_id"] == SPOTIFY_ID

    # Already cancelled guard
    already_c = actions.plan_proposed_action(
        empty_pool(), "cancel O'Reilly", "2026-12", user_id=USER_ID,
    )
    assert already_c is not None
    assert already_c["proposed_actions"] == []
    assert "already cancelled" in already_c["answer"].lower()

    # Pause gym
    pause_gym = actions.plan_proposed_action(
        empty_pool(), "pause my gym subscription", "2026-12", user_id=USER_ID,
    )
    assert pause_gym is not None
    p1 = pause_gym["proposed_actions"][0]
    assert p1["action_type"] == "pause_subscription"
    assert p1["subscription_id"] == GYM_ID
    assert p1["subscription_status"] == "paused"
    assert "Active -> Paused" in p1["change_summary"]

    # Already paused guard (Figma is paused)
    already_p = actions.plan_proposed_action(
        empty_pool(), "pause Figma", "2026-12", user_id=USER_ID,
    )
    assert already_p is not None
    assert already_p["proposed_actions"] == []
    assert "already paused" in already_p["answer"].lower()

    # Resume Figma (paused -> active, advances stale next_charge_on >= today)
    resume_fg = actions.plan_proposed_action(
        empty_pool(), "resume Figma", "2026-12", user_id=USER_ID,
    )
    assert resume_fg is not None
    r1 = resume_fg["proposed_actions"][0]
    assert r1["action_type"] == "resume_subscription"
    assert r1["subscription_id"] == FIGMA_ID
    assert r1["subscription_status"] == "active"
    assert date.fromisoformat(r1["next_charge_on"]) >= ledger_today()

    # Already active guard
    already_a = actions.plan_proposed_action(
        empty_pool(), "resume Netflix", "2026-12", user_id=USER_ID,
    )
    assert already_a is not None
    assert already_a["proposed_actions"] == []
    assert "already active" in already_a["answer"].lower()

    # Delete Adobe subscription vs Delete Adobe entry
    del_sub = actions.plan_proposed_action(
        empty_pool(), "delete my Adobe subscription", "2026-12", user_id=USER_ID,
    )
    assert del_sub is not None
    d1 = del_sub["proposed_actions"][0]
    assert d1["action_type"] == "delete_subscription"
    assert d1["subscription_id"] == ADOBE_ID

    del_entry = actions.plan_proposed_action(
        empty_pool(), "Delete Adobe entry", "2026-12", user_id=USER_ID,
    )
    assert del_entry is not None
    assert del_entry["proposed_actions"][0]["action_type"] == "delete_entry"
    assert del_entry["proposed_actions"][0]["entry_id"] == ADOBE_ENTRY_ID


def test_subscription_actions_end_to_end_via_fixture_and_llm_providers(monkeypatch):
    _patch_all(monkeypatch)
    fixture_settings = Settings(_env_file=None, llm_provider="fixture", currency="USD")

    # End-to-end through ask.answer_question with FixtureProvider for all 6 action types
    prompts_and_types = [
        ("add a Netflix subscription $15.99 monthly on the 4th", "create_subscription"),
        ("change Figma to yearly", "update_subscription"),
        ("pause my gym subscription", "pause_subscription"),
        ("resume Figma", "resume_subscription"),
        ("cancel my Netflix subscription", "cancel_subscription"),
        ("delete my Adobe subscription", "delete_subscription"),
    ]
    for prompt, expected_type in prompts_and_types:
        reply = ask.answer_question(
            empty_pool(),
            fixture_settings,
            FixtureProvider(),
            FixtureEmbedder(),
            prompt,
            "2026-12",
            user_id=USER_ID,
        )
        validated = Answer.model_validate(reply)
        assert len(validated.proposed_actions) == 1, prompt
        assert validated.proposed_actions[0].action_type == expected_type, prompt

    # LLM tool call normalization (quarterly + October month name)
    class SubscriptionLLMProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            assert any(t.name == "propose_ledger_action" for t in tools)
            assert any(t.name == "list_subscriptions" for t in tools)
            return [
                ToolCall(
                    "propose_ledger_action",
                    {
                        "action_type": "create_subscription",
                        "counterparty": "Domain Registrar",
                        "amount": "24",
                        "currency": "$",
                        "cadence_unit": "yearly",
                        "billing_day": "4",
                        "billing_month": "October",
                    },
                )
            ]

    llm_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, llm_provider="ollama", currency="USD"),
        SubscriptionLLMProvider(),
        FixtureEmbedder(),
        "Add a $24 yearly domain charge on October 4",
        "2026-12",
        user_id=USER_ID,
    )
    act = llm_reply["proposed_actions"][0]
    assert act["action_type"] == "create_subscription"
    assert act["cadence_unit"] == "year"
    assert act["cadence_interval"] == 1
    assert act["billing_day"] == 4
    assert act["billing_month"] == 10
    assert act["currency"] == "USD"
    assert act["cadence_label"] == "Yearly · Oct 4"

    # Non-fixture LLM omitting tool calls falls back cleanly to deterministic parser
    class EmptyToolProvider(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return []

        def structured(self, schema, system, text):
            return Narrative(answer="Fallback should intercept before converse.", citations=[])

    fallback_reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, llm_provider="cerebras", currency="USD"),
        EmptyToolProvider(),
        FixtureEmbedder(),
        "make Adobe charge every 3 months",
        "2026-12",
        user_id=USER_ID,
    )
    assert fallback_reply["proposed_actions"][0]["action_type"] == "update_subscription"
    assert fallback_reply["proposed_actions"][0]["subscription_id"] == ADOBE_ID
    assert fallback_reply["proposed_actions"][0]["cadence_interval"] == 3


def test_all_four_copilot_tool_schemas_are_strict_compatible():
    names = {tool.name for tool in ask.TOOLS}
    assert names == {
        "summarize_ledger",
        "search_documents",
        "list_subscriptions",
        "propose_ledger_action",
    }
    for tool_name in ("list_subscriptions", "propose_ledger_action"):
        tool = next(t for t in ask.TOOLS if t.name == tool_name)
        params = tool.parameters
        assert params["additionalProperties"] is False
        assert set(params["required"]) == set(params["properties"])
        for prop in params["properties"].values():
            assert "default" not in prop


# ---------------------------------------------------------------------------
# 2. Subscription Q&A & Grounded Answers (ask.py + providers.py)
# ---------------------------------------------------------------------------


def test_subscription_qa_with_fixture_provider_returns_sql_verified_overview(monkeypatch):
    _patch_all(monkeypatch)
    settings = Settings(_env_file=None, llm_provider="fixture", currency="USD")
    fp = FixtureProvider()

    # 1. "what are my active subscriptions?"
    active_reply = ask.answer_question(
        empty_pool(), settings, fp, FixtureEmbedder(), "what are my active subscriptions?", "2026-12",
        user_id=USER_ID,
    )
    validated_active = Answer.model_validate(active_reply)
    assert validated_active.subscriptions_overview is not None
    assert validated_active.subscriptions_overview.summary.active_count == 5
    assert validated_active.subscriptions_overview.summary.monthly_recurring_expenses == Decimal("175.32")
    assert validated_active.subscriptions_overview.summary.annual_recurring_expenses == Decimal("2103.84")
    assert all(s.status == "active" for s in validated_active.subscriptions_overview.subscriptions)
    assert "175.32" in validated_active.answer
    assert "2103.84" in validated_active.answer
    assert "Netflix" in validated_active.answer

    # 2. "how much do I spend on subscriptions per month?"
    monthly_reply = ask.answer_question(
        empty_pool(),
        settings,
        fp,
        FixtureEmbedder(),
        "how much do I spend on subscriptions per month?",
        "2026-12",
        user_id=USER_ID,
    )
    validated_monthly = Answer.model_validate(monthly_reply)
    assert validated_monthly.subscriptions_overview is not None
    assert "175.32/month" in validated_monthly.answer
    assert "2103.84/year" in validated_monthly.answer
    # Preserve test_providers.py invariant: call[0] is still summarize_ledger(category='software')
    calls = fp.choose_tools("How much did I spend on subscriptions?", "2026-12", ask.TOOLS)
    assert calls[0] == ToolCall(
        "summarize_ledger", {"category": "software", "month": "2026-12", "vendor": None}
    )
    assert calls[1].name == "list_subscriptions"

    # 3. "which subscription renews next?"
    next_reply = ask.answer_question(
        empty_pool(), settings, fp, FixtureEmbedder(), "which subscription renews next?", "2026-12",
        user_id=USER_ID,
    )
    validated_next = Answer.model_validate(next_reply)
    assert validated_next.subscriptions_overview is not None
    assert "Netflix" in validated_next.answer
    assert "2026-12-16" in validated_next.answer

    # 4. "show my recurring charges"
    recurring_reply = ask.answer_question(
        empty_pool(), settings, fp, FixtureEmbedder(), "show my recurring charges", "2026-12",
        user_id=USER_ID,
    )
    validated_rec = Answer.model_validate(recurring_reply)
    assert validated_rec.subscriptions_overview is not None
    assert len(validated_rec.subscriptions_overview.subscriptions) == 7
    assert "175.32" in validated_rec.answer


def test_subscription_qa_forwards_compact_overview_to_llm_and_never_bills(monkeypatch):
    _patch_all(monkeypatch)
    seen_payloads: list[dict] = []
    statements: list[str] = []

    def execute(sql, params=None):
        statements.append(sql)
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    pool = SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))

    class SpySubLLM(ScriptedLLM):
        def choose_tools(
            self, question, month, tools, *, history=None, period_label=None, categories=None
        ):
            return [ToolCall("list_subscriptions", {"status": "active", "query": None})]

        def structured(self, schema, system, text):
            assert "<untrusted_document_data>" in text
            start = text.index("<untrusted_document_data>") + len("<untrusted_document_data>")
            end = text.index("</untrusted_document_data>")
            seen_payloads.append(json.loads(text[start:end].strip()))
            return Narrative(
                answer="You have 5 active subscriptions totaling USD 175.32/month (USD 2103.84/year).",
                citations=[],
            )

    reply = ask.answer_question(
        pool,
        Settings(_env_file=None, llm_provider="cerebras", currency="USD"),
        SpySubLLM(),
        FixtureEmbedder(),
        "How much do I spend on subscriptions per year?",
        "2026-12",
        user_id=USER_ID,
    )
    # Billing reads the due cycles from the subscriptions table; answering never does.
    assert statements
    assert not any("subscriptions" in sql for sql in statements)
    assert reply["subscriptions_overview"] is not None
    assert len(seen_payloads) == 1
    sent = seen_payloads[0]["subscriptions_overview"]
    assert sent["summary"]["active_count"] == 5
    assert sent["summary"]["monthly_recurring_expenses"] == "175.32"
    assert sent["summary"]["annual_recurring_expenses"] == "2103.84"
    assert any(s["counterparty"] == "Netflix" and s["next_charge_on"] == "2026-12-16" for s in sent["subscriptions"])


def test_a_cycle_due_but_not_billed_yet_is_answered_as_billed(monkeypatch):
    _patch_all(monkeypatch)
    monkeypatch.setattr(ask, "ledger_today", lambda: date(2026, 12, 20))

    reply = ask.answer_question(
        empty_pool(),
        Settings(_env_file=None, currency="USD"),
        FixtureProvider(),
        FixtureEmbedder(),
        "Which subscription renews next?",
        "2026-12",
        user_id=USER_ID,
    )

    plans = {item["counterparty"]: item for item in reply["subscriptions_overview"]["subscriptions"]}
    charges = {
        name: (plans[name]["last_charged_on"], plans[name]["next_charge_on"])
        for name in ("Netflix", "Adobe", "FitClub Gym")
    }
    assert charges == {
        "Netflix": ("2026-12-16", "2027-01-16"),
        "Adobe": ("2026-12-19", "2027-01-19"),
        "FitClub Gym": ("2026-11-21", "2026-12-21"),
    }
    assert reply["answer"].startswith("Your next renewal is FitClub Gym")
    assert "on 2026-12-21" in reply["answer"]
    paused = next(
        item
        for item in _sample_subscriptions_response()["subscriptions"]
        if item["status"] == "paused"
    )
    assert ask._as_billed(paused, date(2026, 12, 20)) == paused


def test_previews_in_a_yen_workspace_round_run_rates_to_whole_yen(monkeypatch):
    _patch_all(monkeypatch)

    pause = actions.plan_proposed_action(
        empty_pool(), "pause Netflix", "2026-12", currency="JPY", user_id=USER_ID
    )
    action = pause["proposed_actions"][0]
    # USD 17.99 is JPY 2685; the run-rates use whole yen like GET /api/subscriptions.
    assert (action["base_amount"], action["base_currency"]) == ("2685", "JPY")
    assert action["monthly_equivalent"] == "2685"
    assert "Holds JPY 2,685/mo (JPY 32,220/yr)" in action["change_summary"]

    reprice = actions.plan_proposed_action(
        empty_pool(), "update Netflix subscription to $18.99", "2026-12", currency="JPY",
        user_id=USER_ID,
    )
    assert "Annual impact: +JPY 1,788/yr" in reprice["proposed_actions"][0]["change_summary"]


# ---------------------------------------------------------------------------
# 3. Recurring Invoice / Receipt Detection (providers.py)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected_unit", "expected_interval", "expected_day", "expected_month"),
    [
        (
            "Direction: expense\nStatus: paid\nVendor: Cloudflare\nAmount: 24.00\nCurrency: USD\n"
            "Issued on: 2026-12-01\nPaid on: 2026-12-01\n"
            "Description: Domain registration charged every 4th of October\n",
            "year",
            1,
            4,
            10,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Netflix\nAmount: 15.99\nCurrency: USD\n"
            "Issued on: 2026-12-04\nPaid on: 2026-12-04\n"
            "Description: Streaming plan billed monthly\n",
            "month",
            1,
            4,
            None,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Figma\nAmount: 45.00\nCurrency: USD\n"
            "Issued on: 2026-12-09\nPaid on: 2026-12-09\n"
            "Description: Team seats, renews every 3 months\n",
            "month",
            3,
            9,
            None,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Notion\nAmount: 96.00\nCurrency: USD\n"
            "Issued on: 2026-05-08\nPaid on: 2026-05-08\n"
            "Description: Notion Plus annual plan\n",
            "year",
            1,
            8,
            5,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Spotify\nAmount: 10.99\nCurrency: USD\n"
            "Issued on: 2026-12-12\nPaid on: 2026-12-12\n"
            "Description: Individual monthly subscription\n",
            "month",
            1,
            12,
            None,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Linear\nAmount: 16.00\nCurrency: USD\n"
            "Issued on: 2026-12-01\nPaid on: 2026-12-01\n"
            "Description: Workspace seat, auto-renews on the 15th\n",
            "month",
            1,
            15,
            None,
        ),
        (
            "Direction: expense\nStatus: paid\nVendor: Apex Accounting\nAmount: 195.00\nCurrency: GBP\n"
            "Issued on: 2026-12-09\nPaid on: 2026-12-09\n"
            "Recurring: yes\nCadence: every 3 months\nBilling day: 9\n"
            "Description: Quarterly bookkeeping retainer\n",
            "month",
            3,
            9,
            None,
        ),
    ],
)
def test_fixture_and_model_provider_detect_recurring_receipts(
    body, expected_unit, expected_interval, expected_day, expected_month
):
    fp = FixtureProvider()
    draft = fp.extract(body)
    assert draft.is_recurring is True
    assert draft.cadence_unit == expected_unit
    assert draft.cadence_interval == expected_interval
    assert draft.billing_day == expected_day
    assert draft.billing_month == expected_month

    # Even if an LLM returns is_recurring=False, ModelProvider.extract enriches it deterministically.
    class BlindRecurringLLM(ScriptedLLM):
        def structured(self, schema, system, text):
            assert "is_recurring" in system
            return draft.model_copy(
                update={
                    "is_recurring": False,
                    "cadence_unit": None,
                    "cadence_interval": None,
                    "billing_day": None,
                    "billing_month": None,
                }
            )

    enriched = BlindRecurringLLM().extract(body)
    assert enriched.is_recurring is True
    assert enriched.cadence_unit == expected_unit
    assert enriched.cadence_interval == expected_interval
    assert enriched.billing_day == expected_day
    assert enriched.billing_month == expected_month


def test_recurring_detector_preserves_one_off_fixtures_and_explicit_opt_out():
    fp = FixtureProvider()
    for filename in ("hosting-invoice.txt", "studio-income.txt", "design-tool-receipt.txt"):
        text = (EXAMPLES_DIR / filename).read_text(encoding="utf-8")
        draft = fp.extract(text)
        assert draft.is_recurring is False, filename
        assert draft.cadence_unit is None, filename

    opt_out = (
        "Direction: expense\nStatus: paid\nVendor: Notion\nAmount: 96.00\nCurrency: USD\n"
        "Issued on: 2026-12-01\nPaid on: 2026-12-01\n"
        "Recurring: no\nDescription: Annual plan one-time voucher\n"
    )
    opt_draft = fp.extract(opt_out)
    assert opt_draft.is_recurring is False
    assert detect_recurring_metadata(opt_out)["is_recurring"] is False

    # Sanitizer recovers messy LLM recurring fields
    sanitized = DraftValues.model_validate(
        sanitizers._sanitize_draft_payload(
            {
                "direction": "expense",
                "status": "paid",
                "counterparty": "Cloudflare",
                "amount": "120.00",
                "currency": "USD",
                "issued_on": "2026-10-04",
                "paid_on": "2026-10-04",
                "is_recurring": "true",
                "cadence_unit": "quarterly",
                "billing_day": "4th",
                "billing_month": "October",
            }
        )
    )
    assert sanitized.is_recurring is True
    assert sanitized.cadence_unit == "month"
    assert sanitized.cadence_interval == 3
    assert sanitized.billing_day == 4
    assert sanitized.billing_month is None
