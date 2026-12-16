"""Ledger entries typed in by hand or reviewed from documents, and the notes behind them."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg_pool import PoolTimeout

from ledger import db, search, subscriptions
from ledger.circuit_breaker import CircuitOpenError
from ledger.errors import NotFound
from ledger.fx import rate_between
from ledger.providers import ModelError
from ledger.schemas import ConfirmedEntry, Document, DraftValues, SourcePage
from ledger.services.common import OriginalsPurge, restart_reviews, with_inferred_category
from ledger.state import AppState, HeavyWorkBusy, heavy_work_slot
from ledger.tracing import observe

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class NoteReindex:
    """An edited note whose search chunks still hold the previous text."""

    document_id: UUID
    filename: str
    note: SourcePage
    digest: str


def apply_review(
    connection: Connection,
    document_id: UUID,
    decision: str,
    entry: ConfirmedEntry | None,
    *,
    user_id: UUID,
    purged_digests: list[str] | None = None,
    reverted_documents: list[dict] | None = None,
) -> Document:
    """Record a review decision; recurring approvals may replace an auto-billed cycle entry.

    A caller that locks rows first takes ``subscriptions.lock_user_billing`` before them for a
    recurring entry. See ``db.delete_entry`` for ``purged_digests`` and ``reverted_documents``.
    """
    if entry is not None:
        if entry.is_recurring:
            subscriptions.lock_user_billing(connection, user_id)
        entry_id = db.save_entry(connection, document_id, entry, user_id=user_id)
        if entry.is_recurring:
            subscriptions.link_or_create_subscription_from_review(
                connection,
                document_id=document_id,
                entry_id=entry_id,
                entry=entry,
                user_id=user_id,
                purged_digests=purged_digests,
                reverted_documents=reverted_documents,
            )
    return db.record_review(connection, document_id, decision, entry, user_id=user_id)


def record_manual_entry(
    connection: Connection,
    document_id: UUID,
    filename: str,
    digest: str,
    entry: ConfirmedEntry,
    note: SourcePage,
    *,
    user_id: UUID,
    base_currency: str,
    purged_digests: list[str] | None = None,
    reverted_documents: list[dict] | None = None,
) -> dict:
    """Write a typed-in entry with its note as an approved document, linking a recurring one."""
    rate_between(entry.currency, base_currency)
    if entry.is_recurring:
        subscriptions.lock_user_billing(connection, user_id)
    db.lock_invoice(
        connection,
        user_id=user_id,
        direction=entry.direction,
        currency=entry.currency,
        counterparty=entry.counterparty,
        reference=entry.reference,
    )
    db.insert_document(
        connection,
        document_id,
        filename,
        "text/plain",
        digest,
        entry,
        note,
        user_id=user_id,
        status="approved",
    )
    try:
        row = db.insert_entry(connection, uuid4(), document_id, entry, user_id=user_id)
    except UniqueViolation as exc:
        raise db.InvoiceConflict("An entry already uses this invoice reference.") from exc
    if not entry.is_recurring:
        return db.entry_with_cadence(row, None, base_currency=base_currency)

    subscriptions.link_or_create_subscription_from_review(
        connection,
        document_id=document_id,
        entry_id=row["id"],
        entry=entry,
        user_id=user_id,
        purged_digests=purged_digests,
        reverted_documents=reverted_documents,
    )
    # Linking may move the charge onto the billing date of the cycle it pays.
    linked = connection.execute(
        "SELECT subscription_id, billing_period_date FROM entries WHERE id = %s AND user_id = %s",
        (row["id"], user_id),
    ).fetchone()
    cadence = {
        "cadence_unit": entry.cadence_unit,
        "cadence_interval": entry.cadence_interval,
        "billing_day": entry.billing_day,
        "billing_month": entry.billing_month,
    }
    return db.entry_with_cadence(row | linked, cadence, base_currency=base_currency)


def create_entry(state: AppState, user_id: UUID, draft: DraftValues) -> dict:
    """Record a typed-in entry: index and store its note, then write it in one transaction.

    Raises ValueError for an incomplete entry, ModelError when the note cannot be indexed and
    a botocore error when it cannot be stored.
    """
    entry = with_inferred_category(draft).confirmed(state.settings.currency)

    document_id = uuid4()
    filename = manual_entry_filename(entry.counterparty, document_id)
    note = SourcePage(label=db.MANUAL_ENTRY_SOURCE, text=manual_entry_note(document_id, entry))
    data = note.text.encode("utf-8")
    digest = sha256(data).hexdigest()
    with heavy_work_slot(state), observe(state.settings, "document.index", {"page_count": 1}):
        chunk_rows = search.embed_chunks([note], filename, state.embedder)
    state.originals.put(digest, data, "text/plain", user_id=user_id)

    purge = OriginalsPurge()
    reverted: list[dict] = []
    try:
        with state.pool.connection() as connection:
            created = record_manual_entry(
                connection,
                document_id,
                filename,
                digest,
                entry,
                note,
                user_id=user_id,
                base_currency=state.settings.currency,
                purged_digests=purge.digests,
                reverted_documents=reverted,
            )
            search.insert_chunks(connection, document_id, chunk_rows)
            restart_reviews(state.approval.in_transaction(connection), reverted)
            purge.seal(connection)
    except BaseException:
        # The note names this entry's new ID, so no other document shares its key.
        state.originals.delete(digest, user_id=user_id)
        raise
    # A recurring entry can take over an auto-billed cycle, whose note is purged after commit.
    purge.run(state.originals, user_id)
    return created


def update_entry(
    state: AppState, user_id: UUID, entry_id: UUID, draft: DraftValues
) -> tuple[dict, NoteReindex | None]:
    """Replace an entry's values; a generated note is rewritten and returned for reindexing.

    Run ``reindex_note`` on the returned job after responding: the old chunks stay searchable
    until the new ones are ready.
    """
    entry = draft.confirmed(state.settings.currency)
    purge = OriginalsPurge()
    with state.pool.connection() as connection:
        updated = db.update_entry(
            connection, entry_id, entry, user_id=user_id, base_currency=state.settings.currency
        )
        if updated is None:
            raise NotFound("Entry not found.")
        document = db.find_document(
            connection, UUID(updated["document_id"]), for_update=True, user_id=user_id
        )
        reindex = None
        if db.is_manual_document(document):
            reindex = _rewrite_note(connection, document, entry, updated, purge, user_id=user_id)
        purge.seal(connection)

    if reindex is not None:
        try:
            state.originals.put(
                reindex.digest, reindex.note.text.encode("utf-8"), "text/plain", user_id=user_id
            )
        except (BotoCoreError, ClientError) as exc:
            # The file route serves manual and recurring notes from source_text when S3 misses.
            logger.warning(
                "Could not store edited entry note %s in S3: %s", reindex.document_id, exc
            )
    purge.run(state.originals, user_id)
    return updated, reindex


def _rewrite_note(
    connection: Connection,
    document: dict,
    entry: ConfirmedEntry,
    updated: dict,
    purge: OriginalsPurge,
    *,
    user_id: UUID,
) -> NoteReindex:
    document_id = document["id"]
    if document["source_label"] == db.RECURRING_CHARGE_SOURCE:
        text = recurring_entry_note(document_id, entry, updated)
    else:
        text = manual_entry_note(document_id, entry)
    digest = sha256(text.encode("utf-8")).hexdigest()
    db.update_document_source(
        connection, document_id, source_text=text, digest=digest, user_id=user_id
    )
    old_digest = document["sha256"]
    if old_digest != digest and not db.has_document_digest(connection, old_digest, user_id=user_id):
        purge.add(old_digest)
    return NoteReindex(
        document_id=document_id,
        filename=document["filename"],
        note=SourcePage(label=document["source_label"] or db.MANUAL_ENTRY_SOURCE, text=text),
        digest=digest,
    )


def reindex_note(state: AppState, user_id: UUID, job: NoteReindex) -> None:
    """Swap a note's search chunks once new vectors exist, so a failure keeps the old ones.

    Nobody waits for this, so a busy server skips it rather than tying up a worker thread
    until a heavy-work slot frees up.
    """
    try:
        with (
            heavy_work_slot(state, wait=False),
            observe(state.settings, "document.index", {"page_count": 1}),
        ):
            chunk_rows = search.embed_chunks([job.note], job.filename, state.embedder)
        with state.pool.connection() as connection:
            document = db.find_document(
                connection, job.document_id, for_update=True, user_id=user_id
            )
            if document is None or document["sha256"] != job.digest:
                # A later edit changed the note and indexes its own text.
                return
            search.replace_chunks(connection, job.document_id, chunk_rows, user_id=user_id)
    except (ModelError, CircuitOpenError, HeavyWorkBusy, psycopg.Error, PoolTimeout) as exc:
        logger.warning(
            "Kept the previous search chunks for edited entry note %s: %s", job.document_id, exc
        )


def delete_entry(state: AppState, user_id: UUID, entry_id: UUID) -> None:
    """Delete an entry, reopening the reviews of documents it reverts to pending."""
    purge = OriginalsPurge()
    reverted: list[dict] = []
    with state.pool.connection() as connection:
        deleted = db.delete_entry(
            connection,
            entry_id,
            user_id=user_id,
            reverted_documents=reverted,
            purged_digests=purge.digests,
        )
        if not deleted:
            raise NotFound("Entry not found.")
        restart_reviews(state.approval.in_transaction(connection), reverted)
        purge.seal(connection)
    purge.run(state.originals, user_id)


def manual_entry_filename(counterparty: str, document_id: UUID) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", counterparty.lower()).strip("-")[:40] or "entry"
    return f"manual-{slug}-{document_id.hex[:8]}.txt"


def manual_entry_note(document_id: UUID, entry: ConfirmedEntry) -> str:
    return _note(
        "MANUAL LEDGER ENTRY",
        [("Record ID", document_id)],
        entry,
        details=[],
    )


def recurring_entry_note(document_id: UUID, entry: ConfirmedEntry, updated: dict) -> str:
    ids: list[tuple[str, object]] = [("Record ID", document_id)]
    if updated.get("subscription_id"):
        ids.append(("Subscription ID", updated["subscription_id"]))
    cycle_date = updated.get("billing_period_date") or entry.charged_on.isoformat()
    return _note(
        "RECURRING SUBSCRIPTION CHARGE",
        ids,
        entry,
        details=[
            ("Cadence", updated.get("cadence_label") or "Recurring"),
            ("Billing cycle date", cycle_date),
        ],
    )


def _note(
    title: str,
    ids: list[tuple[str, object]],
    entry: ConfirmedEntry,
    *,
    details: list[tuple[str, object]],
) -> str:
    lines: list[tuple[str, object]] = [
        *ids,
        ("Direction", entry.direction),
        ("Status", entry.status),
        ("Counterparty", entry.counterparty),
    ]
    if entry.reference:
        lines.append(("Reference", entry.reference))
    lines += [
        ("Description", entry.description),
        ("Category", entry.category),
        *details,
        ("Amount", f"{entry.amount:.2f}"),
        ("Currency", entry.currency),
        ("Issued on", entry.issued_on.isoformat()),
    ]
    if entry.paid_on:
        lines.append(("Paid on", entry.paid_on.isoformat()))
    if entry.evidence:
        lines.append(("Evidence", entry.evidence))
    return "\n".join([title, *(f"{label}: {value}" for label, value in lines)]) + "\n"
