"""Copilot's "today", "yesterday" and current month follow the ledger timezone, not the host."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from ledger import actions, ask, schemas
from ledger.actions import parsers
from ledger.providers import prompts
from tests.ai.fakes import USER_ID, empty_pool

# 21:30 UTC on New Year's Eve is already 01:30 on 1 January in Tbilisi (UTC+4).
_INSTANT = datetime(2026, 12, 31, 21, 30, tzinfo=timezone.utc)


class _FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return _INSTANT.astimezone(tz)


@pytest.fixture(autouse=True)
def tbilisi_new_year(monkeypatch):
    monkeypatch.setattr(schemas, "datetime", _FrozenClock)
    previous = schemas.ledger_timezone()
    schemas.configure_ledger_timezone("Asia/Tbilisi")
    yield
    schemas.configure_ledger_timezone(previous)


def test_relative_dates_in_chat_commands_use_the_ledger_day():
    assert parsers._parse_flexible_date("today") == date(2027, 1, 1)
    assert parsers._parse_flexible_date("yesterday") == date(2026, 12, 31)
    assert parsers._default_year_from_month(None) == 2027


def test_current_month_and_tool_prompt_use_the_ledger_day():
    assert ask._current_month() == "2027-01"
    assert "Today's date: 2027-01-01" in prompts._tool_prompt("hi", "2027-01")


def test_created_entries_default_to_the_ledger_day():
    reply = actions.plan_proposed_action(
        empty_pool(), "Add $5 expense at Corner Cafe", "2027-01", user_id=USER_ID,
    )
    action = reply["proposed_actions"][0]
    assert action["issued_on"] == "2027-01-01"
