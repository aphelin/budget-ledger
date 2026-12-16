"""Recurring subscription CRUD and materialization endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from ledger import db, subscriptions
from ledger.routers.deps import (
    _RATE_LIMIT_MATERIALIZE_PER_MIN,
    _delete_original,
    _enforce_user_and_ip_rate_limit,
    _restart_approval_threads,
    get_state,
    rate_limit_writes,
    require_user_id,
)
from ledger.schemas import (
    Subscription,
    SubscriptionCreate,
    SubscriptionListResponse,
    SubscriptionMaterializeRequest,
    SubscriptionStatus,
    SubscriptionUpdate,
)
from ledger.subscriptions import SourceDocumentNotFound

router = APIRouter(tags=["subscriptions"], dependencies=[Depends(rate_limit_writes)])


@router.get("/api/subscriptions", response_model=SubscriptionListResponse)
def get_subscriptions(
    request: Request,
    status: SubscriptionStatus | None = None,
    query: str | None = None,
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    return subscriptions.list_subscriptions(
        state.pool,
        currency=state.settings.currency,
        status=status,
        query=query,
        user_id=user_id,
        materialize=True,
        originals=getattr(state, "originals", None),
    )


@router.post("/api/subscriptions", status_code=201, response_model=Subscription)
def create_subscription_endpoint(request: Request, payload: SubscriptionCreate) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    notes: list[subscriptions.CycleNote] = []
    try:
        with state.pool.connection() as connection:
            # Locked here so the document cannot vanish before the subscription references it.
            if payload.source_document_id is not None and (
                db.find_document(
                    connection, payload.source_document_id, for_update=True, user_id=user_id
                )
                is None
            ):
                raise HTTPException(status_code=404, detail="Source document not found.")
            created = subscriptions.create_subscription(
                connection,
                payload,
                currency=state.settings.currency,
                user_id=user_id,
                materialize=True,
                notes=notes,
            )
    except SourceDocumentNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    subscriptions.store_cycle_notes(state.originals, notes, user_id=user_id)
    return created


@router.post("/api/subscriptions/materialize")
def materialize_subscriptions_endpoint(
    request: Request,
    payload: SubscriptionMaterializeRequest | None = None,
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    _enforce_user_and_ip_rate_limit(
        request,
        "subscriptions_materialize",
        _RATE_LIMIT_MATERIALIZE_PER_MIN,
        user_id,
    )
    try:
        count = subscriptions.materialize_due_subscriptions_pool(
            state.pool,
            user_id=user_id,
            today=payload.as_of if payload is not None else None,
            originals=getattr(state, "originals", None),
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"materialized_count": count}


@router.get("/api/subscriptions/{subscription_id}", response_model=Subscription)
def get_subscription_endpoint(request: Request, subscription_id: UUID) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        item = subscriptions.get_subscription(
            connection,
            subscription_id,
            currency=state.settings.currency,
            user_id=user_id,
        )
    if item is None:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    return item


@router.patch("/api/subscriptions/{subscription_id}", response_model=Subscription)
def patch_subscription_endpoint(
    request: Request, subscription_id: UUID, payload: SubscriptionUpdate
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    notes: list[subscriptions.CycleNote] = []
    try:
        with state.pool.connection() as connection:
            updated = subscriptions.update_subscription(
                connection,
                subscription_id,
                payload,
                currency=state.settings.currency,
                user_id=user_id,
                materialize=True,
                notes=notes,
            )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    subscriptions.store_cycle_notes(state.originals, notes, user_id=user_id)
    return updated


@router.delete("/api/subscriptions/{subscription_id}")
def delete_subscription_endpoint(
    request: Request,
    subscription_id: UUID,
    delete_entries: bool = False,
) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    reverted_docs: list[dict] = []
    purged_digests: list[str] = []
    legacy_purge_digests: set[str] = set()
    with state.pool.connection() as connection:
        deleted, deleted_entries = subscriptions.delete_subscription(
            connection,
            subscription_id,
            delete_entries=delete_entries,
            user_id=user_id,
            reverted_documents=reverted_docs,
            purged_digests=purged_digests,
        )
        _restart_approval_threads(state.approval.in_transaction(connection), reverted_docs)
        for digest in purged_digests:
            if not db.has_any_document_digest(connection, digest):
                legacy_purge_digests.add(digest)
    if not deleted:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    for digest in purged_digests:
        _delete_original(
            state.originals,
            digest,
            user_id,
            delete_legacy=digest in legacy_purge_digests,
        )
    return {
        "deleted": True,
        "subscription_id": str(subscription_id),
        "deleted_entries": deleted_entries,
    }
