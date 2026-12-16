"""Advisory-locked billing of due subscription cycles, each with a generated charge note."""

from __future__ import annotations

import logging
import re
from datetime import date
from hashlib import sha256
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool

from ledger import db
from ledger.cadence import format_cadence_label, format_schedule_summary, next_occurrence
from ledger.fx import is_supported_currency, quantize_money
from ledger.schemas import ConfirmedEntry, DraftValues, SourcePage, ledger_today
from ledger.storage import Originals

logger = logging.getLogger(__name__)

# Cycles billed per subscription and run, so one long-overdue subscription cannot hold the
# billing lock for long. The next run continues where this one stopped.
MAX_CYCLES_PER_RUN = 60

# Active subscriptions with a cycle due, or past their end date and still to be closed. Both
# placeholders take today's date.
_DUE_ANY_USER = """
    status = 'active'
    AND (next_charge_on <= %s OR (end_on IS NOT NULL AND end_on < %s))
"""
_DUE = f"user_id = %s AND {_DUE_ANY_USER}"

# The digest and contents of a billed cycle's note, stored in S3 after commit.
CycleNote = tuple[str, bytes]


def lock_user_billing(connection: Connection, user_id: UUID) -> None:
    """Take the per-user lock shared by the materializer and every subscription writer.

    Writers take it before any row or invoice lock, so concurrent edits and billing runs queue
    in one order instead of deadlocking on each other's locks.
    """
    db.lock(connection, f"subscriptions:materialize:{user_id}")


def store_cycle_notes(originals: Originals, notes: list[CycleNote], *, user_id: UUID) -> None:
    """Store cycle notes once the transaction that created their documents has committed.

    Keys are content-addressed, so a failed upload is harmless: the file route serves recurring
    notes from their source_text when S3 misses.
    """
    for digest, data in notes:
        try:
            originals.put(digest, data, "text/plain", user_id=user_id)
        except (BotoCoreError, ClientError) as exc:
            logger.warning("Could not store recurring subscription note %s in S3: %s", digest, exc)


def users_with_due_subscriptions(connection: Connection, *, today: date) -> list[UUID]:
    rows = connection.execute(
        f"SELECT DISTINCT user_id FROM subscriptions WHERE {_DUE_ANY_USER} ORDER BY user_id",
        (today, today),
    ).fetchall()
    return [row["user_id"] for row in rows]


def materialize_due_subscriptions(
    connection: Connection,
    *,
    user_id: UUID,
    today: date | None = None,
    notes: list[CycleNote] | None = None,
    max_cycles_per_sub: int = MAX_CYCLES_PER_RUN,
) -> int:
    """Idempotently create paid ledger entries for every active due subscription cycle.

    Each new cycle's note is appended to ``notes``; pass them to ``store_cycle_notes`` after the
    transaction commits, so S3 is never called while the billing locks are held.
    """
    ref_today = today or ledger_today()
    params = (user_id, ref_today, ref_today)
    probe = connection.execute(f"SELECT 1 FROM subscriptions WHERE {_DUE} LIMIT 1", params)
    if probe.fetchone() is None:
        return 0
    lock_user_billing(connection, user_id)
    due = connection.execute(
        f"SELECT * FROM subscriptions WHERE {_DUE} ORDER BY next_charge_on, id FOR UPDATE",
        params,
    ).fetchall()
    return sum(
        _bill_subscription(
            connection,
            subscription,
            ref_today,
            notes=notes if notes is not None else [],
            max_cycles=max_cycles_per_sub,
        )
        for subscription in due
    )


def materialize_due_subscriptions_pool(
    pool: ConnectionPool,
    *,
    user_id: UUID,
    originals: Originals | None = None,
    today: date | None = None,
) -> int:
    """Bill a user's due cycles in one transaction, then store their notes in ``originals``.

    Without ``originals`` the notes are not stored, and the file route serves them from their
    source_text. Only the Copilot path still bills without them.
    """
    notes: list[CycleNote] = []
    with pool.connection() as connection:
        count = materialize_due_subscriptions(
            connection, user_id=user_id, today=today, notes=notes
        )
    if originals is not None:
        store_cycle_notes(originals, notes, user_id=user_id)
    return count


def _bill_subscription(
    connection: Connection,
    sub: dict,
    today: date,
    *,
    notes: list[CycleNote],
    max_cycles: int,
) -> int:
    """Bill ``sub``'s cycles due by ``today`` and move its schedule past them."""
    if not is_supported_currency(sub["currency"]):
        logger.warning(
            "Skipping materialization for subscription %s with unsupported currency %s",
            sub["id"],
            sub["currency"],
        )
        return 0
    anchors = _anchors(sub)
    due, last_charged, end_on = sub["next_charge_on"], sub["last_charged_on"], sub["end_on"]
    billed = cycles = 0
    ended = False
    while due <= today and cycles < max_cycles and (end_on is None or due <= end_on):
        billed += _bill_cycle(connection, sub, due, notes)
        last_charged = due
        cycles += 1
        try:
            due = next_occurrence(due, *anchors)
        except ValueError:
            ended = True
            break
    ended = ended or (end_on is not None and (due > end_on or end_on < today))
    if cycles or ended:
        connection.execute(
            """
            UPDATE subscriptions
            SET last_charged_on = %(last_charged)s,
                next_charge_on = %(due)s,
                status = CASE WHEN %(ended)s THEN 'cancelled' ELSE status END,
                cancelled_at = CASE WHEN %(ended)s THEN COALESCE(cancelled_at, now())
                                    ELSE cancelled_at END,
                updated_at = now()
            WHERE id = %(id)s AND user_id = %(user_id)s
            """,
            {
                "last_charged": last_charged,
                "due": due,
                "ended": ended,
                "id": sub["id"],
                "user_id": sub["user_id"],
            },
        )
    return billed


def _bill_cycle(connection: Connection, sub: dict, due: date, notes: list[CycleNote]) -> int:
    """Bill one cycle unless it already has an entry; return how many entries were created."""
    already_billed = connection.execute(
        """
        SELECT 1 FROM entries
        WHERE subscription_id = %s AND billing_period_date = %s AND user_id = %s
        """,
        (sub["id"], due, sub["user_id"]),
    ).fetchone()
    if already_billed is not None:
        return 0
    document_id, entry_id = uuid4(), uuid4()
    note = cycle_note(document_id, sub, due)
    data = note.encode()
    digest = sha256(data).hexdigest()
    base_reference = f"SUB-{sub['id'].hex[:8].upper()}-{due.strftime('%Y%m%d')}"
    # Another entry may already use the natural reference, so a suffixed one is the fallback.
    for reference in (base_reference, f"{base_reference}-{entry_id.hex[:4].upper()}"):
        entry = _cycle_entry(sub, due, reference)
        db.lock_invoice(
            connection,
            user_id=sub["user_id"],
            direction=entry.direction,
            currency=entry.currency,
            counterparty=entry.counterparty,
            reference=reference,
        )
        try:
            with connection.transaction():
                db.insert_document(
                    connection,
                    document_id,
                    cycle_filename(sub["counterparty"], due, document_id),
                    "text/plain",
                    digest,
                    entry,
                    SourcePage(label=db.RECURRING_CHARGE_SOURCE, text=note),
                    user_id=sub["user_id"],
                    status="approved",
                )
                db.insert_entry(
                    connection,
                    entry_id,
                    document_id,
                    entry,
                    user_id=sub["user_id"],
                    subscription_id=sub["id"],
                    billing_period_date=due,
                )
        except UniqueViolation:
            logger.warning(
                "Invoice reference collision while materializing subscription %s cycle %s (%s)",
                sub["id"],
                due.isoformat(),
                reference,
            )
            continue
        notes.append((digest, data))
        return 1
    return 0


def _cycle_entry(sub: dict, due: date, reference: str) -> ConfirmedEntry:
    cadence_label = format_cadence_label(*_anchors(sub))
    return DraftValues(
        direction=sub["direction"],
        status="paid",
        counterparty=sub["counterparty"],
        reference=reference,
        description=sub["description"],
        category=sub["category"],
        amount=quantize_money(sub["amount"], sub["currency"]),
        currency=sub["currency"],
        issued_on=due,
        paid_on=due,
        evidence=f"Auto-billed {cadence_label} cycle ({due.isoformat()})",
        is_recurring=True,
        cadence_unit=sub["cadence_unit"],
        cadence_interval=sub["cadence_interval"],
        billing_day=sub["billing_day"],
        billing_month=sub["billing_month"],
    ).confirmed(sub["currency"])


def cycle_filename(counterparty: str, due: date, document_id: UUID) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", counterparty.lower()).strip("-")[:36] or "subscription"
    return f"sub-{slug}-{due.isoformat()}-{document_id.hex[:6]}.txt"


def _anchors(sub: dict) -> tuple:
    return sub["cadence_unit"], sub["cadence_interval"], sub["billing_day"], sub["billing_month"]


def cycle_note(document_id: UUID, sub: dict, due: date) -> str:
    anchors = _anchors(sub)
    lines = [
        "RECURRING SUBSCRIPTION CHARGE",
        f"Record ID: {document_id}",
        f"Subscription ID: {sub['id']}",
        f"Direction: {sub['direction']}",
        f"Counterparty: {sub['counterparty']}",
        f"Description: {sub['description']}",
        f"Category: {sub['category']}",
        f"Cadence: {format_cadence_label(*anchors)} ({format_schedule_summary(*anchors)})",
        f"Billing cycle date: {due.isoformat()}",
        f"Amount: {quantize_money(sub['amount'], sub['currency'])}",
        f"Currency: {sub['currency']}",
    ]
    if sub["source_document_id"]:
        lines.append(f"Source Document ID: {sub['source_document_id']}")
    if sub["notes"]:
        lines.append(f"Notes: {sub['notes']}")
    return "\n".join(lines) + "\n"
