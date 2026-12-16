"""Ledger overview, entries, budgets, and category taxonomy endpoints."""

from __future__ import annotations

import logging
import re
from calendar import monthrange
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid4

import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from psycopg_pool import PoolTimeout

from ledger import db, search, subscriptions
from ledger.categorize import infer_category
from ledger.circuit_breaker import CircuitOpenError
from ledger.providers import ModelError
from ledger.routers.deps import (
    _RATE_LIMIT_ENTRIES_PER_MIN,
    HeavyWorkBusy,
    _delete_original,
    _enforce_user_and_ip_rate_limit,
    _heavy_work_slot,
    _put_original,
    _restart_approval_threads,
    get_state,
    rate_limit_writes,
    require_user_id,
)
from ledger.schemas import (
    BudgetList,
    BudgetUpdateRequest,
    CategoryTaxonomyResponse,
    CategoryTaxonomyUpdateRequest,
    DraftValues,
    Entry,
    Month,
    Overview,
    SourcePage,
    ledger_today,
)
from ledger.tracing import observe

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ledger"], dependencies=[Depends(rate_limit_writes)])


def _manual_entry_filename(counterparty: str, document_id: UUID) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", counterparty.lower()).strip("-")[:40] or "entry"
    return f"manual-{slug}-{document_id.hex[:8]}.txt"


def _manual_entry_note(document_id: UUID, entry: DraftValues) -> str:
    assert entry.amount is not None and entry.issued_on is not None
    lines = [
        "MANUAL LEDGER ENTRY",
        f"Record ID: {document_id}",
        f"Direction: {entry.direction}",
        f"Status: {entry.status}",
        f"Counterparty: {entry.counterparty}",
    ]
    if entry.reference:
        lines.append(f"Reference: {entry.reference}")
    lines.extend(
        [
            f"Description: {entry.description}",
            f"Category: {entry.category}",
            f"Amount: {entry.amount:.2f}",
            f"Currency: {entry.currency}",
            f"Issued on: {entry.issued_on.isoformat()}",
        ]
    )
    if entry.paid_on:
        lines.append(f"Paid on: {entry.paid_on.isoformat()}")
    if entry.evidence:
        lines.append(f"Evidence: {entry.evidence}")
    return "\n".join(lines) + "\n"


def _recurring_entry_note(document_id: UUID, entry: DraftValues, updated: dict) -> str:
    assert entry.amount is not None and entry.issued_on is not None
    sub_id = updated.get("subscription_id")
    cadence_label = updated.get("cadence_label") or "Recurring"
    cycle_date = updated.get("billing_period_date") or (
        entry.paid_on.isoformat() if entry.paid_on else entry.issued_on.isoformat()
    )
    lines = [
        "RECURRING SUBSCRIPTION CHARGE",
        f"Record ID: {document_id}",
    ]
    if sub_id:
        lines.append(f"Subscription ID: {sub_id}")
    lines.extend(
        [
            f"Direction: {entry.direction}",
            f"Status: {entry.status}",
            f"Counterparty: {entry.counterparty}",
        ]
    )
    if entry.reference:
        lines.append(f"Reference: {entry.reference}")
    lines.extend(
        [
            f"Description: {entry.description}",
            f"Category: {entry.category}",
            f"Cadence: {cadence_label}",
            f"Billing cycle date: {cycle_date}",
            f"Amount: {entry.amount:.2f}",
            f"Currency: {entry.currency}",
            f"Issued on: {entry.issued_on.isoformat()}",
        ]
    )
    if entry.paid_on:
        lines.append(f"Paid on: {entry.paid_on.isoformat()}")
    if entry.evidence:
        lines.append(f"Evidence: {entry.evidence}")
    return "\n".join(lines) + "\n"


@router.get("/api/overview", response_model=Overview)
def overview(
    request: Request,
    month: Month | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    start_month: Month | None = None,
    end_month: Month | None = None,
    materialize: bool = True,
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    has_date_range = start_date is not None or end_date is not None
    has_month_range = start_month is not None or end_month is not None
    if has_date_range and has_month_range:
        raise HTTPException(
            status_code=422, detail="Provide either a date range or a month range, not both."
        )
    if has_date_range:
        if start_date is None or end_date is None:
            raise HTTPException(
                status_code=422, detail="Provide both start_date and end_date."
            )
        if start_date > end_date:
            raise HTTPException(
                status_code=422, detail="start_date must be on or before end_date."
            )
        if materialize:
            subscriptions.materialize_due_subscriptions_pool(
                state.pool,
                user_id=user_id,
                originals=getattr(state, "originals", None),
            )
        return db.summarize_range(
            state.pool,
            start_date,
            end_date,
            currency=state.settings.currency,
            user_id=user_id,
        )
    if has_month_range:
        if start_month is None or end_month is None:
            raise HTTPException(
                status_code=422, detail="Provide both start_month and end_month."
            )
        try:
            start = date.fromisoformat(f"{start_month}-01")
            end_first = date.fromisoformat(f"{end_month}-01")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Select a valid month range.") from exc
        end = end_first.replace(day=monthrange(end_first.year, end_first.month)[1])
        if start > end:
            raise HTTPException(
                status_code=422, detail="start_month must be on or before end_month."
            )
        if materialize:
            subscriptions.materialize_due_subscriptions_pool(
                state.pool,
                user_id=user_id,
                originals=getattr(state, "originals", None),
            )
        return db.summarize_range(
            state.pool,
            start,
            end,
            month=end_month,
            currency=state.settings.currency,
            user_id=user_id,
        )

    selected = month or ledger_today().strftime("%Y-%m")
    try:
        date.fromisoformat(f"{selected}-01")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Select a valid month.") from exc
    if materialize:
        subscriptions.materialize_due_subscriptions_pool(
            state.pool,
            user_id=user_id,
            originals=getattr(state, "originals", None),
        )
    return db.summarize(
        state.pool, selected, currency=state.settings.currency, user_id=user_id
    )


@router.get("/api/budgets", response_model=BudgetList)
def get_budgets(request: Request) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        budgets = db.list_budgets(
            connection, currency=state.settings.currency, user_id=user_id
        )
    return {"currency": state.settings.currency, "budgets": budgets}


@router.put("/api/budgets", response_model=BudgetList)
def put_budgets(request: Request, payload: BudgetUpdateRequest) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        with state.pool.connection() as connection:
            budgets = db.replace_budgets(
                connection, payload.budgets, currency=state.settings.currency, user_id=user_id
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"currency": state.settings.currency, "budgets": budgets}


@router.get("/api/categories", response_model=CategoryTaxonomyResponse)
def get_categories(request: Request) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        items, is_custom = db.get_user_categories(connection, user_id=user_id)
    return {"categories": items, "is_custom": is_custom}


@router.put("/api/categories", response_model=CategoryTaxonomyResponse)
def put_categories(request: Request, payload: CategoryTaxonomyUpdateRequest) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        with state.pool.connection() as connection:
            saved = db.save_user_categories(connection, payload.categories, user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"categories": saved, "is_custom": True}


@router.delete("/api/categories", response_model=CategoryTaxonomyResponse)
def delete_categories(request: Request) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        db.delete_user_categories(connection, user_id=user_id)
    return {"categories": [], "is_custom": False}


@router.post("/api/entries", status_code=201, response_model=Entry)
def create_entry(request: Request, payload: DraftValues) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    _enforce_user_and_ip_rate_limit(
        request,
        "entries_create",
        _RATE_LIMIT_ENTRIES_PER_MIN,
        user_id,
    )
    inferred = infer_category(
        payload.counterparty, payload.description, payload.direction, payload.category
    )
    candidate = (
        payload.model_copy(update={"category": inferred})
        if inferred and inferred != payload.category
        else payload
    )
    try:
        entry = candidate.confirmed(state.settings.currency)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    assert entry.counterparty is not None
    document_id = uuid4()
    filename = _manual_entry_filename(entry.counterparty, document_id)
    note = _manual_entry_note(document_id, entry)
    source = SourcePage(label="Manual entry", text=note)
    data = note.encode("utf-8")
    digest = sha256(data).hexdigest()

    try:
        with _heavy_work_slot(request):
            with observe(state.settings, "document.index", {"page_count": 1}):
                chunk_rows = search.embed_chunks([source], filename, state.embedder)
    except ModelError as exc:
        raise HTTPException(
            status_code=502, detail="The model could not index this entry."
        ) from exc
    try:
        _put_original(state.originals, digest, data, "text/plain", user_id)
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The manual entry note could not be stored."
        ) from exc

    purged: list[str] = []
    committed = False
    try:
        with state.pool.connection() as connection:
            created = db.create_manual_entry(
                connection,
                document_id,
                filename,
                digest,
                entry,
                source,
                user_id=user_id,
                base_currency=state.settings.currency,
                purged_digests=purged,
            )
            search.insert_chunks(connection, document_id, chunk_rows)
            legacy = {
                digest for digest in purged if not db.has_any_document_digest(connection, digest)
            }
        committed = True
    except db.InvoiceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if not committed:
            # The note names this entry's new ID, so no other document shares its key.
            _delete_original(state.originals, digest, user_id)
    # A recurring entry can take over an auto-billed cycle, whose note is purged after commit.
    for purged_digest in purged:
        _delete_original(
            state.originals, purged_digest, user_id, delete_legacy=purged_digest in legacy
        )
    return created


def _reindex_entry_note(
    request: Request,
    user_id: UUID,
    document_id: UUID,
    filename: str,
    note: SourcePage,
    digest: str,
) -> None:
    """Swap a note's search chunks only once new vectors exist, so a failure keeps the old.

    This runs after the edit's response is sent, so waiting for a heavy-work slot never
    delays the edit, and a failure here never reports a committed edit as failed.
    """
    state = get_state(request)
    try:
        with _heavy_work_slot(request):
            with observe(state.settings, "document.index", {"page_count": 1}):
                chunk_rows = search.embed_chunks([note], filename, state.embedder)
        with state.pool.connection() as connection:
            row = db.find_document(connection, document_id, for_update=True, user_id=user_id)
            if row is None or row.get("sha256") != digest:
                # A later edit changed the note and indexes its own text.
                return
            connection.execute(
                "DELETE FROM chunks WHERE document_id = %s AND user_id = %s",
                (document_id, user_id),
            )
            search.insert_chunks(connection, document_id, chunk_rows)
    except (ModelError, CircuitOpenError, HeavyWorkBusy, psycopg.Error, PoolTimeout) as exc:
        logger.warning(
            "Kept the previous search chunks for edited entry note %s: %s", document_id, exc
        )


@router.patch("/api/entries/{entry_id}", response_model=Entry)
def patch_entry(
    request: Request, entry_id: UUID, payload: DraftValues, background: BackgroundTasks
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        entry = payload.confirmed(state.settings.currency)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    note: SourcePage | None = None
    note_digest = ""
    filename = ""
    stale_digest: str | None = None
    stale_legacy = False
    try:
        with state.pool.connection() as connection:
            updated = db.update_entry(
                connection,
                entry_id,
                entry,
                user_id=user_id,
                base_currency=state.settings.currency,
            )
            if updated is None:
                raise HTTPException(status_code=404, detail="Entry not found.")
            document_id = UUID(str(updated["document_id"]))
            doc_row = db.find_document(
                connection, document_id, for_update=True, user_id=user_id
            )
            if doc_row is not None and db.is_manual_document(doc_row):
                old_digest = str(doc_row.get("sha256") or "")
                is_recurring_note = doc_row.get("source_label") == "Recurring subscription"
                note_text = (
                    _recurring_entry_note(document_id, entry, updated)
                    if is_recurring_note
                    else _manual_entry_note(document_id, entry)
                )
                note = SourcePage(
                    label=str(doc_row.get("source_label") or "Manual entry"), text=note_text
                )
                filename = str(doc_row["filename"])
                note_digest = sha256(note_text.encode("utf-8")).hexdigest()
                db.update_document_source(
                    connection,
                    document_id,
                    source_text=note_text,
                    digest=note_digest,
                    user_id=user_id,
                )
                if (
                    old_digest
                    and old_digest != note_digest
                    and not db.has_document_digest(connection, old_digest, user_id=user_id)
                ):
                    stale_digest = old_digest
                    stale_legacy = not db.has_any_document_digest(connection, old_digest)
    except db.InvoiceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if note is not None:
        try:
            _put_original(
                state.originals, note_digest, note.text.encode("utf-8"), "text/plain", user_id
            )
        except (BotoCoreError, ClientError) as exc:
            # The file route serves manual and recurring notes from source_text when S3 misses.
            logger.warning("Could not store edited entry note %s in S3: %s", document_id, exc)
        background.add_task(
            _reindex_entry_note, request, user_id, document_id, filename, note, note_digest
        )
    if stale_digest is not None:
        _delete_original(state.originals, stale_digest, user_id, delete_legacy=stale_legacy)
    return updated


@router.delete("/api/entries/{entry_id}")
def remove_entry(request: Request, entry_id: UUID) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    reverted_docs: list[dict] = []
    purged_digests: list[str] = []
    legacy_purge_digests: set[str] = set()
    with state.pool.connection() as connection:
        deleted = db.delete_entry(
            connection,
            entry_id,
            user_id=user_id,
            reverted_documents=reverted_docs,
            purged_digests=purged_digests,
        )
        _restart_approval_threads(state.approval.in_transaction(connection), reverted_docs)
        for digest in purged_digests:
            if not db.has_any_document_digest(connection, digest):
                legacy_purge_digests.add(digest)
    if not deleted:
        raise HTTPException(status_code=404, detail="Entry not found.")
    for digest in purged_digests:
        _delete_original(
            state.originals,
            digest,
            user_id,
            delete_legacy=digest in legacy_purge_digests,
        )
    return {"deleted": True, "entry_id": str(entry_id)}
