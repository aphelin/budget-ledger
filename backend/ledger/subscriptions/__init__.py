"""Recurring subscription cadence math, auto-materialization, and PostgreSQL CRUD."""

from __future__ import annotations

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
from .materialize import (
    materialize_due_subscriptions,
    materialize_due_subscriptions_pool,
)
from .repository import (
    _compute_summary as _compute_summary,
)
from .repository import (
    _subscription_from_row as _subscription_from_row,
)
from .repository import (
    create_subscription,
    delete_subscription,
    get_subscription,
    link_or_create_subscription_from_review,
    list_subscriptions,
    update_subscription,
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
    _parse_cadence_phrase as _parse_cadence_phrase,
)
from .schedule import (
    annual_equivalent_amount,
    detect_recurring_from_text,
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
    "DEMO_SUBSCRIPTION_SEEDS",
    "SEED_NAMESPACE",
    "annual_equivalent_amount",
    "create_subscription",
    "delete_subscription",
    "detect_recurring_from_text",
    "first_occurrence",
    "format_cadence_label",
    "format_schedule_summary",
    "get_subscription",
    "link_or_create_subscription_from_review",
    "list_subscriptions",
    "materialize_due_subscriptions",
    "materialize_due_subscriptions_pool",
    "monthly_equivalent_amount",
    "next_occurrence",
    "seed_demo_subscriptions",
    "update_subscription",
]
