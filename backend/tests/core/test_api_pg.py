"""The running app against a real PostgreSQL: startup, and reviews checkpointed with the ledger.

Set LEDGER_TEST_DATABASE_URL to a disposable pgvector database to run these tests; the ledger
and checkpoint tables in it are truncated between tests. Without it the module is skipped.
"""

import os
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger import api, auth, db, schemas
from ledger.approval import ApprovalFlow
from ledger.config import Settings
from ledger.providers import PostgresUsageStore
from ledger.schemas import DraftValues

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set LEDGER_TEST_DATABASE_URL to a disposable pgvector database"
)

RECEIPT = (
    "Direction: expense\n"
    "Status: paid\n"
    "Counterparty: Corner Bakery\n"
    "Reference: BAK-{n}\n"
    "Description: Bread and pastries\n"
    "Category: groceries\n"
    "Amount: 48.00\n"
    "Currency: USD\n"
    "Issued on: 2026-05-09\n"
    "Paid on: 2026-05-09\n"
)
DRAFT = {
    "direction": "expense",
    "status": "paid",
    "counterparty": "Corner Bakery",
    "reference": "BAK-310",
    "description": "Bread and pastries",
    "category": "groceries",
    "amount": "48.00",
    "currency": "USD",
    "issued_on": "2026-05-09",
    "paid_on": "2026-05-09",
    "evidence": None,
}


class MemoryOriginals:
    def __init__(self, _settings=None):
        self.objects: dict[str, bytes] = {}

    def ensure_bucket(self):
        pass

    def close(self):
        pass

    def put(self, digest, data, _media_type, *, user_id=None):
        self.objects[digest] = data

    def get(self, digest, *, user_id=None):
        return self.objects[digest]

    def delete(self, digest, *, user_id=None, delete_legacy=False):
        self.objects.pop(digest, None)


def _thread_state(document_id: UUID):
    with PostgresSaver.from_conn_string(DATABASE_URL) as saver:
        flow = ApprovalFlow(saver)
        return flow.graph.get_state(flow.config(document_id))


def _insert_pending(conn, digest: str) -> UUID:
    document_id = uuid4()
    conn.execute(
        """
        INSERT INTO documents (id, user_id, filename, media_type, sha256, draft,
                               source_label, source_text)
        VALUES (%s, %s, 'seeded.txt', 'text/plain', %s, %s, 'Text', 'Corner Bakery 48.00')
        """,
        (document_id, auth.DEMO_USER_ID, digest, Jsonb(DRAFT)),
    )
    return document_id


@pytest.fixture
def app(monkeypatch):
    with ConnectionPool(
        DATABASE_URL, min_size=1, max_size=2, open=True, kwargs={"row_factory": dict_row}
    ) as pool:
        db.setup(pool)
        with PostgresSaver.from_conn_string(DATABASE_URL) as saver:
            saver.setup()
        with pool.connection() as conn:
            conn.execute(
                "TRUNCATE chunks, entries, subscriptions, documents, sessions, token_usage, "
                "checkpoints, checkpoint_blobs, checkpoint_writes CASCADE"
            )
    monkeypatch.setattr(api, "Originals", MemoryOriginals)
    settings = Settings(
        _env_file=None,
        database_url=DATABASE_URL,
        llm_provider="fixture",
        ledger_timezone="Pacific/Kiritimati",
    )
    yield api.create_app(settings)
    schemas.configure_ledger_timezone("UTC")


def _review(client, document_id: UUID, decision: str, draft: dict | None = None):
    payload = {"decision": decision, "draft": draft}
    return client.post(f"/api/documents/{document_id}/review", json=payload)


def _upload(client, n: int) -> UUID:
    data = RECEIPT.format(n=n).encode()
    files = {"file": (f"bakery-{n}.txt", data, "text/plain")}
    response = client.post("/api/documents", files=files)
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def test_startup_configures_the_timezone_usage_store_and_review_threads(app):
    with ConnectionPool(DATABASE_URL, open=True, kwargs={"row_factory": dict_row}) as pool:
        with pool.connection() as conn:
            unthreaded = _insert_pending(conn, "seeded-without-thread")
            stale = _insert_pending(conn, "seeded-with-stale-decision")
        with pool.connection() as conn:
            flow = ApprovalFlow(PostgresSaver(pool)).in_transaction(conn)
            flow.start(stale, DraftValues.model_validate(DRAFT))
            flow.resume(stale, "reject", None)

    with TestClient(app) as client:
        meta = client.get("/api/meta").json()
        assert (meta["timezone"], meta["today"]) == (
            "Pacific/Kiritimati",
            schemas.ledger_today().isoformat(),
        )
        assert isinstance(app.state.provider.usage_store, PostgresUsageStore)
        for document_id in (unthreaded, stale):
            state = _thread_state(document_id)
            assert state.next == ("review_invoice",)
            assert state.values.get("review") is None
        approved = _review(client, stale, "approve", DRAFT)
        assert approved.status_code == 200, approved.text


def test_a_review_whose_ledger_write_fails_leaves_no_recorded_decision(app):
    with TestClient(app) as client:
        first = _upload(client, 310)
        second = _upload(client, 311)
        assert _review(client, first, "approve", DRAFT).status_code == 200

        # Same invoice reference with another amount: the ledger refuses it and rolls back.
        refused = _review(client, second, "approve", {**DRAFT, "amount": "50.00"})
        assert refused.status_code == 409
        assert _thread_state(second).values.get("review") is None

        merged = _review(client, second, "approve", DRAFT)
        assert merged.status_code == 200, merged.text
        assert _review(client, second, "approve", DRAFT).status_code == 200
        conflict = _review(client, second, "reject")
        assert conflict.status_code == 409
        assert conflict.json()["detail"] == "This document has already been reviewed."
        recorded = _thread_state(second).values["review"]
        assert (recorded["decision"], recorded["draft"]["amount"]) == ("approve", "48.00")


def test_deleting_an_entry_reopens_its_review_in_the_same_transaction(app):
    with TestClient(app) as client:
        document_id = _upload(client, 312)
        draft = {**DRAFT, "reference": "BAK-312"}
        assert _review(client, document_id, "approve", draft).status_code == 200
        (entry,) = client.get("/api/overview", params={"month": "2026-05"}).json()["entries"]

        assert client.delete(f"/api/entries/{entry['id']}").status_code == 200

        state = _thread_state(document_id)
        assert state.next == ("review_invoice",)
        assert state.values.get("review") is None
        edited = {**draft, "amount": "52.00"}
        assert _review(client, document_id, "approve", edited).status_code == 200
