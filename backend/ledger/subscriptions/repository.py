"""PostgreSQL CRUD, summary KPI aggregation, and review linking for subscriptions."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from psycopg_pool import ConnectionPool

from ledger import db
from ledger.cadence import (
    advance_to_or_after,
    annual_equivalent_amount,
    cycle_match_window,
    first_occurrence,
    format_cadence_label,
    format_schedule_summary,
    monthly_equivalent_amount,
    next_occurrence,
)
from ledger.categorize import infer_category
from ledger.errors import NotFound
from ledger.fx import quantize_money, rate_between, safe_rate_and_convert
from ledger.schemas import (
    CadenceUnit,
    ConfirmedEntry,
    Subscription,
    SubscriptionCreate,
    SubscriptionListResponse,
    SubscriptionStatus,
    SubscriptionSummary,
    SubscriptionUpdate,
    ledger_today,
    stored_money,
)
from ledger.storage import Originals

from .materialize import (
    CycleNote,
    lock_user_billing,
    materialize_due_subscriptions,
    store_cycle_notes,
)

_CADENCE_COLUMNS = ("cadence_unit", "cadence_interval", "billing_day", "billing_month")


class SourceDocumentNotFound(NotFound):
    """The document a subscription should cite does not exist for this user."""


def subscription_view(row: dict[str, Any], *, base_currency: str = "USD") -> Subscription:
    """Build the API view of a subscription row, with its amount and run-rate in the base."""
    source_currency = row["currency"]
    target_currency = base_currency.strip().upper()
    raw_amount = quantize_money(row["amount"], source_currency)
    base_amt, fx_r = safe_rate_and_convert(raw_amount, source_currency, target_currency)
    anchors = tuple(row[key] for key in _CADENCE_COLUMNS)
    return Subscription(
        id=row["id"],
        source_document_id=row["source_document_id"],
        direction=row["direction"],
        status=row["status"],
        counterparty=row["counterparty"],
        description=row["description"],
        category=row["category"],
        amount=raw_amount,
        currency=source_currency,
        base_amount=base_amt,
        base_currency=target_currency,
        fx_rate=fx_r,
        monthly_equivalent=monthly_equivalent_amount(
            base_amt, row["cadence_unit"], row["cadence_interval"], currency=target_currency
        ),
        cadence_unit=row["cadence_unit"],
        cadence_interval=row["cadence_interval"],
        cadence_label=format_cadence_label(*anchors),
        schedule_summary=format_schedule_summary(*anchors),
        billing_day=row["billing_day"],
        billing_month=row["billing_month"],
        start_on=row["start_on"],
        next_charge_on=row["next_charge_on"],
        last_charged_on=row["last_charged_on"],
        end_on=row["end_on"],
        paused_at=row["paused_at"],
        cancelled_at=row["cancelled_at"],
        notes=row["notes"],
        charge_count=row.get("charge_count", 0),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def summarize_subscriptions(
    subscriptions: list[Subscription], *, currency: str, today: date
) -> SubscriptionSummary:
    """Count subscriptions by status and add up the active ones' run-rates in ``currency``."""
    counts = {status: 0 for status in ("active", "paused", "cancelled")}
    monthly = {"income": Decimal(0), "expense": Decimal(0)}
    annual_expenses = upcoming_total = Decimal(0)
    upcoming_count = 0
    for item in subscriptions:
        counts[item.status] += 1
        if item.status != "active":
            continue
        monthly[item.direction] += item.monthly_equivalent
        if item.direction == "income":
            continue
        annual_expenses += annual_equivalent_amount(
            item.base_amount, item.cadence_unit, item.cadence_interval, currency=currency
        )
        charges = _charges_in_next_30_days(item, today)
        upcoming_count += bool(charges)
        upcoming_total += item.base_amount * charges

    return SubscriptionSummary(
        currency=currency.strip().upper(),
        active_count=counts["active"],
        paused_count=counts["paused"],
        cancelled_count=counts["cancelled"],
        monthly_recurring_expenses=quantize_money(monthly["expense"], currency),
        monthly_recurring_income=quantize_money(monthly["income"], currency),
        annual_recurring_expenses=quantize_money(annual_expenses, currency),
        upcoming_30d_total=quantize_money(upcoming_total, currency),
        upcoming_count=upcoming_count,
    )


def _charges_in_next_30_days(item: Subscription, today: date) -> int:
    """Count the charges after today and within 30 days, at most 31.

    Cycles due by today are billed already, or about to be by the next billing run, so a
    subscription that has not been billed yet counts the same as one that has.
    """
    anchors = (item.cadence_unit, item.cadence_interval, item.billing_day, item.billing_month)
    horizon = today + timedelta(days=30)
    due = advance_to_or_after(item.next_charge_on, today + timedelta(days=1), *anchors)
    charges = 0
    while due <= horizon and (item.end_on is None or due <= item.end_on) and charges < 31:
        charges += 1
        try:
            due = next_occurrence(due, *anchors)
        except ValueError:
            break
    return charges


_SUBSCRIPTION_WITH_CHARGES = """
SELECT s.*,
       (
           SELECT count(*)
           FROM entries e
           WHERE e.user_id = s.user_id AND e.subscription_id = s.id
       ) AS charge_count
FROM subscriptions s
"""


def list_subscriptions(
    pool: ConnectionPool,
    *,
    currency: str = "USD",
    status: SubscriptionStatus | None = None,
    query: str | None = None,
    user_id: UUID,
    today: date | None = None,
    materialize: bool = False,
    originals: Originals | None = None,
) -> dict[str, Any]:
    """List user subscriptions with run-rate KPIs and optional status/search filtering.

    ``materialize`` bills due cycles first. Only the Copilot path still asks for that; the API
    bills from its timer and POST /api/subscriptions/materialize, so this read stays pure.
    """
    ref_today = today or ledger_today()
    target_currency = currency.strip().upper()
    notes: list[CycleNote] = []
    with pool.connection() as connection:
        if materialize:
            materialize_due_subscriptions(connection, user_id=user_id, today=ref_today, notes=notes)
        rows = connection.execute(
            f"""
            {_SUBSCRIPTION_WITH_CHARGES}
            WHERE s.user_id = %s
            ORDER BY
                CASE s.status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                s.next_charge_on ASC,
                lower(s.counterparty) ASC,
                s.id ASC
            """,
            (user_id,),
        ).fetchall()
    if originals is not None:
        store_cycle_notes(originals, notes, user_id=user_id)

    items = [subscription_view(row, base_currency=target_currency) for row in rows]
    summary = summarize_subscriptions(items, currency=target_currency, today=ref_today)
    if status is not None:
        items = [item for item in items if item.status == status]
    if query and query.strip():
        needle = query.strip().lower()
        items = [item for item in items if _matches(item, needle)]
    return SubscriptionListResponse(summary=summary, subscriptions=items).model_dump(mode="json")


def _matches(item: Subscription, needle: str) -> bool:
    fields = (
        item.counterparty,
        item.description,
        item.category,
        item.cadence_label,
        item.schedule_summary,
        item.notes or "",
    )
    return any(needle in field.lower() for field in fields)


def get_subscription(
    connection: Connection,
    subscription_id: UUID,
    *,
    currency: str = "USD",
    user_id: UUID,
) -> dict[str, Any] | None:
    row = connection.execute(
        f"{_SUBSCRIPTION_WITH_CHARGES} WHERE s.id = %s AND s.user_id = %s",
        (subscription_id, user_id),
    ).fetchone()
    if row is None:
        return None
    return subscription_view(row, base_currency=currency).model_dump(mode="json")


def _billing_anchors(
    unit: CadenceUnit, billing_day: int | None, billing_month: int | None, anchor: date
) -> tuple[int | None, int | None]:
    """Resolve the billing day and month a cadence uses, defaulting to ``anchor``'s."""
    if unit == "month":
        return billing_day or anchor.day, None
    if unit == "year":
        return billing_day or anchor.day, billing_month or anchor.month
    return None, None


def create_subscription(
    connection: Connection,
    payload: SubscriptionCreate,
    *,
    currency: str = "USD",
    user_id: UUID,
    today: date | None = None,
    materialize: bool = True,
    notes: list[CycleNote] | None = None,
) -> dict[str, Any]:
    """Create a subscription and bill its due cycles; see ``materialize_due_subscriptions``
    for ``notes``."""
    lock_user_billing(connection, user_id)
    ref_today = today or ledger_today()
    sub_currency = (payload.currency or currency).strip().upper()
    unit, interval = payload.cadence_unit, payload.cadence_interval
    start_on = payload.start_on or ref_today
    billing_day, billing_month = _billing_anchors(
        unit, payload.billing_day, payload.billing_month, payload.next_charge_on or start_on
    )
    next_charge_on = payload.next_charge_on or first_occurrence(
        start_on, unit, interval, billing_day, billing_month
    )
    _check_schedule(start_on, next_charge_on, payload.end_on, active=True)
    rate_between(sub_currency, currency)
    if payload.source_document_id is not None and (
        db.find_document(connection, payload.source_document_id, for_update=True, user_id=user_id)
        is None
    ):
        raise SourceDocumentNotFound("Source document not found.")

    cadence_label = format_cadence_label(unit, interval, billing_day, billing_month)
    description = (
        payload.description or f"{payload.counterparty} {cadence_label.lower()} subscription"
    )
    inferred = infer_category(payload.counterparty, description, payload.direction, payload.category)
    default_category = "income" if payload.direction == "income" else "software"
    category = (inferred or payload.category or default_category).strip().lower()

    sub_id = uuid4()
    try:
        row = connection.execute(
            """
            INSERT INTO subscriptions (
                id, user_id, source_document_id, direction, status, counterparty, description,
                category, amount, currency, cadence_unit, cadence_interval, billing_day,
                billing_month, start_on, next_charge_on, end_on, notes
            )
            VALUES (
                %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )
            RETURNING *
            """,
            (
                sub_id, user_id, payload.source_document_id, payload.direction,
                payload.counterparty, description, category,
                stored_money(payload.amount, sub_currency), sub_currency,
                unit, interval, billing_day, billing_month,
                start_on, next_charge_on, payload.end_on, payload.notes,
            ),
        ).fetchone()
    except ForeignKeyViolation as exc:
        raise SourceDocumentNotFound("Source document not found.") from exc

    if materialize and next_charge_on <= ref_today:
        materialize_due_subscriptions(connection, user_id=user_id, today=ref_today, notes=notes)
        row = connection.execute(
            f"{_SUBSCRIPTION_WITH_CHARGES} WHERE s.id = %s AND s.user_id = %s", (sub_id, user_id)
        ).fetchone()
    return subscription_view(row, base_currency=currency).model_dump(mode="json")


def _check_schedule(
    start_on: date, next_charge_on: date, end_on: date | None, *, active: bool
) -> None:
    if end_on is not None and end_on < start_on:
        raise ValueError("End date must be on or after start date.")
    if next_charge_on < start_on:
        raise ValueError("Next charge date must be on or after start date.")
    if active and end_on is not None and next_charge_on > end_on:
        raise ValueError("Next charge date must be on or before end date.")


def update_subscription(
    connection: Connection,
    subscription_id: UUID,
    payload: SubscriptionUpdate,
    *,
    currency: str = "USD",
    user_id: UUID,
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
    if existing is None:
        return None

    changes = _updated_values(existing, payload, currency=currency)
    changes |= _updated_schedule(existing, payload, today=ref_today)
    changes |= _status_timestamps(existing, changes["status"])
    _check_schedule(
        existing["start_on"],
        changes["next_charge_on"],
        changes["end_on"],
        active=changes["status"] == "active",
    )
    connection.execute(
        """
        UPDATE subscriptions
        SET direction = %(direction)s, status = %(status)s, counterparty = %(counterparty)s,
            description = %(description)s, category = %(category)s, amount = %(amount)s,
            currency = %(currency)s, cadence_unit = %(cadence_unit)s,
            cadence_interval = %(cadence_interval)s, billing_day = %(billing_day)s,
            billing_month = %(billing_month)s, next_charge_on = %(next_charge_on)s,
            end_on = %(end_on)s, paused_at = %(paused_at)s, cancelled_at = %(cancelled_at)s,
            notes = %(notes)s, updated_at = now()
        WHERE id = %(id)s AND user_id = %(user_id)s
        """,
        {**changes, "id": subscription_id, "user_id": user_id},
    )
    if materialize and changes["status"] == "active" and changes["next_charge_on"] <= ref_today:
        materialize_due_subscriptions(connection, user_id=user_id, today=ref_today, notes=notes)
    return get_subscription(connection, subscription_id, currency=currency, user_id=user_id)


def _updated_values(
    existing: dict[str, Any], payload: SubscriptionUpdate, *, currency: str
) -> dict[str, Any]:
    """Merge the descriptive fields and the amount of ``payload`` into ``existing``."""
    fields_set = payload.model_fields_set
    values = {
        "status": payload.status or existing["status"],
        "counterparty": payload.counterparty or existing["counterparty"],
        "description": payload.description or existing["description"],
        "direction": payload.direction or existing["direction"],
        "category": existing["category"],
        "currency": payload.currency or existing["currency"],
        "amount": existing["amount"],
        "notes": payload.notes if "notes" in fields_set else existing["notes"],
    }
    if "category" in fields_set and payload.category is not None:
        inferred = infer_category(
            values["counterparty"], values["description"], values["direction"], payload.category
        )
        values["category"] = (inferred or payload.category).strip().lower()
    rate_between(values["currency"], currency)
    if payload.amount is not None or payload.currency is not None:
        values["amount"] = stored_money(payload.amount or existing["amount"], values["currency"])
    return values


def _updated_schedule(
    existing: dict[str, Any], payload: SubscriptionUpdate, *, today: date
) -> dict[str, Any]:
    """Resolve the cadence, end date and next charge after an update."""
    fields_set = payload.model_fields_set
    unit: CadenceUnit = payload.cadence_unit or existing["cadence_unit"]
    interval = payload.cadence_interval or existing["cadence_interval"]
    anchors = (unit, interval, *_updated_billing_anchors(existing, payload, unit))
    old_anchors = tuple(existing[key] for key in _CADENCE_COLUMNS)
    old_next: date = existing["next_charge_on"]
    resuming = payload.status == "active" and existing["status"] in ("paused", "cancelled")
    if payload.next_charge_on is not None:
        next_charge_on = payload.next_charge_on
    elif anchors != old_anchors:
        last_charged = existing["last_charged_on"]
        next_charge_on = (
            next_occurrence(last_charged, *anchors)
            if last_charged is not None
            else first_occurrence(existing["start_on"], *anchors)
        )
        if resuming or old_next >= today:
            next_charge_on = advance_to_or_after(next_charge_on, today, *anchors)
    elif resuming:
        next_charge_on = advance_to_or_after(old_next, today, *anchors)
    else:
        next_charge_on = old_next

    if payload.clear_end_on:
        end_on = None
    elif "end_on" in fields_set:
        end_on = payload.end_on
    else:
        end_on = existing["end_on"]
    return dict(zip(_CADENCE_COLUMNS, anchors, strict=True)) | {
        "end_on": end_on,
        "next_charge_on": next_charge_on,
    }



def _updated_billing_anchors(
    existing: dict[str, Any], payload: SubscriptionUpdate, unit: CadenceUnit
) -> tuple[int | None, int | None]:
    """Keep the billing day and month unless the update sets them or a new next charge."""
    if unit not in ("month", "year"):
        return None, None
    next_on = payload.next_charge_on
    old_next: date = existing["next_charge_on"]
    day = payload.billing_day or (
        next_on.day if next_on else existing["billing_day"] or old_next.day
    )
    if unit == "month":
        return day, None
    month = payload.billing_month or (
        next_on.month if next_on else existing["billing_month"] or old_next.month
    )
    return day, month


def _status_timestamps(existing: dict[str, Any], status: SubscriptionStatus) -> dict[str, Any]:
    """Stamp when a subscription was paused or cancelled; resuming clears both stamps."""
    now = datetime.now(timezone.utc)
    paused_at, cancelled_at = existing["paused_at"], existing["cancelled_at"]
    if status == "paused" and (existing["status"] != "paused" or paused_at is None):
        paused_at = now
    elif status == "cancelled" and (existing["status"] != "cancelled" or cancelled_at is None):
        cancelled_at = now
    elif status == "active":
        paused_at = cancelled_at = None
    return {"paused_at": paused_at, "cancelled_at": cancelled_at}


def delete_subscription(
    connection: Connection,
    subscription_id: UUID,
    *,
    delete_entries: bool = False,
    user_id: UUID,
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
        linked = connection.execute(
            """
            SELECT id FROM entries
            WHERE subscription_id = %s AND user_id = %s
            FOR UPDATE
            """,
            (subscription_id, user_id),
        ).fetchall()
        deleted_entries = sum(
            db.delete_entry(
                connection,
                row["id"],
                user_id=user_id,
                reverted_documents=reverted_documents,
                purged_digests=purged_digests,
            )
            for row in linked
        )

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
    reverted_documents: list[dict] | None,
) -> date:
    """Return the billing date a reviewed charge pays, clearing an auto-billed placeholder.

    A charge pays the cycle whose billing date lies within ``cycle_match_window`` of it: one
    already billed, or the first unbilled one on or after ``next_charge_on``. The window is
    the same on both sides and for both cases, so the cycle a charge pays does not depend on
    whether the materializer billed it first.
    """
    anchors = tuple(sub[key] for key in _CADENCE_COLUMNS)
    window = cycle_match_window(sub["cadence_unit"], sub["cadence_interval"])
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
        (user_id, sub["id"], entry_date - window, entry_date + window, entry_date),
    ).fetchone()
    if billed is not None:
        cycle_date: date = billed["billing_period_date"]
        if billed["source_label"] != db.RECURRING_CHARGE_SOURCE:
            raise db.InvoiceConflict(
                f"{sub['counterparty']} already has a recorded charge for the "
                f"{cycle_date.isoformat()} billing cycle. Reject this duplicate, or turn off "
                "recurring to record it as a separate charge."
            )
        db.delete_entry(
            connection,
            billed["id"],
            user_id=user_id,
            purged_digests=purged_digests,
            reverted_documents=reverted_documents,
        )
        return cycle_date

    candidate = advance_to_or_after(sub["next_charge_on"], entry_date - window, *anchors)
    return candidate if candidate - entry_date <= window else entry_date


def _pays_a_cycle_of(
    connection: Connection, entry_id: UUID, sub_id: UUID, *, user_id: UUID
) -> bool:
    row = connection.execute(
        "SELECT subscription_id, billing_period_date FROM entries WHERE id = %s AND user_id = %s",
        (entry_id, user_id),
    ).fetchone()
    return (
        row is not None
        and row["billing_period_date"] is not None
        and row["subscription_id"] == sub_id
    )


def link_or_create_subscription_from_review(
    connection: Connection,
    *,
    document_id: UUID,
    entry_id: UUID,
    entry: ConfirmedEntry,
    user_id: UUID,
    purged_digests: list[str] | None = None,
    reverted_documents: list[dict] | None = None,
) -> UUID:
    """Link an approved recurring entry to an existing or newly created subscription.

    The charge takes over the billing cycle it falls in, so a cycle is counted once: an
    auto-billed placeholder for that cycle is deleted (see ``db.delete_entry`` for
    ``purged_digests`` and ``reverted_documents``), and a second real charge for the cycle
    raises ``InvoiceConflict``. An entry that already pays one of the subscription's cycles
    keeps it. A new subscription never bills past cycles: its next charge is the first billing
    date on or after today. Take ``lock_user_billing`` before writing the entry, as the
    materializer does, so the two cannot deadlock.
    """
    rate_between(entry.currency, "USD")
    lock_user_billing(connection, user_id)
    db.lock(
        connection,
        f"subscription:{user_id}:{entry.direction}:{entry.currency}:{entry.counterparty}",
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
        (user_id, entry.counterparty, entry.direction, entry.currency),
    ).fetchone()
    if existing is None:
        sub_id, cycle_date = _create_from_review(connection, document_id, entry, user_id=user_id)
    elif _pays_a_cycle_of(connection, entry_id, existing["id"], user_id=user_id):
        # A paid copy of an invoice merged into an entry that already pays one of this
        # subscription's cycles, so the cycle and the schedule stay as they are.
        return existing["id"]
    else:
        sub_id = existing["id"]
        cycle_date = _claim_billing_cycle(
            connection,
            existing,
            entry.charged_on,
            user_id=user_id,
            purged_digests=purged_digests,
            reverted_documents=reverted_documents,
        )
        _record_paid_cycle(connection, existing, cycle_date, user_id=user_id)

    connection.execute(
        """
        UPDATE entries SET subscription_id = %s, billing_period_date = %s
        WHERE id = %s AND user_id = %s
        """,
        (sub_id, cycle_date, entry_id, user_id),
    )
    return sub_id


def _record_paid_cycle(
    connection: Connection, sub: dict[str, Any], cycle_date: date, *, user_id: UUID
) -> None:
    """Note that ``cycle_date`` is paid; paying the next due cycle moves the schedule on.

    Earlier due cycles stay due, and the materializer bills them and skips the cycle this
    charge now pays.
    """
    last_charged = max(sub["last_charged_on"] or cycle_date, cycle_date)
    next_charge_on = sub["next_charge_on"]
    if next_charge_on == cycle_date:
        next_charge_on = next_occurrence(cycle_date, *(sub[key] for key in _CADENCE_COLUMNS))
    connection.execute(
        """
        UPDATE subscriptions
        SET last_charged_on = %s, next_charge_on = %s, updated_at = now()
        WHERE id = %s AND user_id = %s
        """,
        (last_charged, next_charge_on, sub["id"], user_id),
    )


def _create_from_review(
    connection: Connection, document_id: UUID, entry: ConfirmedEntry, *, user_id: UUID
) -> tuple[UUID, date]:
    """Start a subscription at a reviewed charge; it bills from today on, never backfilling."""
    charged_on = entry.charged_on
    anchors = (
        entry.cadence_unit or "month",
        entry.cadence_interval or 1,
        *_billing_anchors(
            entry.cadence_unit or "month", entry.billing_day, entry.billing_month, charged_on
        ),
    )
    next_due = advance_to_or_after(next_occurrence(charged_on, *anchors), ledger_today(), *anchors)
    sub_id = uuid4()
    connection.execute(
        """
        INSERT INTO subscriptions (
            id, user_id, source_document_id, direction, status, counterparty, description,
            category, amount, currency, cadence_unit, cadence_interval, billing_day,
            billing_month, start_on, next_charge_on, last_charged_on
        )
        VALUES (%s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            sub_id, user_id, document_id, entry.direction, entry.counterparty,
            entry.description, entry.category,
            stored_money(entry.amount, entry.currency), entry.currency,
            *anchors, charged_on, next_due, charged_on,
        ),
    )
    return sub_id, charged_on
