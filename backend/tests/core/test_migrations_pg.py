"""Versioned migrations on fresh databases and on databases from before migrations existed.

Each test works in a schema of its own inside the disposable LEDGER_TEST_DATABASE_URL database
and drops it afterwards. Without the variable the module is skipped.
"""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.rows import dict_row

from ledger import auth, migrations

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set LEDGER_TEST_DATABASE_URL to a disposable pgvector database"
)

FIXTURES = Path(__file__).parent / "fixtures"
# The schema.sql files databases were created from before versioned migrations: the v0.1.0
# release, and the later one that added chunk owners, the HNSW index and token_usage.
LEGACY_SCHEMAS = ("schema_v0_1_0.sql", "schema_unversioned_latest.sql")
OWNER = UUID("00000000-0000-0000-0000-0000000000c3")


@pytest.fixture
def schema() -> Iterator[psycopg.Connection]:
    """A connection whose tables live in a new, empty schema."""
    name = f"migrations_{uuid4().hex[:12]}"
    with psycopg.connect(DATABASE_URL, row_factory=dict_row, autocommit=True) as admin:
        admin.execute("CREATE EXTENSION IF NOT EXISTS vector")
        admin.execute(f'CREATE SCHEMA "{name}"')
        try:
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
                connection.execute(f'SET search_path TO "{name}", public')
                yield connection
        finally:
            admin.execute(f'DROP SCHEMA "{name}" CASCADE')


def _applied(connection) -> list[int]:
    rows = connection.execute("SELECT version FROM schema_migrations ORDER BY version")
    return [row["version"] for row in rows]


def _signature(connection) -> dict[str, list]:
    """Columns, indexes and constraints of the current schema, ignoring column order."""
    schema = connection.execute("SELECT current_schema() AS name").fetchone()["name"]
    columns = connection.execute(
        """
        SELECT table_name, column_name, udt_name, is_nullable, column_default, is_identity
        FROM information_schema.columns
        WHERE table_schema = %s
        ORDER BY table_name, column_name
        """,
        (schema,),
    ).fetchall()
    indexes = connection.execute(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = %s ORDER BY indexname",
        (schema,),
    ).fetchall()
    constraints = connection.execute(
        """
        SELECT conrelid::regclass::text AS table_name, conname, pg_get_constraintdef(oid) AS def
        FROM pg_constraint
        WHERE connamespace = %s::regnamespace
        ORDER BY conname
        """,
        (schema,),
    ).fetchall()
    strip = f"{schema}."
    return {
        "columns": columns,
        "indexes": [{key: str(value).replace(
            strip,
            "",
        ) for key, value in row.items()} for row in indexes],
        "constraints": constraints,
    }


def _seed_legacy_data(connection) -> dict[str, UUID]:
    """Rows an existing workspace holds: a document with a chunk, an entry, a subscription."""
    ids = {"document": uuid4(), "entry": uuid4(), "subscription": uuid4()}
    connection.execute(
        "INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, 'C3', '')",
        (OWNER, "c3@example.test"),
    )
    connection.execute(
        """
        INSERT INTO documents (id, user_id, filename, media_type, sha256, status, draft)
        VALUES (%s, %s, 'receipt.pdf', 'application/pdf', 'digest-1', 'approved', '{}')
        """,
        (ids["document"], OWNER),
    )
    has_chunk_owner = connection.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_schema = current_schema() AND table_name = 'chunks' AND column_name = 'user_id'
        """
    ).fetchone()
    vector = "[" + ",".join(["0.1"] * 768) + "]"
    if has_chunk_owner:
        connection.execute(
            """
            INSERT INTO chunks (document_id, user_id, label, content, embedding)
            VALUES (%s, %s, 'Page 1', 'Netflix monthly plan', %s::vector)
            """,
            (ids["document"], OWNER, vector),
        )
    else:
        connection.execute(
            """
            INSERT INTO chunks (document_id, label, content, embedding)
            VALUES (%s, 'Page 1', 'Netflix monthly plan', %s::vector)
            """,
            (ids["document"], vector),
        )
    connection.execute(
        """
        INSERT INTO subscriptions (id, user_id, counterparty, description, category, amount,
                                   currency, cadence_unit, start_on, next_charge_on)
        VALUES (%s, %s, 'Netflix', 'Standard plan', 'streaming', 17.99, 'USD', 'month',
                '2026-01-16', '2027-01-16')
        """,
        (ids["subscription"], OWNER),
    )
    connection.execute(
        """
        INSERT INTO entries (id, user_id, document_id, direction, status, counterparty,
                             description, category, amount, currency, issued_on, paid_on,
                             subscription_id, billing_period_date)
        VALUES (%s, %s, %s, 'expense', 'paid', 'Netflix', 'Standard plan', 'streaming', 17.99,
                'USD', '2026-12-16', '2026-12-16', %s, '2026-12-16')
        """,
        (ids["entry"], OWNER, ids["document"], ids["subscription"]),
    )
    return ids


def test_a_fresh_database_gets_every_migration_once(schema):
    assert migrations.migrate(schema) == ["0001_initial", "0002_require_user_id"]
    assert migrations.migrate(schema) == []
    assert _applied(schema) == [1, 2]
    demo = schema.execute("SELECT is_guest FROM users WHERE id = %s", (auth.DEMO_USER_ID,))
    assert demo.fetchone() == {"is_guest": True}


@pytest.mark.parametrize("legacy_schema", LEGACY_SCHEMAS)
def test_a_database_from_before_migrations_keeps_its_data_and_matches_a_fresh_one(
    schema, legacy_schema
):
    schema.execute((FIXTURES / legacy_schema).read_text(), prepare=False)
    ids = _seed_legacy_data(schema)

    # 0001 is recorded rather than run: its CREATE TABLE statements would fail on these tables.
    assert migrations.migrate(schema) == ["0002_require_user_id"]
    assert migrations.migrate(schema) == []
    assert _applied(schema) == [1, 2]

    chunk = schema.execute("SELECT user_id FROM chunks WHERE document_id = %s", (ids["document"],))
    assert chunk.fetchone() == {"user_id": OWNER}
    entry = schema.execute(
        "SELECT subscription_id, amount FROM entries WHERE id = %s", (ids["entry"],)
    ).fetchone()
    assert entry["subscription_id"] == ids["subscription"]
    assert str(entry["amount"]) == "17.99"
    assert schema.execute("SELECT count(*) AS n FROM token_usage").fetchone() == {"n": 0}

    upgraded = _signature(schema)
    schema.execute("CREATE SCHEMA fresh_reference")
    schema.execute("SET search_path TO fresh_reference, public")
    migrations.migrate(schema)
    fresh = _signature(schema)
    schema.execute("DROP SCHEMA fresh_reference CASCADE")
    assert upgraded == fresh
    owners = {
        (column["table_name"], column["column_default"])
        for column in fresh["columns"]
        if column["column_name"] == "user_id"
    }
    assert ("chunks", None) in owners and ("documents", None) in owners
    assert {"chunks_embedding_hnsw", "chunks_user_id"} <= {i["indexname"] for i in fresh["indexes"]}


def test_rows_without_an_owner_are_refused_after_the_upgrade(schema):
    schema.execute((FIXTURES / "schema_v0_1_0.sql").read_text(), prepare=False)
    migrations.migrate(schema)

    with pytest.raises(psycopg.errors.NotNullViolation):
        schema.execute(
            """
            INSERT INTO documents (id, filename, media_type, sha256)
            VALUES (%s, 'orphan.pdf', 'application/pdf', 'digest-2')
            """,
            (uuid4(),),
        )
