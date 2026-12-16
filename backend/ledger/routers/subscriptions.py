"""Recurring subscription CRUD and materialization endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from ledger import subscriptions
from ledger.errors import NotFound
from ledger.routers.deps import (
    _RATE_LIMIT_MATERIALIZE_PER_MIN,
    CurrentUser,
    State,
    limit_per_user,
    rate_limit_writes,
)
from ledger.schemas import (
    Subscription,
    SubscriptionCreate,
    SubscriptionListResponse,
    SubscriptionMaterializeRequest,
    SubscriptionStatus,
    SubscriptionUpdate,
)
from ledger.services import recurring

router = APIRouter(tags=["subscriptions"], dependencies=[Depends(rate_limit_writes)])


@router.get("/api/subscriptions", response_model=SubscriptionListResponse)
def get_subscriptions(
    state: State,
    user_id: CurrentUser,
    status: SubscriptionStatus | None = None,
    query: str | None = None,
) -> dict:
    return subscriptions.list_subscriptions(
        state.pool,
        currency=state.settings.currency,
        status=status,
        query=query,
        user_id=user_id,
    )


@router.post("/api/subscriptions", status_code=201, response_model=Subscription)
def create_subscription_endpoint(
    state: State, user_id: CurrentUser, payload: SubscriptionCreate
) -> dict:
    try:
        return recurring.create_subscription(state, user_id, payload)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/api/subscriptions/materialize",
    dependencies=[
        Depends(limit_per_user("subscriptions_materialize", _RATE_LIMIT_MATERIALIZE_PER_MIN))
    ],
)
def materialize_subscriptions_endpoint(
    state: State,
    user_id: CurrentUser,
    payload: SubscriptionMaterializeRequest | None = None,
) -> dict:
    """Bill the user's due subscription cycles; the dashboard calls this when it loads."""
    try:
        count = subscriptions.materialize_due_subscriptions_pool(
            state.pool,
            user_id=user_id,
            originals=state.originals,
            today=payload.as_of if payload is not None else None,
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"materialized_count": count}


@router.get("/api/subscriptions/{subscription_id}", response_model=Subscription)
def get_subscription_endpoint(state: State, user_id: CurrentUser, subscription_id: UUID) -> dict:
    with state.pool.connection() as connection:
        item = subscriptions.get_subscription(
            connection, subscription_id, currency=state.settings.currency, user_id=user_id
        )
    if item is None:
        raise NotFound(recurring.SUBSCRIPTION_NOT_FOUND)
    return item


@router.patch("/api/subscriptions/{subscription_id}", response_model=Subscription)
def patch_subscription_endpoint(
    state: State, user_id: CurrentUser, subscription_id: UUID, payload: SubscriptionUpdate
) -> dict:
    try:
        return recurring.update_subscription(state, user_id, subscription_id, payload)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/api/subscriptions/{subscription_id}")
def delete_subscription_endpoint(
    state: State,
    user_id: CurrentUser,
    subscription_id: UUID,
    delete_entries: bool = False,
) -> dict:
    deleted_entries = recurring.delete_subscription(
        state, user_id, subscription_id, delete_entries=delete_entries
    )
    return {
        "deleted": True,
        "subscription_id": str(subscription_id),
        "deleted_entries": deleted_entries,
    }
