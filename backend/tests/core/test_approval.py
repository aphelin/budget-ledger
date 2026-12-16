from decimal import Decimal
from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from ledger.approval import ApprovalConflict, ApprovalFlow
from ledger.schemas import AskRequest, DraftValues, ReviewRequest


@pytest.fixture
def draft():
    return DraftValues(
        direction="expense",
        status="paid",
        counterparty="Shop",
        description="Supplies",
        category="Office",
        amount="17.5",
        currency="EUR",
        issued_on="2026-05-02",
        paid_on="2026-05-08",
    )


def test_review_amounts_and_dates(draft):
    assert draft.confirmed("EUR").amount == Decimal("17.50")
    # Multi-currency drafts are accepted regardless of workspace base currency.
    assert draft.confirmed("USD").currency == "EUR"
    assert draft.model_copy(update={"currency": None}).confirmed("USD").currency == "USD"
    with pytest.raises(ValueError, match="Enter the payment date"):
        draft.model_copy(update={"paid_on": None}).confirmed("EUR")
    with pytest.raises(ValueError, match="Remove the payment date"):
        draft.model_copy(update={"status": "open"}).confirmed("EUR")
    with pytest.raises(ValueError, match="Complete these fields before approval"):
        DraftValues().confirmed("EUR")
    for amount in ("0", "-1", "3.1415", "NaN", "1000000000"):
        with pytest.raises(ValidationError):
            DraftValues(amount=amount)


def test_review_shape_validation(draft):
    with pytest.raises(ValidationError, match="corrected draft"):
        ReviewRequest(decision="approve")
    with pytest.raises(ValidationError, match="null draft"):
        ReviewRequest(decision="reject", draft=draft)
    with pytest.raises(ValidationError):
        AskRequest(question="What did I spend?", month="0000-12")


def test_pause_resume_same_checkpoint_and_idempotent_retry(draft):
    saved_checkpoints = InMemorySaver()
    first = ApprovalFlow(saved_checkpoints)
    document_id = uuid4()
    first.start(document_id, draft)

    resumed = ApprovalFlow(saved_checkpoints)
    pending = resumed.graph.get_state(resumed.config(document_id))
    assert pending.next == ("review_invoice",)
    assert pending.tasks[0].interrupts[0].value["document_id"] == str(document_id)
    corrected = draft.confirmed("EUR")
    assert resumed.resume(document_id, "approve", corrected) is True
    assert resumed.resume(document_id, "approve", corrected) is False
    completed = resumed.graph.get_state(resumed.config(document_id))
    assert completed.next == ()
    assert completed.values["review"]["draft"]["amount"] == "17.50"
    with pytest.raises(ApprovalConflict, match="already been reviewed"):
        resumed.resume(document_id, "reject", None)


def test_reject_records_no_new_draft(draft):
    flow = ApprovalFlow(InMemorySaver())
    document_id = uuid4()
    flow.start(document_id, draft)
    flow.resume(document_id, "reject", None)
    state = flow.graph.get_state(flow.config(document_id))
    assert state.values["review"] == {"decision": "reject", "draft": None}


def test_confirmed_normalizes_category_case_preserving_custom_ids(draft):
    confirmed = draft.confirmed("EUR")
    assert confirmed.category == "office"
    custom = draft.model_copy(update={"category": "  Co-Op_Dues  "}).confirmed("EUR")
    assert custom.category == "co-op_dues"


def test_restart_reopen_and_pending_draft_recover_completed_and_missing_checkpoints(draft):
    flow = ApprovalFlow(InMemorySaver())
    doc_id = uuid4()
    flow.start(doc_id, draft)
    first_confirmed = draft.confirmed("EUR")
    flow.resume(doc_id, "approve", first_confirmed)

    # Re-opening a previously approved document clears the old thread and allows edited approval.
    flow.restart(doc_id, first_confirmed)
    edited = first_confirmed.model_copy(update={"amount": Decimal("25.00"), "category": "supplies"})
    flow.resume(doc_id, "approve", edited)
    assert flow.graph.get_state(flow.config(doc_id)).values["review"]["draft"]["amount"] == "25.00"

    # A thread waiting for review is left alone; a recorded or missing one is reopened.
    waiting_id = uuid4()
    flow.start(waiting_id, draft)
    assert flow.reopen(waiting_id, draft) is False
    assert flow.reopen(doc_id, first_confirmed) is True
    assert flow.graph.get_state(flow.config(doc_id)).values.get("review") is None

    # A pending document with no thread at all gets one before its decision is recorded.
    seeded_id = uuid4()
    with pytest.raises(ApprovalConflict):
        flow.resume(seeded_id, "approve", first_confirmed)
    assert flow.resume(seeded_id, "approve", first_confirmed, pending_draft=draft) is True
    assert flow.graph.get_state(flow.config(seeded_id)).values["review"]["decision"] == "approve"
    # A recorded decision is never replaced through the pending-draft path.
    with pytest.raises(ApprovalConflict):
        flow.resume(seeded_id, "reject", None, pending_draft=draft)
