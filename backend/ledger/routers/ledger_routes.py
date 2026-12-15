"""Ledger overview, entries, budgets, and category taxonomy endpoints."""

from __future__ import annotations

import logging
import re
from calendar import monthrange
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Request

from ledger import db, subscriptions
from ledger.categorize import infer_category
from ledger.providers import ModelError
from ledger.routers.deps import (
    _RATE_LIMIT_ENTRIES_PER_MIN,
    _delete_original,
    _enforce_user_and_ip_rate_limit,
    _put_original,
    _restart_approval_threads,
    get_state,
    index_document_compat,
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
)
from ledger.tracing import observe

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ledger"])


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

    selected = month or date.today().strftime("%Y-%m")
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
        budgets = db.list_budgets(connection, user_id=user_id)
    return {"currency": state.settings.currency, "budgets": budgets}


@router.put("/api/budgets", response_model=BudgetList)
def put_budgets(request: Request, payload: BudgetUpdateRequest) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        budgets = db.replace_budgets(connection, payload.budgets, user_id=user_id)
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
            )
            with observe(state.settings, "document.index", {"page_count": 1}):
                index_document_compat(connection, document_id, [source], state.embedder)
            _put_original(state.originals, digest, data, "text/plain", user_id)
        return created
    except db.InvoiceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelError as exc:
        raise HTTPException(
            status_code=502, detail="The model could not index this entry."
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The manual entry note could not be stored."
        ) from exc


@router.patch("/api/entries/{entry_id}", response_model=Entry)
def patch_entry(request: Request, entry_id: UUID, payload: DraftValues) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        entry = payload.confirmed(state.settings.currency)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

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
            if db.is_manual_document(doc_row):
                old_digest = str(doc_row.get("sha256") or "") if doc_row else ""
                is_recurring_note = bool(
                    doc_row and doc_row.get("source_label") == "Recurring subscription"
                )
                note = (
                    _recurring_entry_note(document_id, entry, updated)
                    if is_recurring_note
                    else _manual_entry_note(document_id, entry)
                )
                source_label = (
                    str(doc_row.get("source_label"))
                    if doc_row and doc_row.get("source_label")
                    else "Manual entry"
                )
                data = note.encode("utf-8")
                digest = sha256(data).hexdigest()
                db.update_document_source(
                    connection,
                    document_id,
                    source_text=note,
                    digest=digest,
                    user_id=user_id,
                )
                try:
                    connection.execute("DELETE FROM chunks WHERE document_id = %s", (document_id,))
                    with observe(state.settings, "document.index", {"page_count": 1}):
                        index_document_compat(
                            connection,
                            document_id,
                            [SourcePage(label=source_label, text=note)],
                            state.embedder,
                        )
                except ModelError as exc:
                    logger.warning(
                        "Could not re-index edited entry note %s: %s", document_id, exc
                    )
                if is_recurring_note:
                    try:
                        _put_original(state.originals, digest, data, "text/plain", user_id)
                    except (BotoCoreError, ClientError) as exc:
                        logger.warning(
                            "Could not refresh recurring subscription note %s in S3: %s",
                            document_id,
                            exc,
                        )
                else:
                    _put_original(state.originals, digest, data, "text/plain", user_id)
                if (
                    old_digest
                    and old_digest != digest
                    and not db.has_document_digest(connection, old_digest, user_id=user_id)
                ):
                    stale_digest = old_digest
                    stale_legacy = not db.has_any_document_digest(connection, old_digest)
    except db.InvoiceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The manual entry note could not be stored."
        ) from exc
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
    _restart_approval_threads(state, reverted_docs)
    return {"deleted": True, "entry_id": str(entry_id)}
