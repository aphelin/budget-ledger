"""GET /api/documents/{id}: one document's metadata, for its owner only.

Set LEDGER_TEST_DATABASE_URL to a disposable pgvector database to run these tests; the ledger
tables in it are truncated between tests. Without it the module is skipped.
"""

import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ledger import api, auth, db
from ledger.config import Settings
from ledger.schemas import DraftValues, SourcePage

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set LEDGER_TEST_DATABASE_URL to a disposable pgvector database"
)

NOTE = "Netflix subscription charge for 2026-12-16: 15.49 USD."


@pytest.fixture
def pool():
    with ConnectionPool(
        DATABASE_URL, min_size=1, max_size=2, open=True, kwargs={"row_factory": dict_row}
    ) as pool:
        db.setup(pool)
        with pool.connection() as connection:
            connection.execute("TRUNCATE chunks, entries, subscriptions, documents, sessions")
            connection.execute("DELETE FROM users WHERE email LIKE '%@metadata.test'")
        yield pool


class NoOriginals:
    """The app opens its S3 bucket at startup; these tests never read an original."""

    def __init__(self, _settings=None):
        pass

    def ensure_bucket(self):
        pass

    def close(self):
        pass


@pytest.fixture
def app(pool, monkeypatch):
    monkeypatch.setattr(api, "Originals", NoOriginals)
    settings = Settings(
        _env_file=None,
        database_url=DATABASE_URL,
        llm_provider="fixture",
        require_auth=True,
        rate_limit_enabled=False,
    )
    return api.create_app(settings)


def _signed_in(app, pool, name: str) -> tuple[TestClient, UUID]:
    with pool.connection() as connection:
        user = auth.create_user(
            connection, name=name, email=f"{name}@metadata.test", password_hash=""
        )
        token = auth.create_session(connection, user["id"])
    client = TestClient(app)
    client.cookies.set(auth.SESSION_COOKIE, token)
    return client, user["id"]


def _insert(pool, user_id: UUID, filename: str, source: SourcePage) -> UUID:
    document_id = uuid4()
    with pool.connection() as connection:
        db.insert_document(
            connection,
            document_id,
            filename,
            "text/plain",
            uuid4().hex,
            DraftValues(counterparty="Netflix"),
            source,
            user_id=user_id,
        )
    return document_id


def test_the_owner_reads_a_document(app, pool):
    client, owner = _signed_in(app, pool, "ana")
    document_id = _insert(pool, owner, "receipt.txt", SourcePage(label="Text", text="48"))

    with client:
        response = client.get(f"/api/documents/{document_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["id"], body["filename"], body["status"]) == (
        str(document_id),
        "receipt.txt",
        "pending",
    )
    assert body["source"] == {"label": "Text", "text": "48"}


def test_another_user_gets_404(app, pool):
    _, owner = _signed_in(app, pool, "ana")
    document_id = _insert(pool, owner, "receipt.txt", SourcePage(label="Text", text="48"))
    intruder, _ = _signed_in(app, pool, "ben")

    with intruder:
        response = intruder.get(f"/api/documents/{document_id}")
        missing = intruder.get(f"/api/documents/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == missing.json() == {"detail": "Document not found."}


def test_a_billed_charge_note_is_returned_though_the_list_hides_it(app, pool):
    client, owner = _signed_in(app, pool, "ana")
    note_id = _insert(
        pool,
        owner,
        "sub-netflix-2026-12-16-ab12cd.txt",
        SourcePage(label=db.RECURRING_CHARGE_SOURCE, text=NOTE),
    )

    with client:
        listed = client.get("/api/documents").json()["documents"]
        response = client.get(f"/api/documents/{note_id}")

    assert all(document["id"] != str(note_id) for document in listed)
    assert response.status_code == 200, response.text
    assert response.json()["filename"] == "sub-netflix-2026-12-16-ab12cd.txt"
    assert response.json()["source"] == {"label": db.RECURRING_CHARGE_SOURCE, "text": NOTE}


def test_a_signed_out_request_is_refused(app, pool):
    _, owner = _signed_in(app, pool, "ana")
    document_id = _insert(pool, owner, "receipt.txt", SourcePage(label="Text", text="48"))

    with TestClient(app) as anonymous:
        response = anonymous.get(f"/api/documents/{document_id}")

    assert response.status_code == 401
