"""Money, billing and search paths against a real PostgreSQL with pgvector.

Set LEDGER_TEST_DATABASE_URL to a disposable database to run these tests; every table in it
is truncated between tests. Without it the module is skipped.
"""

import os
import random
from datetime import date
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger import auth, db, fx, search, subscriptions
from ledger.providers import FixtureEmbedder
from ledger.schemas import DraftValues, SourcePage, SubscriptionCreate
from ledger.subscriptions import repository
from tests.core.test_money_summary import emulate_summary_totals

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set LEDGER_TEST_DATABASE_URL to a disposable pgvector database"
)

TODAY = date(2026, 12, 16)
OTHER_USER = UUID("00000000-0000-0000-0000-0000000000b2")


@pytest.fixture(scope="module")
def pool():
    with ConnectionPool(
        DATABASE_URL, min_size=1, max_size=4, open=True, kwargs={"row_factory": dict_row}
    ) as pool:
        db.setup(pool)
        yield pool


@pytest.fixture(autouse=True)
def clean(pool, monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    with pool.connection() as conn:
        conn.execute("TRUNCATE chunks, entries, subscriptions, documents, sessions CASCADE")
        conn.execute("DELETE FROM users WHERE id <> %s", (auth.DEMO_USER_ID,))
        conn.execute(
            "INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, %s, '')",
            (OTHER_USER, "other@example.test", "Other"),
        )


def _insert_entry(conn, *, user_id=auth.DEMO_USER_ID, **fields) -> UUID:
    """Insert a document and entry directly, bypassing validation (for legacy rows)."""
    doc_id, entry_id = uuid4(), uuid4()
    row = {
        "direction": "expense",
        "status": "paid",
        "counterparty": "Vendor",
        "reference": None,
        "description": "Purchase",
        "category": "general",
        "currency": "USD",
        "issued_on": TODAY,
        **fields,
    }
    row.setdefault("paid_on", row["issued_on"] if row["status"] == "paid" else None)
    conn.execute(
        """
        INSERT INTO documents (id, user_id, filename, media_type, sha256, status)
        VALUES (%s, %s, 'seed.txt', 'text/plain', %s, 'approved')
        """,
        (doc_id, user_id, doc_id.hex),
    )
    conn.execute(
        """
        INSERT INTO entries (id, user_id, document_id, direction, status, counterparty, reference,
                             description, category, amount, currency, issued_on, paid_on)
        VALUES (%(id)s, %(user_id)s, %(document_id)s, %(direction)s, %(status)s,
                %(counterparty)s, %(reference)s, %(description)s, %(category)s, %(amount)s,
                %(currency)s, %(issued_on)s, %(paid_on)s)
        """,
        {"id": entry_id, "user_id": user_id, "document_id": doc_id, **row},
    )
    return entry_id


def _receipt(paid_on: date, **overrides) -> DraftValues:
    fields = {
        "direction": "expense",
        "status": "paid",
        "counterparty": "Netflix",
        "reference": f"NF-{paid_on:%Y%m%d}",
        "description": "Netflix Standard plan",
        "category": "streaming",
        "amount": Decimal("17.99"),
        "currency": "USD",
        "issued_on": paid_on,
        "paid_on": paid_on,
        "is_recurring": True,
        "cadence_unit": "month",
        "cadence_interval": 1,
        **overrides,
    }
    return DraftValues(**fields).confirmed("USD")


def _approve(pool, draft: DraftValues, purged: list[str] | None = None) -> UUID:
    doc_id = uuid4()
    with pool.connection() as conn:
        db.insert_document(
            conn,
            doc_id,
            "receipt.pdf",
            "application/pdf",
            sha256(doc_id.bytes).hexdigest(),
            draft,
            SourcePage(label="Page 1", text=draft.description or ""),
        )
        db.apply_review(conn, doc_id, "approve", draft, purged_digests=purged)
    return doc_id


def _netflix(pool, start_on: date, today: date = TODAY) -> dict:
    with pool.connection() as conn:
        return subscriptions.create_subscription(
            conn,
            SubscriptionCreate(
                counterparty="Netflix",
                description="Netflix Standard plan",
                category="streaming",
                amount=Decimal("17.99"),
                currency="USD",
                billing_day=16,
                start_on=start_on,
            ),
            today=today,
        )


def test_schema_applies_twice_without_changes(pool):
    db.setup(pool)
    db.setup(pool)
    with pool.connection() as conn:
        indexes = {
            row["indexname"]
            for row in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'chunks'")
        }
        nullable = conn.execute(
            """
            SELECT is_nullable FROM information_schema.columns
            WHERE table_name = 'chunks' AND column_name = 'user_id'
            """
        ).fetchone()
    assert {"chunks_embedding_hnsw", "chunks_search", "chunks_user_id"} <= indexes
    assert nullable == {"is_nullable": "NO"}


@pytest.mark.parametrize("paid_on", [date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 14)])
def test_receipt_for_an_auto_billed_cycle_is_counted_once(pool, paid_on):
    created = _netflix(pool, start_on=date(2026, 12, 16))
    assert created["charge_count"] == 1
    purged: list[str] = []

    doc_id = _approve(pool, _receipt(paid_on), purged)

    december = db.summarize(pool, "2026-12", currency="USD")
    assert december["expenses"] == "17.99"
    assert [e["document_id"] for e in december["entries"]] == [str(doc_id)]
    assert december["entries"][0]["billing_period_date"] == "2026-12-16"
    assert len(purged) == 1
    with pool.connection() as conn:
        remaining = conn.execute(
            "SELECT count(*) AS n FROM documents WHERE source_label = 'Recurring subscription'"
        ).fetchone()
    assert remaining["n"] == 0
    assert subscriptions.materialize_due_subscriptions_pool(pool, today=TODAY) == 0
    assert db.summarize(pool, "2026-12", currency="USD")["expenses"] == "17.99"


def test_receipt_paid_a_day_early_settles_the_upcoming_cycle(pool, monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: date(2026, 12, 15))
    _netflix(pool, start_on=TODAY, today=date(2026, 12, 15))

    _approve(pool, _receipt(date(2026, 12, 15)))

    assert subscriptions.materialize_due_subscriptions_pool(pool, today=TODAY) == 0
    december = db.summarize(pool, "2026-12", currency="USD")
    assert december["expenses"] == "17.99"
    assert december["entries"][0]["billing_period_date"] == "2026-12-16"


def test_second_real_receipt_for_a_billed_cycle_is_refused_and_rolled_back(pool):
    _netflix(pool, start_on=TODAY)
    _approve(pool, _receipt(TODAY))

    with pytest.raises(db.InvoiceConflict, match="2026-12-16 billing cycle"):
        _approve(pool, _receipt(TODAY, reference="BANK-7781"))

    assert db.summarize(pool, "2026-12", currency="USD")["expenses"] == "17.99"


@pytest.mark.parametrize("paid_on", [date(2026, 9, 10), date(2026, 8, 10)])
def test_old_recurring_receipt_never_backfills(pool, paid_on):
    _approve(pool, _receipt(paid_on, counterparty="Gym", billing_day=10))

    assert subscriptions.materialize_due_subscriptions_pool(pool, today=TODAY) == 0
    everything = db.summarize_all_time(pool, currency="USD")
    assert len(everything["entries"]) == 1
    with pool.connection() as conn:
        sub = conn.execute("SELECT next_charge_on FROM subscriptions").fetchone()
    assert sub["next_charge_on"] == date(2027, 1, 10)


def test_paid_copy_of_an_open_recurring_invoice_keeps_its_cycle(pool, monkeypatch):
    invoice = DraftValues(
        direction="expense",
        status="open",
        counterparty="Acorn Hosting",
        reference="INV-HOST-030",
        description="Monthly hosting for studio website",
        category="software",
        amount=Decimal("30.00"),
        currency="EUR",
        issued_on=date(2026, 5, 12),
        is_recurring=True,
        cadence_unit="month",
        cadence_interval=1,
    ).confirmed("EUR")
    monkeypatch.setattr(repository, "ledger_today", lambda: date(2026, 5, 12))
    _approve(pool, invoice)
    monkeypatch.setattr(repository, "ledger_today", lambda: date(2026, 6, 1))

    _approve(pool, invoice.model_copy(update={"status": "paid", "paid_on": date(2026, 6, 1)}))

    assert subscriptions.materialize_due_subscriptions_pool(pool, today=date(2026, 6, 30)) == 1
    june = db.summarize(pool, "2026-06", currency="EUR")
    assert june["expenses"] == "60.00"
    assert sorted(e["billing_period_date"] for e in june["entries"]) == ["2026-05-12", "2026-06-12"]


def test_receipt_for_a_stale_schedule_still_bills_the_cycles_after_it(pool):
    _netflix(pool, start_on=date(2026, 10, 16), today=date(2026, 10, 15))

    _approve(pool, _receipt(date(2026, 10, 16)))

    assert subscriptions.materialize_due_subscriptions_pool(pool, today=TODAY) == 2
    everything = db.summarize_all_time(pool, currency="USD")
    assert sorted(e["billing_period_date"] for e in everything["entries"]) == [
        "2026-10-16",
        "2026-11-16",
        "2026-12-16",
    ]


@pytest.mark.parametrize(("version", "iterative"), [("0.7.4", False), ("0.8.0", True)])
def test_iterative_vector_scans_follow_the_installed_pgvector(
    pool, monkeypatch, version, iterative
):
    class VersionedConnection:
        def __init__(self, real):
            self.real = real

        def execute(self, sql, params=None):
            if "FROM pg_extension" in sql:
                return SimpleNamespace(fetchone=lambda: {"extversion": version})
            return self.real.execute(sql, params)

    monkeypatch.setattr(search, "_iterative_scan", not iterative)
    with pool.connection() as conn:
        search.configure_vector_scan(VersionedConnection(conn))
    assert search._iterative_scan is iterative
    assert search.search_documents(pool, "studio hosting", FixtureEmbedder()) == []

    with pool.connection() as conn:
        search.configure_vector_scan(conn)
    assert search._iterative_scan is True


def _seed_mixed_ledger(pool):
    rows = [
        {"counterparty": "Shell", "category": "fuel", "amount": "60.00", "currency": "EUR",
         "issued_on": date(2026, 12, 3)},
        {"counterparty": "Carrefour", "category": "groceries", "amount": "87.45",
         "issued_on": date(2026, 12, 5)},
        {"counterparty": "Shell Cafe", "category": "dining", "amount": "12.00",
         "issued_on": date(2026, 12, 6)},
        {"counterparty": "Carrefour", "category": "Groceries", "amount": "10.00",
         "status": "open", "issued_on": date(2026, 12, 8)},
        {"counterparty": "Studio", "category": "income", "amount": "1000.00",
         "direction": "income", "issued_on": date(2026, 11, 28)},
        {"counterparty": "Shell", "category": "fuel", "amount": "40.00",
         "issued_on": date(2026, 11, 2)},
        {"counterparty": "Shell", "category": "fuel", "amount": "999.00",
         "issued_on": date(2026, 12, 3), "user_id": OTHER_USER},
    ]
    with pool.connection() as conn:
        for row in rows:
            _insert_entry(conn, **{**row, "amount": Decimal(row["amount"])})


def test_vendor_and_category_filters_total_in_sql(pool):
    _seed_mixed_ledger(pool)

    both = db.summarize(pool, "2026-12", currency="USD", categories=["fuel", "groceries"])
    assert (both["expenses"], both["open_expenses"]) == ("152.25", "10.00")
    assert [
        (c["category"], c["expenses"], c["open_expenses"], c["count"])
        for c in both["category_breakdown"]
    ] == [("fuel", "64.80", "0.00", 1), ("groceries", "87.45", "10.00", 2)]

    shell = db.summarize_all_time(pool, currency="USD", vendor="SHELL")
    assert shell["expenses"] == "116.80"
    assert [(m["month"], m["expenses"]) for m in shell["monthly_breakdown"]] == [
        ("2026-11", "40.00"),
        ("2026-12", "76.80"),
    ]
    assert {c["category"]: c["expenses"] for c in shell["category_breakdown"]} == {
        "dining": "12.00",
        "fuel": "104.80",
    }
    assert {e["counterparty"] for e in shell["entries"]} == {"Shell", "Shell Cafe"}


def test_default_summaries_match_the_sum_of_their_entries(pool):
    _seed_mixed_ledger(pool)
    for summary in (
        db.summarize(pool, "2026-12", currency="EUR"),
        db.summarize_all_time(pool, currency="EUR"),
    ):
        paid_expenses = sum(
            Decimal(e["base_amount"])
            for e in summary["entries"]
            if e["direction"] == "expense" and e["status"] == "paid"
        )
        assert Decimal(summary["expenses"]) == paid_expenses
        assert sum(Decimal(c["expenses"]) for c in summary["category_breakdown"]) == paid_expenses
        assert "999.00" not in {e["amount"] for e in summary["entries"]}


@pytest.mark.parametrize("target", ["USD", "EUR", "GBP", "JPY", "KRW", "HUF"])
def test_sql_conversion_matches_python_for_every_currency(pool, target):
    rng = random.Random(target)
    amounts = [Decimal("1.50"), Decimal("0.01"), Decimal("999999999.99"), Decimal("17.99")]
    with pool.connection() as conn:
        for code in fx.RATES_TO_USD:
            for amount in [*amounts, Decimal(rng.randint(1, 10**9)) / 100]:
                _insert_entry(conn, currency=code, amount=amount, category=code.lower())
        _insert_entry(conn, currency="VND", amount=Decimal("100000.00"), category="legacy")

    summary = db.summarize_all_time(pool, currency=target)

    expected = sum(
        fx.safe_rate_and_convert(Decimal(e["amount"]), e["currency"], target)[0]
        for e in summary["entries"]
    )
    assert Decimal(summary["expenses"]) == expected
    assert Decimal(summary["expenses"]).as_tuple().exponent == -fx.minor_unit(target)
    assert {c["category"]: c["expenses"] for c in summary["category_breakdown"]}["legacy"] == (
        str(fx.quantize_money(Decimal(0), target))
    )


def test_fake_pool_emulator_matches_postgres(pool):
    _seed_mixed_ledger(pool)
    with pool.connection() as conn:
        rows = conn.execute("SELECT * FROM entries WHERE user_id = %s", (auth.DEMO_USER_ID,))
        rows = rows.fetchall()
        for sql, extra in (
            (db._RANGE_TOTALS, {"start": date(2026, 12, 1), "end": date(2026, 12, 31)}),
            (db._ALL_TIME_TOTALS, {}),
        ):
            for filters in ({}, {"vendor": "shell"}, {"categories": ["groceries"]}):
                params = {
                    **db._summary_params(
                        user_id=auth.DEMO_USER_ID,
                        currency="EUR",
                        category=None,
                        categories=filters.get("categories"),
                        vendor=filters.get("vendor"),
                    ),
                    **extra,
                }
                real = conn.execute(sql, params).fetchall()
                assert emulate_summary_totals(sql, params, rows) == real


def test_search_is_scoped_to_the_owner(pool):
    embedder = FixtureEmbedder()
    with pool.connection() as conn:
        for user_id, text in (
            (auth.DEMO_USER_ID, "Bluebird hosting invoice INV-1042 for March"),
            (OTHER_USER, "Bluebird hosting invoice INV-1042 belongs to someone else"),
        ):
            draft = _receipt(TODAY, reference="INV-1042", is_recurring=False)
            doc_id = uuid4()
            conn.execute(
                """
                INSERT INTO documents (id, user_id, filename, media_type, sha256, status, draft)
                VALUES (%s, %s, 'bluebird.pdf', 'application/pdf', %s, 'approved', %s)
                """,
                (doc_id, user_id, doc_id.hex, Jsonb(draft.model_dump(mode="json"))),
            )
            search.index_document(
                conn, doc_id, [SourcePage(label="Page 1", text=text)], embedder, user_id=user_id
            )
        owners = conn.execute(
            "SELECT c.user_id = d.user_id AS same FROM chunks c JOIN documents d"
            " ON d.id = c.document_id"
        ).fetchall()
    assert owners == [{"same": True}, {"same": True}]

    hits = search.search_documents(pool, "bluebird INV-1042", embedder)
    assert [hit["excerpt"] for hit in hits] == ["Bluebird hosting invoice INV-1042 for March"]


def test_hybrid_search_plans_use_the_text_and_vector_indexes(pool):
    embedder = FixtureEmbedder()
    rng = random.Random(7)
    words = "rent fuel cloud hosting design seat plan studio invoice receipt monthly".split()
    rows = []
    with pool.connection() as conn:
        for _ in range(150):
            doc_id = uuid4()
            conn.execute(
                """
                INSERT INTO documents (id, user_id, filename, media_type, sha256, status)
                VALUES (%s, %s, 'seed.txt', 'text/plain', %s, 'approved')
                """,
                (doc_id, auth.DEMO_USER_ID, doc_id.hex),
            )
            for _ in range(10):
                text = " ".join(rng.choice(words) for _ in range(30))
                if rng.random() < 0.01:
                    text += " bluebird"
                vector = search.vector_literal(embedder.embed([text])[0])
                rows.append((doc_id, "Page 1", text, vector))
        with conn.cursor() as cursor:
            cursor.executemany(search.INSERT_CHUNK, rows)
        conn.execute("ANALYZE chunks")
        conn.execute("ANALYZE documents")

    params = {
        "keywords": search.keywords_from_query("bluebird"),
        "references": [],
        "vector": search.vector_literal(embedder.embed(["studio hosting"])[0]),
        "candidates": search.CANDIDATE_LIMIT,
        "limit": search.RESULT_LIMIT,
        "user_id": auth.DEMO_USER_ID,
    }
    with pool.connection() as conn:
        plan = "\n".join(
            row["QUERY PLAN"]
            for row in conn.execute("EXPLAIN " + search.HYBRID_SEARCH, params).fetchall()
        )
    assert "Bitmap Index Scan on chunks_search" in plan
    assert "Index Scan using chunks_embedding_hnsw" in plan
    assert len(search.search_documents(pool, "studio hosting", embedder)) == search.RESULT_LIMIT
