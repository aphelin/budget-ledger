"""Failures inside the ask pipeline are logged with context, and programming errors surface."""

from __future__ import annotations

import logging
from unittest.mock import Mock

import psycopg
import pytest

from ledger import ask
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider

SUMMARY = {"month": "2026-05", "expenses": "120.00", "currency": "EUR"}
QUESTION = "How much did I spend this month?"


def _ask(pool: object) -> dict:
    return ask.answer_question(
        pool,
        Settings(_env_file=None, llm_provider="ollama"),
        FixtureProvider(),
        FixtureEmbedder(),
        QUESTION,
        "2026-05",
    )


def test_database_failure_in_the_fallback_planner_is_logged_and_answered(monkeypatch, caplog):
    monkeypatch.setattr(ask, "summarize", Mock(return_value=SUMMARY))
    monkeypatch.setattr(
        ask, "plan_proposed_action", Mock(side_effect=psycopg.OperationalError("db down"))
    )
    with caplog.at_level(logging.ERROR, logger="ledger.ask"):
        reply = _ask(object())
    assert reply["summary"] == SUMMARY
    assert "deterministic action planner failed" in caplog.text
    assert "db down" in caplog.text


def test_bugs_in_the_fallback_planner_are_not_swallowed(monkeypatch):
    monkeypatch.setattr(ask, "summarize", Mock(return_value=SUMMARY))
    monkeypatch.setattr(ask, "plan_proposed_action", Mock(side_effect=KeyError("action_type")))
    with pytest.raises(KeyError):
        _ask(object())


def test_failed_subscription_billing_is_logged_and_the_question_still_answered(
    monkeypatch, caplog
):
    class Pool:
        def connection(self):
            raise AssertionError("summaries are mocked")

    monkeypatch.setattr(ask, "summarize", Mock(return_value=SUMMARY))
    monkeypatch.setattr(ask, "plan_proposed_action", Mock(return_value=None))
    monkeypatch.setattr(
        ask,
        "materialize_due_subscriptions_pool",
        Mock(side_effect=psycopg.OperationalError("lock timeout")),
    )
    with caplog.at_level(logging.ERROR, logger="ledger.ask"):
        reply = _ask(Pool())
    assert reply["summary"] == SUMMARY
    assert "Could not bill due subscription cycles" in caplog.text


def test_failed_subscription_overview_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(
        ask, "list_subscriptions", Mock(side_effect=psycopg.OperationalError("db down"))
    )
    with caplog.at_level(logging.ERROR, logger="ledger.ask"):
        overview = ask._fetch_subscriptions_overview(
            object(), currency="USD", status=None, query=None, user_id=ask.DEMO_USER_ID
        )
    assert overview is None
    assert "Could not load the subscriptions overview" in caplog.text
