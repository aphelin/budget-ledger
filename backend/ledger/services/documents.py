"""Uploaded documents: extraction into a draft, human review, and the stored original."""

from __future__ import annotations

from hashlib import sha256
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError

from ledger import db, search, subscriptions
from ledger.approval import ALREADY_REVIEWED, ApprovalConflict
from ledger.categorize import taxonomy_category_ids
from ledger.documents import (
    MAX_FILE_BYTES,
    DocumentError,
    clean_filename,
    contains_excerpt,
    read_document,
)
from ledger.errors import Conflict, NotFound
from ledger.schemas import Document, DraftValues, SourcePage
from ledger.services import entries as entry_service
from ledger.services.common import OriginalsPurge, restart_reviews, with_inferred_category
from ledger.state import AppState, heavy_work_slot
from ledger.tracing import observe

DUPLICATE_UPLOAD = "This file has already been uploaded."


def upload_document(
    state: AppState, user_id: UUID, raw_filename: str | None, data: bytes
) -> Document:
    """Extract a draft from an uploaded file and queue it for review.

    The model and embedding calls run before the transaction opens, and the original is stored
    in S3 before it, so no lock waits on them. Raises DocumentError for unreadable files and
    the provider's errors when extraction fails.
    """
    filename = clean_filename(raw_filename)
    if len(data) > MAX_FILE_BYTES:
        raise DocumentError("The maximum upload size is 8 MiB.", 413)
    digest = sha256(data).hexdigest()
    with state.pool.connection() as connection:
        if db.has_original(connection, digest, user_id=user_id):
            raise Conflict(DUPLICATE_UPLOAD)
        taxonomy, _is_custom = db.get_user_categories(connection, user_id=user_id)

    with heavy_work_slot(state):
        with observe(state.settings, "document.parse", {"byte_count": len(data)}):
            media_type, pages = read_document(filename, data)
        draft = _extract_draft(state, pages, taxonomy_category_ids(taxonomy))
        with observe(state.settings, "document.index", {"page_count": len(pages)}):
            chunk_rows = search.embed_chunks(pages, filename, state.embedder)
    source, draft = _evidence_page(pages, draft)

    # The key is the user and content digest, so if the transaction fails the object is an
    # orphan that the next upload of the same file overwrites, and nothing needs undoing.
    state.originals.put(digest, data, media_type, user_id=user_id)

    document_id = uuid4()
    with state.pool.connection() as connection:
        db.lock(connection, f"document:{user_id}:{digest}")
        if db.has_original(connection, digest, user_id=user_id):
            raise Conflict(DUPLICATE_UPLOAD)
        approval = state.approval.in_transaction(connection)
        for old_id in db.delete_rejected_originals(connection, digest, user_id=user_id):
            approval.reset(old_id)
        document = db.insert_document(
            connection, document_id, filename, media_type, digest, draft, source, user_id=user_id
        )
        search.insert_chunks(connection, document_id, chunk_rows)
        approval.start(document_id, draft)
    return document


def _extract_draft(state: AppState, pages: list[SourcePage], categories: list[str]) -> DraftValues:
    text = "\n\n".join(f"[{page.label}]\n{page.text}" for page in pages)
    with observe(state.settings, "document.extract", {"page_count": len(pages)}):
        draft = state.provider.extract(text, categories=categories)
    return with_inferred_category(draft)


def _evidence_page(pages: list[SourcePage], draft: DraftValues) -> tuple[SourcePage, DraftValues]:
    """Return the page that quotes the draft's evidence, dropping evidence no page quotes."""
    if draft.evidence:
        for page in pages:
            if contains_excerpt(page, draft.evidence):
                return page, draft
    return pages[0], draft.model_copy(update={"evidence": None})


def review_document(
    state: AppState,
    user_id: UUID,
    document_id: UUID,
    decision: str,
    draft: DraftValues | None,
) -> Document:
    """Apply a review decision, answering a retry of the recorded decision with the document.

    The row lock serialises submits. The checkpoint holds the decision that reached the ledger,
    so it answers a retry and refuses any other decision. Recording it first is safe: the write
    commits or rolls back with the ledger changes. Raises ValueError for an incomplete draft or
    evidence the source does not quote.
    """
    entry = draft.confirmed(state.settings.currency) if draft else None
    purge = OriginalsPurge()
    reverted: list[dict] = []
    with state.pool.connection() as connection:
        if entry is not None and entry.is_recurring:
            # Billing before the row, in create_subscription's order: a subscription that
            # cites this document locks both, and the reverse order deadlocks with it.
            subscriptions.lock_user_billing(connection, user_id)
        row = db.find_document(connection, document_id, for_update=True, user_id=user_id)
        if row is None:
            raise NotFound("Document not found.")
        document = db.document_from_row(row)
        if entry and entry.evidence and not (
            document.source and contains_excerpt(document.source, entry.evidence)
        ):
            raise ValueError("The evidence must appear in the source text.")
        approval = state.approval.in_transaction(connection)
        pending_draft = (document.draft or DraftValues()) if document.status == "pending" else None
        if not approval.resume(document_id, decision, entry, pending_draft=pending_draft):
            return document
        if document.status != "pending":
            raise ApprovalConflict(ALREADY_REVIEWED)

        reviewed = entry_service.apply_review(
            connection,
            document_id,
            decision,
            entry,
            user_id=user_id,
            purged_digests=purge.digests,
            reverted_documents=reverted,
        )
        restart_reviews(approval, reverted)
        if decision == "reject" and not db.has_original(connection, row["sha256"], user_id=user_id):
            purge.add(row["sha256"])
        purge.seal(connection)

    # Approving a recurring receipt can replace an auto-billed cycle, whose note is purged too.
    purge.run(state.originals, user_id)
    return reviewed


def original_file(state: AppState, user_id: UUID, document_id: UUID) -> tuple[dict, bytes]:
    """Return a document row and its original file."""
    with state.pool.connection() as connection:
        row = db.find_document(connection, document_id, user_id=user_id)
    if row is None:
        raise NotFound("Document not found.")
    try:
        return row, state.originals.get(row["sha256"], user_id=user_id)
    except (BotoCoreError, ClientError):
        # Generated notes keep their full text in the database, so S3 is only a copy of it.
        if row["media_type"] == "text/plain" and row["source_text"] and row["source_label"] in (
            db.MANUAL_ENTRY_SOURCE,
            db.RECURRING_CHARGE_SOURCE,
        ):
            return row, row["source_text"].encode("utf-8")
        raise
