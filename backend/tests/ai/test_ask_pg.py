"""Copilot vendor and category filters against a real PostgreSQL.

Set LEDGER_TEST_DATABASE_URL to a disposable database to run these tests; the ledger tables
in it are truncated between tests. Without it the module is skipped.
"""

import os
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger import ask, auth, db
from ledger.cadence import next_occurrence
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider, Narrative, ToolCall
from ledger.schemas import ledger_today
from tests.ai.fakes import ScriptedLLM

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set LEDGER_TEST_DATABASE_URL to a disposable pgvector database"
)

OTHER_USER = UUID("00000000-0000-0000-0000-0000000000c3")
SETTINGS = Settings(_env_file=None, currency="USD", llm_provider="fixture")


@pytest.fixture(scope="module")
def pool():
    with ConnectionPool(
        DATABASE_URL, min_size=1, max_size=4, open=True, kwargs={"row_factory": dict_row}
    ) as pool:
        db.setup(pool)
        yield pool


@pytest.fixture(autouse=True)
def ledger(pool):
    with pool.connection() as conn:
        conn.execute("TRUNCATE chunks, entries, subscriptions, documents CASCADE")
        conn.execute("DELETE FROM user_categories")
        conn.execute("DELETE FROM users WHERE id <> %s", (auth.DEMO_USER_ID,))
        conn.execute(
            "INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, %s, '')",
            (OTHER_USER, "other-ai@example.test", "Other"),
        )
        for user_id, counterparty, category, amount, day in (
            (auth.DEMO_USER_ID, "Shell Station", "fuel", "40.00", date(2026, 3, 2)),
            (auth.DEMO_USER_ID, "Shell Station", "fuel", "25.50", date(2026, 5, 9)),
            (auth.DEMO_USER_ID, "Carrefour", "groceries", "80.00", date(2026, 4, 3)),
            (auth.DEMO_USER_ID, "Netflix", "streaming", "15.99", date(2026, 4, 5)),
            (OTHER_USER, "Lidl", "groceries", "99.00", date(2026, 4, 6)),
        ):
            _insert_entry(conn, user_id, counterparty, category, Decimal(amount), day)


def _insert_entry(conn, user_id, counterparty, category, amount, day) -> None:
    document_id = uuid4()
    conn.execute(
        """
        INSERT INTO documents (id, user_id, filename, media_type, sha256, status)
        VALUES (%s, %s, 'seed.txt', 'text/plain', %s, 'approved')
        """,
        (document_id, user_id, document_id.hex),
    )
    conn.execute(
        """
        INSERT INTO entries (id, user_id, document_id, direction, status, counterparty,
                             description, category, amount, currency, issued_on, paid_on)
        VALUES (%s, %s, %s, 'expense', 'paid', %s, %s, %s, %s, 'USD', %s, %s)
        """,
        (uuid4(), user_id, document_id, counterparty, category, category, amount, day, day),
    )


def _ask(pool, question: str, provider=None) -> dict:
    return ask.answer_question(
        pool,
        SETTINGS,
        provider or FixtureProvider(),
        FixtureEmbedder(),
        question,
        "2026-12",
        user_id=auth.DEMO_USER_ID,
    )


class _NoVendorModel(ScriptedLLM):
    """A model that asks for a summary and names no vendor."""

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        return [ToolCall("summarize_ledger", {"scope": None, "month": None, "vendor": None})]

    def structured(self, schema, system, text):
        return Narrative(answer="Done.", citations=[])


@pytest.mark.parametrize(
    ("question", "expenses"),
    [
        ("How much did I pay overall?", "161.49"),
        ("How much did I spend at Shell since March?", "65.50"),
        ("How much did I spend at Shell gas station?", "65.50"),
        ("How much did I spend on fuel and groceries?", "145.50"),
    ],
)
def test_vendor_and_category_totals_come_from_sql(pool, question, expenses):
    reply = _ask(pool, question)

    assert reply["summary"]["expenses"] == expenses


@pytest.mark.parametrize(
    ("question", "vendor"),
    [("How much did I spend at Lidl?", "Lidl"), ("how much did I spend at lidl?", "lidl")],
)
def test_another_users_counterparty_is_not_a_vendor(pool, question, vendor):
    reply = _ask(pool, question)

    assert reply["summary"] is None
    assert reply["answer"] == f'There are no entries from "{vendor}" in your ledger.'


@pytest.mark.parametrize(
    "question",
    [
        "What was my best month?",
        "Am I on target with spending this month?",
        "How much did I spend on the whole?",
        "Can I chase the unpaid invoice?",
    ],
)
@pytest.mark.parametrize("provider", [_NoVendorModel, FixtureProvider], ids=["model", "fixture"])
def test_a_common_word_that_starts_a_counterparty_never_filters_the_totals(
    pool, monkeypatch, question, provider
):
    with pool.connection() as conn:
        for counterparty, category, amount in (
            ("Best Buy", "shopping", "200.00"),
            ("Target", "groceries", "50.00"),
            ("Whole Foods Market", "groceries", "30.00"),
            ("Chase Bank", "services", "20.00"),
        ):
            _insert_entry(
                conn, auth.DEMO_USER_ID, counterparty, category, Decimal(amount), date(2026, 12, 3)
            )
    vendors: list = []
    for name in ("summarize", "summarize_range", "summarize_all_time"):

        def spy(*args, _real=getattr(ask, name), **kwargs):
            vendors.append(kwargs.get("vendor"))
            return _real(*args, **kwargs)

        monkeypatch.setattr(ask, name, spy)

    reply = _ask(pool, question, provider())

    assert vendors and set(vendors) == {None}
    if "unpaid" not in question:
        # Every December entry counts, not one counterparty's.
        assert reply["summary"]["expenses"] == "300.00"


def test_the_saved_taxonomy_reaches_tool_selection(pool):
    with pool.connection() as conn:
        conn.execute(
            "INSERT INTO user_categories (user_id, taxonomy) VALUES (%s, %s)",
            (
                auth.DEMO_USER_ID,
                Jsonb(
                    [
                        {
                            "id": "fuel",
                            "label": "Fuel",
                            "group": "expense",
                            "tone": "cat-tone-amber",
                            "icon": "fuel",
                            "subcategories": [{"id": "ev_charging", "label": "EV charging"}],
                        }
                    ]
                ),
            ),
        )
    seen: list = []

    class Spy(FixtureProvider):
        def choose_tools(self, question, month, tools, **kwargs):
            seen.append(kwargs["categories"])
            return super().choose_tools(question, month, tools, **kwargs)

    ask.answer_question(
        pool,
        SETTINGS,
        Spy(),
        FixtureEmbedder(),
        "How much did I spend on fuel?",
        "2026-12",
        user_id=auth.DEMO_USER_ID,
    )

    assert seen == [("fuel", "ev_charging")]


def test_answering_never_bills_and_shows_a_due_cycle_as_billed(pool):
    due = ledger_today() - timedelta(days=3)
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO subscriptions (id, user_id, counterparty, description, category, amount,
                                       currency, cadence_unit, billing_day, start_on,
                                       next_charge_on)
            VALUES (%s, %s, 'Spotify', 'Premium', 'entertainment', 11.99, 'USD', 'month', %s,
                    %s, %s)
            """,
            (uuid4(), auth.DEMO_USER_ID, due.day, due, due),
        )

    reply = _ask(pool, "When does Spotify renew?")

    with pool.connection() as conn:
        billed = conn.execute(
            "SELECT count(*) AS n FROM entries WHERE subscription_id IS NOT NULL"
        ).fetchone()
        stored = conn.execute("SELECT next_charge_on FROM subscriptions").fetchone()
    assert billed["n"] == 0
    assert stored["next_charge_on"] == due
    (spotify,) = reply["subscriptions_overview"]["subscriptions"]
    upcoming = next_occurrence(due, "month", 1, due.day)
    assert (spotify["last_charged_on"], spotify["next_charge_on"]) == (
        due.isoformat(),
        upcoming.isoformat(),
    )
    assert upcoming.isoformat() in reply["answer"]
