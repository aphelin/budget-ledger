"""The review route answers repeated submits from the LangGraph checkpoint."""

from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from ledger import api, db, search
from ledger.approval import ApprovalFlow
from ledger.schemas import DraftValues
from ledger.services import entries as entry_service
from tests.core.test_api_and_db import _client_with_state, _fake_pool, _make_ledger_memory_store

RECEIPT = (
    b"Direction: expense\n"
    b"Status: paid\n"
    b"Counterparty: Corner Bakery\n"
    b"Reference: BAK-310\n"
    b"Description: Bread and pastries\n"
    b"Category: groceries\n"
    b"Amount: 48.00\n"
    b"Currency: USD\n"
    b"Issued on: 2026-05-09\n"
    b"Paid on: 2026-05-09\n"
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


@pytest.fixture
def ledger(monkeypatch):
    execute, documents, entries, _chunks = _make_ledger_memory_store()
    monkeypatch.setattr(search, "insert_chunks", lambda *_args: None)
    client, app = _client_with_state(pool=_fake_pool(execute))
    app.state.approval = ApprovalFlow(InMemorySaver())
    return client, app, documents, entries


def _upload(client) -> UUID:
    response = client.post("/api/documents", files={"file": ("bakery.txt", RECEIPT, "text/plain")})
    assert response.status_code == 201, response.text
    return UUID(response.json()["id"])


def test_repeated_submit_is_answered_from_the_recorded_decision(ledger):
    client, _app, documents, entries = ledger
    document_id = _upload(client)
    review_url = f"/api/documents/{document_id}/review"

    approved = client.post(review_url, json={"decision": "approve", "draft": DRAFT})
    assert approved.status_code == 200
    (entry_id,) = entries
    edited = {**DRAFT, "amount": "52.00"}
    assert client.patch(f"/api/entries/{entry_id}", json=edited).status_code == 200
    assert documents[document_id]["draft"]["amount"] == "52.00"

    # A network retry of the original submit still succeeds and does not write again, even
    # though the document's draft has since been edited.
    retry = client.post(review_url, json={"decision": "approve", "draft": DRAFT})
    assert retry.status_code == 200
    assert retry.json()["draft"]["amount"] == "52.00"
    assert entries[entry_id]["amount"] == Decimal("52.00")

    # The edited draft was never submitted as a review, so it is a different decision.
    never_submitted = client.post(review_url, json={"decision": "approve", "draft": edited})
    assert never_submitted.status_code == 409

    conflict = client.post(review_url, json={"decision": "reject"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "This document has already been reviewed."
    assert documents[document_id]["status"] == "approved"
    assert len(entries) == 1


def test_review_after_an_api_restart_resumes_the_saved_checkpoint(ledger):
    client, app, documents, _entries = ledger
    saved = InMemorySaver()
    app.state.approval = ApprovalFlow(saved)
    document_id = _upload(client)

    app.state.approval = ApprovalFlow(saved)
    approved = client.post(
        f"/api/documents/{document_id}/review", json={"decision": "approve", "draft": DRAFT}
    )

    assert approved.status_code == 200
    assert documents[document_id]["status"] == "approved"
    flow = app.state.approval
    recorded = flow.graph.get_state(flow.config(document_id)).values["review"]
    assert recorded["decision"] == "approve"
    assert recorded["draft"]["amount"] == "48.00"


def test_a_different_decision_is_refused_by_the_checkpoint_before_any_ledger_write(
    ledger, monkeypatch
):
    client, _app, documents, entries = ledger
    document_id = _upload(client)
    review_url = f"/api/documents/{document_id}/review"
    assert client.post(review_url, json={"decision": "approve", "draft": DRAFT}).status_code == 200

    def apply_review(*_args, **_kwargs):
        raise AssertionError("A refused decision must not reach the ledger.")

    monkeypatch.setattr(entry_service, "apply_review", apply_review)
    rejected = client.post(review_url, json={"decision": "reject"})

    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "This document has already been reviewed."
    assert documents[document_id]["status"] == "approved"
    assert len(entries) == 1


def test_startup_reopens_pending_documents_whose_thread_holds_a_stale_decision(ledger, monkeypatch):
    client, app, documents, _entries = ledger
    document_id = _upload(client)
    flow = app.state.approval
    # Releases that checkpointed outside the ledger transaction could record a decision whose
    # ledger write then rolled back, leaving the document pending.
    flow.resume(document_id, "approve", DraftValues.model_validate(DRAFT).confirmed("USD"))
    monkeypatch.setattr(
        db,
        "pending_documents",
        lambda _connection: [{"id": document_id, "draft": documents[document_id]["draft"]}],
    )
    monkeypatch.setattr(db, "lock", lambda *_args: None)

    api._reopen_pending_reviews(SimpleNamespace(connection=lambda: nullcontext(None)), flow)

    assert flow.graph.get_state(flow.config(document_id)).values.get("review") is None
    rejected = client.post(f"/api/documents/{document_id}/review", json={"decision": "reject"})
    assert rejected.status_code == 200
    assert documents[document_id]["status"] == "rejected"


@pytest.mark.parametrize("status", ["approved", "rejected"])
def test_a_reviewed_document_without_a_thread_is_never_reviewed_again(ledger, status):
    client, app, documents, entries = ledger
    document_id = _upload(client)
    documents[document_id]["status"] = status
    app.state.approval = ApprovalFlow(InMemorySaver())

    retry = client.post(
        f"/api/documents/{document_id}/review", json={"decision": "approve", "draft": DRAFT}
    )

    assert retry.status_code == 409
    assert documents[document_id]["status"] == status
    assert entries == {}
