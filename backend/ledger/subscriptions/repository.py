"""PostgreSQL CRUD, summary KPI aggregation, and review linking for subscriptions."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from psycopg_pool import ConnectionPool

from ledger.auth import DEMO_USER_ID
from ledger.categorize import infer_category
from ledger.fx import quantize_money, rate_between, safe_rate_and_convert
from ledger.schemas import (
    CadenceUnit,
    DraftValues,
    Subscription,
    SubscriptionCreate,
    SubscriptionListResponse,
    SubscriptionStatus,
    SubscriptionSummary,
    SubscriptionUpdate,
    ledger_today,
    stored_money,
)

from .materialize import (
    _ORIG_MATERIALIZE_DUE_SUBSCRIPTIONS,
    CycleNote,
    _lock,
    _resolve_hook,
    lock_user_billing,
    materialize_due_subscriptions,
    store_cycle_notes,
)
from .schedule import (
    _advance_to_or_after,
    _coerce_date,
    _coerce_uuid,
    annual_equivalent_amount,
    cycle_match_window,
    first_occurrence,
    format_cadence_label,
    format_schedule_summary,
    monthly_equivalent_amount,
    next_occurrence,
)


class SourceDocumentNotFound(ValueError):
    """The document a subscription should cite does not exist for this user."""


def _subscription_from_row(row: dict[str, Any], *, base_currency: str = "USD") -> dict[str, Any]:
    source_currency = str(row["currency"]).upper()
    target_currency = base_currency.strip().upper()
    raw_amount = quantize_money(Decimal(str(row["amount"])), source_currency)
    base_amt, fx_r = safe_rate_and_convert(raw_amount, source_currency, target_currency)
    unit: CadenceUnit = row["cadence_unit"]
    interval = int(row["cadence_interval"])
    billing_day = row.get("billing_day")
    billing_month = row.get("billing_month")
    monthly_eq = monthly_equivalent_amount(base_amt, unit, interval, currency=target_currency)
    now_ts = datetime.now(timezone.utc)

    return Subscription(
        id=_coerce_uuid(row["id"]),
        source_document_id=_coerce_uuid(row["source_document_id"])
        if row.get("source_document_id") is not None
        else None,
        direction=row["direction"],
        status=row["status"],
        counterparty=str(row["counterparty"]),
        description=str(row["description"]),
        category=str(row["category"]),
        amount=raw_amount,
        currency=source_currency,
        base_amount=base_amt,
        base_currency=target_currency,
        fx_rate=fx_r,
        monthly_equivalent=monthly_eq,
        cadence_unit=unit,
        cadence_interval=interval,
        cadence_label=format_cadence_label(unit, interval, billing_day, billing_month),
        schedule_summary=format_schedule_summary(unit, interval, billing_day, billing_month),
        billing_day=billing_day,
        billing_month=billing_month,
        start_on=_coerce_date(row["start_on"]) or ledger_today(),
        next_charge_on=_coerce_date(row["next_charge_on"]) or ledger_today(),
        last_charged_on=_coerce_date(row.get("last_charged_on")),
        end_on=_coerce_date(row.get("end_on")),
        paused_at=row.get("paused_at"),
        cancelled_at=row.get("cancelled_at"),
        notes=row.get("notes"),
        charge_count=int(row.get("charge_count") or 0),
        created_at=row.get("created_at") or now_ts,
        updated_at=row.get("updated_at") or now_ts,
    ).model_dump(mode="json")


def _compute_summary(
    all_subscriptions: list[dict[str, Any]],
    *,
    currency: str,
    today: date,
) -> SubscriptionSummary:
    horizon = today + timedelta(days=30)
    active_count = paused_count = cancelled_count = upcoming_count = 0
    monthly_expenses = monthly_income = annual_expenses = upcoming_30d = Decimal("0.00")

    for item in all_subscriptions:
        status = item["status"]
        if status == "active":
            active_count += 1
        elif status == "paused":
            paused_count += 1
        elif status == "cancelled":
            cancelled_count += 1

        if status != "active":
            continue

        base_amt = Decimal(str(item["base_amount"]))
        monthly_eq = Decimal(str(item["monthly_equivalent"]))
        unit: CadenceUnit = item["cadence_unit"]
        interval = int(item["cadence_interval"])

        if item["direction"] == "income":
            monthly_income += monthly_eq
            continue

        monthly_expenses += monthly_eq
        annual_expenses += annual_equivalent_amount(base_amt, unit, interval, currency=currency)

        due = _coerce_date(item["next_charge_on"])
        end_on = _coerce_date(item.get("end_on"))
        if due is not None and today <= due <= horizon and (end_on is None or due <= end_on):
            upcoming_count += 1
            step_due = due
            guard = 0
            while step_due <= horizon and (end_on is None or step_due <= end_on) and guard < 31:
                upcoming_30d += base_amt
                try:
                    step_due = next_occurrence(
                        step_due, unit, interval, item.get("billing_day"), item.get("billing_month")
                    )
                except ValueError:
                    break
                guard += 1

    return SubscriptionSummary(
        currency=currency.strip().upper(),
        active_count=active_count,
        paused_count=paused_count,
        cancelled_count=cancelled_count,
        monthly_recurring_expenses=quantize_money(monthly_expenses, currency),
        monthly_recurring_income=quantize_money(monthly_income, currency),
        annual_recurring_expenses=quantize_money(annual_expenses, currency),
        upcoming_30d_total=quantize_money(upcoming_30d, currency),
        upcoming_count=upcoming_count,
    )


def _materialize_hook():
    return _resolve_hook(
        "materialize_due_subscriptions",
        materialize_due_subscriptions,
        _ORIG_MATERIALIZE_DUE_SUBSCRIPTIONS,
    )


def list_subscriptions(
    pool: ConnectionPool,
    *,
    currency: str = "USD",
    status: SubscriptionStatus | None = None,
    query: str | None = None,
    user_id: UUID = DEMO_USER_ID,
    materialize: bool = True,
    originals: Any | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """List user subscriptions with run-rate KPIs and optional status/search filtering."""
    ref_today = today or ledger_today()
    target_currency = currency.strip().upper()
    if pool is None or not hasattr(pool, "connection"):
        return SubscriptionListResponse(
            summary=SubscriptionSummary(currency=target_currency),
            subscriptions=[],
        ).model_dump(mode="json")

    materialize_fn = _materialize_hook()
    notes: list[CycleNote] = []
    with pool.connection() as connection:
        if materialize:
            materialize_fn(connection, user_id=user_id, today=ref_today, notes=notes)
        rows = connection.execute(
            """
            SELECT s.*,
                   COALESCE(c.charge_count, 0) AS charge_count
            FROM subscriptions s
            LEFT JOIN (
                SELECT subscription_id, COUNT(*) AS charge_count
                FROM entries
                WHERE user_id = %s AND subscription_id IS NOT NULL
                GROUP BY subscription_id
            ) c ON c.subscription_id = s.id
            WHERE s.user_id = %s
            ORDER BY
                CASE s.status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                s.next_charge_on ASC,
                lower(s.counterparty) ASC,
                s.id ASC
            """,
            (user_id, user_id),
        ).fetchall()
    store_cycle_notes(originals, notes, user_id=user_id)

    all_items: list[dict[str, Any]] = [
        _subscription_from_row(row, base_currency=target_currency)
        for row in rows
        if isinstance(row, dict) and "cadence_unit" in row and "next_charge_on" in row
    ]
    summary = _compute_summary(all_items, currency=target_currency, today=ref_today)

    filtered = all_items
    if status is not None:
        filtered = [item for item in filtered if item["status"] == status]
    if query and query.strip():
        needle = query.strip().lower()
        filtered = [
            item
            for item in filtered
            if needle in item["counterparty"].lower()
            or needle in item["description"].lower()
            or needle in item["category"].lower()
            or needle in item["cadence_label"].lower()
            or needle in item["schedule_summary"].lower()
            or (item.get("notes") and needle in str(item["notes"]).lower())
        ]

    return SubscriptionListResponse(
        summary=summary,
        subscriptions=[Subscription.model_validate(item) for item in filtered],
    ).model_dump(mode="json")


def get_subscription(
    connection: Connection,
    subscription_id: UUID,
    *,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT s.*,
               (
                   SELECT COUNT(*)
                   FROM entries e
                   WHERE e.user_id = s.user_id AND e.subscription_id = s.id
               ) AS charge_count
        FROM subscriptions s
        WHERE s.id = %s AND s.user_id = %s
        """,
        (subscription_id, user_id),
    ).fetchone()
    if not isinstance(row, dict) or "cadence_unit" not in row:
        return None
    return _subscription_from_row(row, base_currency=currency)


_ORIG_GET_SUBSCRIPTION = get_subscription


def _resolve_updated_billing_anchors(
    new_unit: CadenceUnit,
    payload: SubscriptionUpdate,
    fields_set: set[str],
    existing: dict[str, Any],
    old_next: date,
    start_on: date,
) -> tuple[int | None, int | None]:
    next_on = payload.next_charge_on
    has_day = "billing_day" in fields_set and payload.billing_day is not None
    has_month = "billing_month" in fields_set and payload.billing_month is not None
    if new_unit == "month":
        fallback = next_on.day if next_on is not None else (existing.get("billing_day") or old_next.day)
        return (payload.billing_day if has_day else fallback), None
    if new_unit == "year":
        anchor = next_on or old_next or start_on
        fb_month = next_on.month if next_on is not None else (existing.get("billing_month") or anchor.month)
        fb_day = next_on.day if next_on is not None else (existing.get("billing_day") or anchor.day)
        return (payload.billing_day if has_day else fb_day), (payload.billing_month if has_month else fb_month)
    return None, None


def create_subscription(
    connection: Connection,
    payload: SubscriptionCreate,
    *,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
    today: date | None = None,
    materialize: bool = True,
    notes: list[CycleNote] | None = None,
) -> dict[str, Any]:
    """Create a subscription and bill its due cycles; see ``materialize_due_subscriptions``
    for ``notes``."""
    lock_user_billing(connection, user_id)
    ref_today = today or ledger_today()
    sub_currency = (payload.currency or currency or "USD").strip().upper()
    unit: CadenceUnit = payload.cadence_unit
    interval = payload.cadence_interval
    start_on = payload.start_on or ref_today

    anchor = payload.next_charge_on or start_on
    if unit == "month":
        billing_day, billing_month = payload.billing_day or anchor.day, None
    elif unit == "year":
        billing_day = payload.billing_day or anchor.day
        billing_month = payload.billing_month or anchor.month
    else:
        billing_day = billing_month = None

    next_charge_on = (
        payload.next_charge_on
        if payload.next_charge_on is not None
        else first_occurrence(start_on, unit, interval, billing_day, billing_month)
    )

    if payload.end_on is not None and payload.end_on < start_on:
        raise ValueError("End date must be on or after start date.")
    if next_charge_on < start_on:
        raise ValueError("Next charge date must be on or after start date.")
    if payload.end_on is not None and next_charge_on > payload.end_on:
        raise ValueError("Next charge date must be on or before end date.")
    rate_between(sub_currency, currency)

    if payload.source_document_id is not None:
        from ledger import db as ledger_db

        src_doc = ledger_db.find_document(
            connection, payload.source_document_id, for_update=True, user_id=user_id
        )
        if src_doc is None:
            raise SourceDocumentNotFound("Source document not found.")

    cadence_lbl = format_cadence_label(unit, interval, billing_day, billing_month)
    description = payload.description or f"{payload.counterparty} {cadence_lbl.lower()} subscription"
    inferred = infer_category(payload.counterparty, description, payload.direction, payload.category)
    category = (
        inferred or payload.category or ("income" if payload.direction == "income" else "software")
    ).strip().lower()

    sub_id = uuid4()
    amount = stored_money(payload.amount, sub_currency)
    try:
        row = connection.execute(
            """
            INSERT INTO subscriptions (
                id, user_id, source_document_id, direction, status, counterparty, description,
                category, amount, currency, cadence_unit, cadence_interval, billing_day,
                billing_month, start_on, next_charge_on, end_on, notes
            )
            VALUES (
                %s, %s, %s, %s, 'active', %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s
            )
            RETURNING *
            """,
            (
                sub_id, user_id, payload.source_document_id, payload.direction,
                payload.counterparty, description, category, amount, sub_currency,
                unit, interval, billing_day, billing_month,
                start_on, next_charge_on, payload.end_on, payload.notes,
            ),
        ).fetchone()
    except ForeignKeyViolation as exc:
        raise SourceDocumentNotFound("Source document not found.") from exc

    if materialize and next_charge_on <= ref_today:
        _materialize_hook()(connection, user_id=user_id, today=ref_today, notes=notes)
        get_fn = _resolve_hook("get_subscription", get_subscription, _ORIG_GET_SUBSCRIPTION)
        refreshed = get_fn(connection, sub_id, currency=currency, user_id=user_id)
        if refreshed is not None:
            return refreshed

    assert row is not None
    return _subscription_from_row({**row, "charge_count": 0}, base_currency=currency)


def update_subscription(
    connection: Connection,
    subscription_id: UUID,
    payload: SubscriptionUpdate,
    *,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
    today: date | None = None,
    materialize: bool = True,
    notes: list[CycleNote] | None = None,
) -> dict[str, Any] | None:
    """Update a subscription and bill its due cycles; see ``materialize_due_subscriptions``
    for ``notes``."""
    lock_user_billing(connection, user_id)
    ref_today = today or ledger_today()
    existing = connection.execute(
        "SELECT * FROM subscriptions WHERE id = %s AND user_id = %s FOR UPDATE",
        (subscription_id, user_id),
    ).fetchone()
    if not isinstance(existing, dict) or "cadence_unit" not in existing:
        return None

    fields_set = payload.model_fields_set
    old_status: SubscriptionStatus = existing["status"]
    new_status: SubscriptionStatus = payload.status if payload.status is not None else old_status
    new_counterparty = payload.counterparty if payload.counterparty is not None else existing["counterparty"]
    new_description = payload.description if payload.description is not None else existing["description"]
    new_direction = payload.direction if payload.direction is not None else existing["direction"]
    new_category = str(existing["category"])
    if "category" in fields_set and payload.category is not None:
        inferred = infer_category(new_counterparty, new_description, new_direction, payload.category)
        new_category = (inferred or payload.category).strip().lower()

    new_currency = (
        payload.currency.strip().upper()
        if payload.currency is not None
        else str(existing["currency"]).upper()
    )
    rate_between(new_currency, currency)
    new_amount = Decimal(str(existing["amount"]))
    if payload.amount is not None or payload.currency is not None:
        new_amount = stored_money(
            payload.amount if payload.amount is not None else new_amount, new_currency
        )

    old_unit: CadenceUnit = existing["cadence_unit"]
    old_interval = int(existing["cadence_interval"])
    new_unit: CadenceUnit = payload.cadence_unit if payload.cadence_unit is not None else old_unit
    new_interval = payload.cadence_interval if payload.cadence_interval is not None else old_interval

    start_on = _coerce_date(existing["start_on"]) or ref_today
    old_next = _coerce_date(existing["next_charge_on"]) or ref_today
    last_charged = _coerce_date(existing.get("last_charged_on"))
    new_billing_day, new_billing_month = _resolve_updated_billing_anchors(
        new_unit, payload, fields_set, existing, old_next, start_on
    )
    cadence_changed = (
        new_unit != old_unit
        or new_interval != old_interval
        or new_billing_day != existing.get("billing_day")
        or new_billing_month != existing.get("billing_month")
    )

    if payload.clear_end_on:
        new_end_on = None
    elif "end_on" in fields_set:
        new_end_on = payload.end_on
    else:
        new_end_on = _coerce_date(existing.get("end_on"))
    if new_end_on is not None and new_end_on < start_on:
        raise ValueError("End date must be on or after start date.")

    new_notes = payload.notes if "notes" in fields_set else existing.get("notes")
    now_ts = datetime.now(timezone.utc)
    new_paused_at, new_cancelled_at = existing.get("paused_at"), existing.get("cancelled_at")
    if new_status == "paused" and (old_status != "paused" or new_paused_at is None):
        new_paused_at = now_ts
    elif new_status == "cancelled" and (old_status != "cancelled" or new_cancelled_at is None):
        new_cancelled_at = now_ts
    elif new_status == "active":
        new_paused_at = new_cancelled_at = None

    resuming = new_status == "active" and old_status in ("paused", "cancelled")
    if "next_charge_on" in fields_set and payload.next_charge_on is not None:
        new_next_charge_on = payload.next_charge_on
    elif resuming or cadence_changed:
        if cadence_changed:
            candidate = (
                next_occurrence(
                    last_charged, new_unit, new_interval, new_billing_day, new_billing_month
                )
                if last_charged is not None
                else first_occurrence(
                    start_on, new_unit, new_interval, new_billing_day, new_billing_month
                )
            )
        else:
            candidate = old_next
        if resuming or old_next >= ref_today:
            candidate = _advance_to_or_after(
                candidate, ref_today, new_unit, new_interval, new_billing_day, new_billing_month
            )
        new_next_charge_on = candidate
    else:
        new_next_charge_on = old_next

    if new_next_charge_on < start_on:
        raise ValueError("Next charge date must be on or after start date.")
    if new_status == "active" and new_end_on is not None and new_next_charge_on > new_end_on:
        raise ValueError("Next charge date must be on or before end date.")

    connection.execute(
        """
        UPDATE subscriptions
        SET direction = %s, status = %s, counterparty = %s, description = %s, category = %s,
            amount = %s, currency = %s, cadence_unit = %s, cadence_interval = %s,
            billing_day = %s, billing_month = %s, next_charge_on = %s, end_on = %s,
            paused_at = %s, cancelled_at = %s, notes = %s, updated_at = now()
        WHERE id = %s AND user_id = %s
        """,
        (
            new_direction, new_status, new_counterparty, new_description, new_category,
            new_amount, new_currency, new_unit, new_interval, new_billing_day, new_billing_month,
            new_next_charge_on, new_end_on, new_paused_at, new_cancelled_at, new_notes,
            subscription_id, user_id,
        ),
    )

    if materialize and new_status == "active" and new_next_charge_on <= ref_today:
        _materialize_hook()(connection, user_id=user_id, today=ref_today, notes=notes)

    get_fn = _resolve_hook("get_subscription", get_subscription, _ORIG_GET_SUBSCRIPTION)
    return get_fn(connection, subscription_id, currency=currency, user_id=user_id)


def delete_subscription(
    connection: Connection,
    subscription_id: UUID,
    *,
    delete_entries: bool = False,
    user_id: UUID = DEMO_USER_ID,
    reverted_documents: list[dict] | None = None,
    purged_digests: list[str] | None = None,
) -> tuple[bool, int]:
    """Delete a subscription, optionally removing its materialized entries and cycle notes."""
    lock_user_billing(connection, user_id)
    existing = connection.execute(
        "SELECT id FROM subscriptions WHERE id = %s AND user_id = %s FOR UPDATE",
        (subscription_id, user_id),
    ).fetchone()
    if existing is None:
        return False, 0

    deleted_entries = 0
    if delete_entries:
        from ledger import db as ledger_db

        linked_rows = connection.execute(
            """
            SELECT e.id, e.document_id, d.filename, d.media_type, d.source_label, d.sha256
            FROM entries e
            JOIN documents d ON d.id = e.document_id
            WHERE e.subscription_id = %s AND e.user_id = %s
            FOR UPDATE
            """,
            (subscription_id, user_id),
        ).fetchall()
        for row in linked_rows:
            if ledger_db.delete_entry(
                connection,
                _coerce_uuid(row["id"]),
                user_id=user_id,
                reverted_documents=reverted_documents,
                purged_digests=purged_digests,
            ):
                deleted_entries += 1

    connection.execute(
        "DELETE FROM subscriptions WHERE id = %s AND user_id = %s",
        (subscription_id, user_id),
    )
    return True, deleted_entries


def _claim_billing_cycle(
    connection: Connection,
    sub: dict[str, Any],
    entry_date: date,
    *,
    user_id: UUID,
    purged_digests: list[str] | None,
) -> date:
    """Return the billing date a reviewed charge pays, clearing an auto-billed placeholder.

    A charge pays the cycle whose billing date lies within ``cycle_match_window`` of it: one
    already billed, or the first unbilled one on or after ``next_charge_on``. The window is
    the same on both sides and for both cases, so the cycle a charge pays does not depend on
    whether the materializer billed it first.
    """
    sub_id = _coerce_uuid(sub["id"])
    unit: CadenceUnit = sub["cadence_unit"]
    interval = int(sub["cadence_interval"])
    window = cycle_match_window(unit, interval)
    billed = connection.execute(
        """
        SELECT e.id, e.billing_period_date, d.source_label
        FROM entries e
        JOIN documents d ON d.id = e.document_id AND d.user_id = e.user_id
        WHERE e.user_id = %s AND e.subscription_id = %s
          AND e.billing_period_date BETWEEN %s AND %s
        ORDER BY abs(e.billing_period_date - %s::date), e.billing_period_date
        LIMIT 1
        """,
        (user_id, sub_id, entry_date - window, entry_date + window, entry_date),
    ).fetchone()
    if isinstance(billed, dict) and billed.get("id") is not None:
        cycle_date = _coerce_date(billed["billing_period_date"])
        assert cycle_date is not None
        from ledger import db as ledger_db

        if billed.get("source_label") != "Recurring subscription":
            raise ledger_db.InvoiceConflict(
                f"{sub['counterparty']} already has a recorded charge for the "
                f"{cycle_date.isoformat()} billing cycle. Reject this duplicate, or turn off "
                "recurring to record it as a separate charge."
            )
        ledger_db.delete_entry(
            connection,
            _coerce_uuid(billed["id"]),
            user_id=user_id,
            purged_digests=purged_digests,
        )
        return cycle_date

    upcoming = _coerce_date(sub.get("next_charge_on"))
    if upcoming is not None:
        candidate = _advance_to_or_after(
            upcoming,
            entry_date - window,
            unit,
            interval,
            sub.get("billing_day"),
            sub.get("billing_month"),
        )
        if candidate - entry_date <= window:
            return candidate
    return entry_date


def _pays_a_cycle_of(
    connection: Connection, entry_id: UUID, sub_id: UUID, *, user_id: UUID
) -> bool:
    row = connection.execute(
        "SELECT subscription_id, billing_period_date FROM entries WHERE id = %s AND user_id = %s",
        (entry_id, user_id),
    ).fetchone()
    return (
        isinstance(row, dict)
        and row.get("billing_period_date") is not None
        and row.get("subscription_id") is not None
        and _coerce_uuid(row["subscription_id"]) == sub_id
    )


def link_or_create_subscription_from_review(
    connection: Connection,
    *,
    document_id: UUID,
    entry_id: UUID | None,
    draft: DraftValues,
    user_id: UUID = DEMO_USER_ID,
    purged_digests: list[str] | None = None,
) -> UUID | None:
    """Link an approved recurring document entry to an existing or newly created subscription.

    The charge takes over the billing cycle it falls in, so a cycle is counted once: an
    auto-billed placeholder for that cycle is deleted (its note digest is appended to
    ``purged_digests`` when the caller should purge the stored original), and a second real
    charge for the cycle raises ``InvoiceConflict``. An entry that already pays one of the
    subscription's cycles keeps it. A new subscription never bills past cycles: its next charge
    is the first billing date on or after today.
    """
    if not draft.is_recurring:
        return None
    assert (
        draft.direction is not None
        and draft.counterparty is not None
        and draft.description is not None
        and draft.category is not None
        and draft.amount is not None
        and draft.currency is not None
    )
    rate_between(draft.currency, "USD")
    entry_date = draft.paid_on or draft.issued_on
    assert entry_date is not None

    unit: CadenceUnit = draft.cadence_unit or "month"
    interval = draft.cadence_interval or 1
    billing_day = (
        (draft.billing_day if draft.billing_day is not None else entry_date.day)
        if unit in ("month", "year")
        else None
    )
    billing_month = (
        (draft.billing_month if draft.billing_month is not None else entry_date.month)
        if unit == "year"
        else None
    )

    lock_user_billing(connection, user_id)
    _lock(
        connection,
        f"subscription:{user_id}:{draft.direction}:{draft.currency}:{draft.counterparty}",
    )
    existing = connection.execute(
        """
        SELECT *
        FROM subscriptions
        WHERE user_id = %s
          AND status = 'active'
          AND lower(counterparty) = lower(%s)
          AND direction = %s
          AND currency = %s
        ORDER BY created_at ASC
        LIMIT 1
        FOR UPDATE
        """,
        (user_id, draft.counterparty, draft.direction, draft.currency),
    ).fetchone()

    target_entry_id = entry_id
    if target_entry_id is None:
        entry_row = connection.execute(
            "SELECT id FROM entries WHERE document_id = %s AND user_id = %s",
            (document_id, user_id),
        ).fetchone()
        if isinstance(entry_row, dict) and "id" in entry_row:
            target_entry_id = _coerce_uuid(entry_row["id"])

    if isinstance(existing, dict) and "id" in existing:
        sub_id = _coerce_uuid(existing["id"])
        if target_entry_id is not None and _pays_a_cycle_of(
            connection, target_entry_id, sub_id, user_id=user_id
        ):
            # A paid copy of an invoice merged into an entry that already pays one of this
            # subscription's cycles, so the cycle and the schedule stay as they are.
            return sub_id
        cycle_date = _claim_billing_cycle(
            connection,
            existing,
            entry_date,
            user_id=user_id,
            purged_digests=purged_digests,
        )
        existing_last = _coerce_date(existing.get("last_charged_on"))
        existing_next = _coerce_date(existing.get("next_charge_on"))
        updated_last = max(existing_last, cycle_date) if existing_last else cycle_date
        # Paying the next due cycle moves the schedule on. Earlier due cycles stay due, and the
        # materializer bills them and skips the cycle this charge now pays.
        updated_next = existing_next
        if existing_next is None or existing_next == cycle_date:
            updated_next = next_occurrence(
                cycle_date,
                existing["cadence_unit"],
                int(existing["cadence_interval"]),
                existing.get("billing_day"),
                existing.get("billing_month"),
            )
        connection.execute(
            """
            UPDATE subscriptions
            SET last_charged_on = %s, next_charge_on = %s, updated_at = now()
            WHERE id = %s AND user_id = %s
            """,
            (updated_last, updated_next, sub_id, user_id),
        )
    else:
        sub_id = uuid4()
        cycle_date = entry_date
        # A new subscription starts billing from today: approving an old receipt never
        # backfills the cycles since.
        next_due = _advance_to_or_after(
            next_occurrence(entry_date, unit, interval, billing_day, billing_month),
            ledger_today(),
            unit,
            interval,
            billing_day,
            billing_month,
        )
        connection.execute(
            """
            INSERT INTO subscriptions (
                id, user_id, source_document_id, direction, status, counterparty, description,
                category, amount, currency, cadence_unit, cadence_interval, billing_day,
                billing_month, start_on, next_charge_on, last_charged_on
            )
            VALUES (
                %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            """,
            (
                sub_id, user_id, document_id, draft.direction, draft.counterparty,
                draft.description, draft.category,
                stored_money(draft.amount, draft.currency),
                draft.currency, unit, interval, billing_day, billing_month,
                entry_date, next_due, entry_date,
            ),
        )

    if target_entry_id is not None:
        connection.execute(
            """
            UPDATE entries SET subscription_id = %s, billing_period_date = %s
            WHERE id = %s AND user_id = %s
            """,
            (sub_id, cycle_date, target_entry_id, user_id),
        )

    return sub_id
