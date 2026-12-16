"""Embeddings and S3 writes happen outside lock-holding transactions."""

import logging
import threading
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from psycopg_pool import PoolTimeout

from ledger import api, db, search
from ledger.approval import ApprovalFlow
from ledger.circuit_breaker import CircuitOpenError
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider, ModelError
from ledger.services import entries as entry_service
from tests.core.test_api_and_db import _make_ledger_memory_store

ENTRY = {
    "direction": "expense",
    "status": "open",
    "counterparty": "Hardware Co",
    "reference": "HW-202",
    "description": "Drill bits",
    "category": "tools",
    "amount": "29.99",
    "currency": "USD",
    "issued_on": "2026-05-04",
    "paid_on": None,
}
RECEIPT = (
    b"Direction: expense\n"
    b"Status: paid\n"
    b"Counterparty: Corner Bakery\n"
    b"Description: Bread and pastries\n"
    b"Category: groceries\n"
    b"Amount: 14.20\n"
    b"Currency: USD\n"
    b"Issued on: 2026-05-09\n"
    b"Paid on: 2026-05-09\n"
)


class CountingSemaphore:
    def __init__(self):
        self.held = 0
        self._semaphore = threading.Semaphore(4)

    def acquire(self, blocking=True, timeout=None):
        acquired = self._semaphore.acquire(blocking, timeout)
        self.held += acquired
        return acquired

    def release(self):
        self.held -= 1
        self._semaphore.release()


class Ledger:
    """In-memory ledger that tracks open transactions and stores real chunk inserts."""

    def __init__(self):
        self.execute, self.documents, self.entries, _ = _make_ledger_memory_store()
        self.open_transactions = 0
        self.chunks: dict[UUID, list[tuple]] = {}
        self.statements: list[str] = []

    def _execute(self, sql, params=None):
        normalized = " ".join(sql.split())
        self.statements.append(normalized)
        if normalized.startswith("SELECT filename FROM documents WHERE id = %s"):
            row = {"filename": self.documents[params[0]]["filename"]}
            return SimpleNamespace(fetchone=lambda: row)
        if normalized.startswith("DELETE FROM chunks WHERE document_id = %s"):
            self.chunks.pop(params[0], None)
            return SimpleNamespace(fetchone=lambda: None)
        return self.execute(sql, params)

    @contextmanager
    def _cursor(self):
        def executemany(_sql, rows):
            for document_id, label, content, vector in rows:
                self.chunks.setdefault(document_id, []).append((label, content, vector))

        yield SimpleNamespace(executemany=executemany)

    @contextmanager
    def connection(self):
        self.open_transactions += 1
        try:
            yield SimpleNamespace(execute=self._execute, cursor=self._cursor)
        finally:
            self.open_transactions -= 1


class RecordingEmbedder(FixtureEmbedder):
    def __init__(self, ledger: Ledger, semaphore: CountingSemaphore):
        self.ledger = ledger
        self.semaphore = semaphore
        self.calls: list[tuple[int, int]] = []
        self.error: Exception | None = None

    def embed(self, texts):
        self.calls.append((self.ledger.open_transactions, self.semaphore.held))
        if self.error is not None:
            raise self.error
        return super().embed(texts)


@pytest.fixture
def app_ledger(monkeypatch):
    ledger = Ledger()
    semaphore = CountingSemaphore()
    embedder = RecordingEmbedder(ledger, semaphore)
    stored: dict[str, int] = {}
    deleted: list[str] = []

    def put(digest, _data, _media_type, **_kwargs):
        stored[digest] = ledger.open_transactions

    settings = Settings(_env_file=None, llm_provider="fixture", currency="USD")
    app = api.create_app(settings)
    app.state.settings = settings
    app.state.pool = ledger
    app.state.provider = FixtureProvider()
    app.state.embedder = embedder
    app.state.approval = ApprovalFlow(InMemorySaver())
    app.state.heavy_semaphore = semaphore
    app.state.originals = SimpleNamespace(
        put=put,
        get=lambda *_args, **_kwargs: b"",
        delete=lambda digest, **_kwargs: deleted.append(digest),
    )
    client = TestClient(app)
    return SimpleNamespace(
        client=client,
        app=app,
        ledger=ledger,
        embedder=embedder,
        stored=stored,
        deleted=deleted,
    )


def _create_entry(app_ledger) -> tuple[str, UUID]:
    created = app_ledger.client.post("/api/entries", json=ENTRY)
    assert created.status_code == 201, created.text
    return created.json()["id"], UUID(created.json()["document_id"])


def test_upload_embeds_inside_the_heavy_work_slot_before_any_transaction(app_ledger):
    uploaded = app_ledger.client.post(
        "/api/documents", files={"file": ("bakery.txt", RECEIPT, "text/plain")}
    )

    assert uploaded.status_code == 201, uploaded.text
    assert app_ledger.embedder.calls and set(app_ledger.embedder.calls) == {(0, 1)}
    assert set(app_ledger.stored.values()) == {0}
    document_id = UUID(uploaded.json()["id"])
    chunk_rows = app_ledger.ledger.chunks[document_id]
    assert chunk_rows and all(vector.startswith("[") for _label, _content, vector in chunk_rows)


def test_manual_entry_embeds_and_stores_its_note_before_the_transaction(app_ledger):
    _entry_id, document_id = _create_entry(app_ledger)

    assert set(app_ledger.embedder.calls) == {(0, 1)}
    assert set(app_ledger.stored.values()) == {0}
    assert len(app_ledger.ledger.chunks[document_id]) == 1


def test_manual_entry_that_fails_to_save_removes_its_stored_note(app_ledger, monkeypatch):
    def conflict(*_args, **_kwargs):
        raise db.InvoiceConflict("An entry already uses this invoice reference.")

    monkeypatch.setattr(entry_service, "record_manual_entry", conflict)

    response = app_ledger.client.post("/api/entries", json=ENTRY)

    assert response.status_code == 409
    assert app_ledger.stored
    assert list(app_ledger.stored) == app_ledger.deleted


@pytest.mark.parametrize(
    "error",
    [
        ModelError("Ollama embeddings could not complete the request."),
        CircuitOpenError("ollama-embed", retry_after=30),
    ],
)
def test_edit_keeps_previous_search_chunks_when_embedding_fails(app_ledger, error, caplog):
    entry_id, document_id = _create_entry(app_ledger)
    previous_chunks = list(app_ledger.ledger.chunks[document_id])
    app_ledger.embedder.error = error

    with caplog.at_level(logging.WARNING, logger="ledger.services.entries"):
        edited = app_ledger.client.patch(
            f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"}
        )

    assert edited.status_code == 200
    assert edited.json()["amount"] == "34.50"
    assert "Amount: 34.50" in app_ledger.ledger.documents[document_id]["source_text"]
    assert app_ledger.ledger.chunks[document_id] == previous_chunks
    assert "Kept the previous search chunks" in caplog.text


def test_edit_replaces_chunks_after_embedding_outside_the_transaction(app_ledger):
    entry_id, document_id = _create_entry(app_ledger)
    app_ledger.embedder.calls.clear()
    app_ledger.stored.clear()

    edited = app_ledger.client.patch(f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"})

    assert edited.status_code == 200
    assert set(app_ledger.embedder.calls) == {(0, 1)}
    assert set(app_ledger.stored.values()) == {0}
    ((_label, content, _vector),) = app_ledger.ledger.chunks[document_id]
    assert "Amount: 34.50" in content


def test_edit_does_not_overwrite_chunks_of_a_newer_edit(app_ledger, monkeypatch):
    entry_id, document_id = _create_entry(app_ledger)
    previous_chunks = list(app_ledger.ledger.chunks[document_id])
    embed = app_ledger.embedder.embed

    def embed_while_another_edit_commits(texts):
        app_ledger.ledger.documents[document_id]["sha256"] = "digest-of-a-newer-note"
        return embed(texts)

    monkeypatch.setattr(app_ledger.embedder, "embed", embed_while_another_edit_commits)

    edited = app_ledger.client.patch(f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"})

    assert edited.status_code == 200
    assert app_ledger.ledger.chunks[document_id] == previous_chunks
    assert "DELETE FROM chunks WHERE document_id = %s" not in app_ledger.ledger.statements


@pytest.mark.parametrize(
    "error",
    [psycopg.OperationalError("server closed the connection"), PoolTimeout("pool exhausted")],
)
def test_a_committed_edit_is_reported_saved_when_the_chunk_swap_fails(
    app_ledger, monkeypatch, caplog, error
):
    entry_id, document_id = _create_entry(app_ledger)

    def fail(*_args):
        raise error

    monkeypatch.setattr(search, "insert_chunks", fail)
    with caplog.at_level(logging.WARNING, logger="ledger.services.entries"):
        edited = app_ledger.client.patch(
            f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"}
        )

    assert edited.status_code == 200
    assert edited.json()["amount"] == "34.50"
    assert "Amount: 34.50" in app_ledger.ledger.documents[document_id]["source_text"]
    assert "Kept the previous search chunks" in caplog.text


def test_edit_reindex_deletes_only_the_owner_chunks(app_ledger):
    entry_id, _document_id = _create_entry(app_ledger)

    app_ledger.client.patch(f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"})

    statements = app_ledger.ledger.statements
    (delete,) = [sql for sql in statements if sql.startswith("DELETE FROM chunks")]
    assert delete == "DELETE FROM chunks WHERE document_id = %s AND user_id = %s"


def test_edit_reindex_skips_instead_of_waiting_when_every_heavy_slot_is_busy(app_ledger, caplog):
    entry_id, document_id = _create_entry(app_ledger)
    previous_chunks = list(app_ledger.ledger.chunks[document_id])
    semaphore = app_ledger.app.state.heavy_semaphore
    app_ledger.app.state.heavy_semaphore_timeout = 60.0
    for _ in range(4):
        assert semaphore.acquire(timeout=0)
    try:
        with caplog.at_level(logging.WARNING, logger="ledger.services.entries"):
            edited = app_ledger.client.patch(
                f"/api/entries/{entry_id}", json={**ENTRY, "amount": "34.50"}
            )
    finally:
        for _ in range(4):
            semaphore.release()

    assert edited.status_code == 200
    assert "Amount: 34.50" in app_ledger.ledger.documents[document_id]["source_text"]
    assert app_ledger.ledger.chunks[document_id] == previous_chunks
    assert "Kept the previous search chunks" in caplog.text
