"""Subscription workflows: edits that bill due cycles, deletion, and scheduled billing."""

from __future__ import annotations

import logging
from datetime import date
from uuid import UUID

import psycopg
from psycopg_pool import ConnectionPool

from ledger import db, subscriptions
from ledger.errors import NotFound
from ledger.schemas import SubscriptionCreate, SubscriptionUpdate, ledger_today
from ledger.services.common import OriginalsPurge, restart_reviews
from ledger.state import AppState
from ledger.storage import Originals

logger = logging.getLogger(__name__)

SUBSCRIPTION_NOT_FOUND = "Subscription not found."


def create_subscription(state: AppState, user_id: UUID, payload: SubscriptionCreate) -> dict:
    """Create a subscription, bill its due cycles, and store their notes after commit."""
    notes: list[subscriptions.CycleNote] = []
    with state.pool.connection() as connection:
        created = subscriptions.create_subscription(
            connection, payload, currency=state.settings.currency, user_id=user_id, notes=notes
        )
    subscriptions.store_cycle_notes(state.originals, notes, user_id=user_id)
    return created


def update_subscription(
    state: AppState, user_id: UUID, subscription_id: UUID, payload: SubscriptionUpdate
) -> dict:
    """Update a subscription, bill cycles the change makes due, and store their notes."""
    notes: list[subscriptions.CycleNote] = []
    with state.pool.connection() as connection:
        updated = subscriptions.update_subscription(
            connection,
            subscription_id,
            payload,
            currency=state.settings.currency,
            user_id=user_id,
            notes=notes,
        )
    if updated is None:
        raise NotFound(SUBSCRIPTION_NOT_FOUND)
    subscriptions.store_cycle_notes(state.originals, notes, user_id=user_id)
    return updated


def delete_subscription(
    state: AppState, user_id: UUID, subscription_id: UUID, *, delete_entries: bool
) -> int:
    """Delete a subscription and, if asked, its charges; return how many charges went."""
    purge = OriginalsPurge()
    reverted: list[dict] = []
    with state.pool.connection() as connection:
        deleted, deleted_entries = subscriptions.delete_subscription(
            connection,
            subscription_id,
            delete_entries=delete_entries,
            user_id=user_id,
            reverted_documents=reverted,
            purged_digests=purge.digests,
        )
        if not deleted:
            raise NotFound(SUBSCRIPTION_NOT_FOUND)
        restart_reviews(state.approval.in_transaction(connection), reverted)
        purge.seal(connection)
    purge.run(state.originals, user_id)
    return deleted_entries


def bill_all_users(pool: ConnectionPool, originals: Originals, *, today: date | None = None) -> int:
    """Bill every user's due cycles, unless another API process is doing it right now.

    Each user is billed in a transaction of their own, so one failure leaves the others
    billed; the next run retries it.
    """
    ref_today = today or ledger_today()
    billed = 0
    with pool.connection() as connection:
        if not db.try_lock(connection, "subscriptions:materialize:all"):
            return 0
        for user_id in subscriptions.users_with_due_subscriptions(connection, today=ref_today):
            try:
                billed += subscriptions.materialize_due_subscriptions_pool(
                    pool, user_id=user_id, originals=originals, today=ref_today
                )
            except (psycopg.Error, ValueError):
                logger.exception("Could not bill the due subscription cycles of user %s.", user_id)
    return billed
