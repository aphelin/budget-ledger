"""Recurring subscription cadence math, auto-materialization, and PostgreSQL CRUD."""

from __future__ import annotations

from .materialize import (
    CycleNote,
    lock_user_billing,
    materialize_due_subscriptions,
    materialize_due_subscriptions_pool,
    store_cycle_notes,
)
from .materialize import (
    _lock as _lock,
)
from .materialize import (
    _savepoint as _savepoint,
)
from .materialize import (
    _subscription_cycle_filename as _subscription_cycle_filename,
)
from .materialize import (
    _subscription_cycle_note as _subscription_cycle_note,
)
from .materialize import (
    logger as logger,
)
from .repository import (
    SourceDocumentNotFound,
    create_subscription,
    delete_subscription,
    get_subscription,
    link_or_create_subscription_from_review,
    list_subscriptions,
    update_subscription,
)
from .repository import (
    _compute_summary as _compute_summary,
)
from .repository import (
    _subscription_from_row as _subscription_from_row,
)
from .schedule import (
    _add_months as _add_months,
)
from .schedule import (
    _advance_to_or_after as _advance_to_or_after,
)
from .schedule import (
    _clamped_date as _clamped_date,
)
from .schedule import (
    _coerce_date as _coerce_date,
)
from .schedule import (
    _coerce_uuid as _coerce_uuid,
)
from .schedule import (
    _ordinal as _ordinal,
)
from .schedule import (
    annual_equivalent_amount,
    cycle_match_window,
    first_occurrence,
    format_cadence_label,
    format_schedule_summary,
    monthly_equivalent_amount,
    next_occurrence,
)
from .seed import (
    DEMO_SUBSCRIPTION_SEEDS,
    SEED_NAMESPACE,
    seed_demo_subscriptions,
)

__all__ = [
    "CycleNote",
    "DEMO_SUBSCRIPTION_SEEDS",
    "SEED_NAMESPACE",
    "SourceDocumentNotFound",
    "annual_equivalent_amount",
    "create_subscription",
    "cycle_match_window",
    "delete_subscription",
    "first_occurrence",
    "format_cadence_label",
    "format_schedule_summary",
    "get_subscription",
    "link_or_create_subscription_from_review",
    "list_subscriptions",
    "lock_user_billing",
    "materialize_due_subscriptions",
    "materialize_due_subscriptions_pool",
    "monthly_equivalent_amount",
    "next_occurrence",
    "seed_demo_subscriptions",
    "store_cycle_notes",
    "update_subscription",
]
