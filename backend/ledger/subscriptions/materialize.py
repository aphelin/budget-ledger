"""Advisory-locked subscription auto-materialization and synthetic cycle receipt generation."""

from __future__ import annotations

import logging
import re
import sys
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from hashlib import sha256
from typing import Any
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from ledger.auth import DEMO_USER_ID
from ledger.fx import is_supported_currency, quantize_money
from ledger.schemas import CadenceUnit, DraftValues, ledger_today

from .schedule import (
    _coerce_date,
    _coerce_uuid,
    format_cadence_label,
    format_schedule_summary,
    next_occurrence,
)

logger = logging.getLogger(__name__)


def _resolve_hook(name: str, local_fn: Any, original_fn: Any) -> Any:
    """Respect monkeypatches applied to ``ledger.subscriptions`` as well as submodules."""
    pkg = sys.modules.get("ledger.subscriptions")
    pkg_fn = getattr(pkg, name, None)
    if pkg_fn is not None and pkg_fn is not original_fn:
        return pkg_fn
    return local_fn


def _lock(connection: Connection, name: str) -> None:
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(lower(%s), 0))",
        (name,),
    )


def lock_user_billing(connection: Connection, user_id: UUID) -> None:
    """Take the per-user lock shared by the materializer and every subscription writer.

    Writers take it before any row or invoice lock, so concurrent edits and billing runs queue
    in one order instead of deadlocking on each other's locks.
    """
    _lock(connection, f"subscriptions:materialize:{user_id}")


def _savepoint(connection: Connection):
    txn = getattr(connection, "transaction", None)
    return txn() if callable(txn) else nullcontext()


def _subscription_cycle_filename(counterparty: str, due: date, document_id: UUID) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", counterparty.lower()).strip("-")[:36] or "subscription"
    return f"sub-{slug}-{due.isoformat()}-{document_id.hex[:6]}.txt"


def _subscription_cycle_note(
    document_id: UUID,
    sub: dict[str, Any],
    due: date,
    cadence_label: str,
    schedule_summary: str,
) -> str:
    amount = quantize_money(Decimal(str(sub["amount"])), str(sub["currency"]))
    lines = [
        "RECURRING SUBSCRIPTION CHARGE",
        f"Record ID: {document_id}",
        f"Subscription ID: {sub['id']}",
        f"Direction: {sub['direction']}",
        f"Counterparty: {sub['counterparty']}",
        f"Description: {sub['description']}",
        f"Category: {sub['category']}",
        f"Cadence: {cadence_label} ({schedule_summary})",
        f"Billing cycle date: {due.isoformat()}",
        f"Amount: {amount}",
        f"Currency: {sub['currency']}",
    ]
    if sub.get("source_document_id"):
        lines.append(f"Source Document ID: {sub['source_document_id']}")
    if sub.get("notes"):
        lines.append(f"Notes: {sub['notes']}")
    return "\n".join(lines) + "\n"


# The digest and contents of a materialized cycle's note, stored in S3 after commit.
CycleNote = tuple[str, bytes]


def store_cycle_notes(originals: Any | None, notes: list[CycleNote], *, user_id: UUID) -> None:
    """Store cycle notes once the transaction that created their documents has committed.

    Keys are content-addressed, so a failed upload is harmless: the file route serves recurring
    notes from their source_text when S3 misses.
    """
    if originals is None:
        return
    for digest, data in notes:
        try:
            originals.put(digest, data, "text/plain", user_id=user_id)
        except (BotoCoreError, ClientError) as exc:
            logger.warning("Could not store recurring subscription note %s in S3: %s", digest, exc)


def materialize_due_subscriptions(
    connection: Connection,
    *,
    user_id: UUID = DEMO_USER_ID,
    today: date | None = None,
    notes: list[CycleNote] | None = None,
    max_cycles_per_sub: int = 60,
) -> int:
    """Idempotently create paid ledger entries for every active due subscription cycle.

    Each new cycle's note is appended to ``notes``; pass them to ``store_cycle_notes`` after the
    transaction commits, so S3 is never called while the billing locks are held.
    """
    ref_today = today or ledger_today()
    probe = connection.execute(
        """
        SELECT 1 AS has_due_subscription
        FROM subscriptions
        WHERE user_id = %s
          AND status = 'active'
          AND (next_charge_on <= %s OR (end_on IS NOT NULL AND end_on < %s))
        LIMIT 1
        """,
        (user_id, ref_today, ref_today),
    ).fetchone()
    if not isinstance(probe, dict) or not probe.get("has_due_subscription"):
        return 0

    lock_user_billing(connection, user_id)
    due_rows = connection.execute(
        """
        SELECT *
        FROM subscriptions
        WHERE user_id = %s
          AND status = 'active'
          AND (next_charge_on <= %s OR (end_on IS NOT NULL AND end_on < %s))
        ORDER BY next_charge_on ASC, id ASC
        FOR UPDATE
        """,
        (user_id, ref_today, ref_today),
    ).fetchall()

    materialized = 0
    for sub in due_rows:
        if not isinstance(sub, dict) or "cadence_unit" not in sub or "next_charge_on" not in sub:
            continue
        sub_id = _coerce_uuid(sub["id"])
        unit: CadenceUnit = sub["cadence_unit"]
        interval = max(1, int(sub["cadence_interval"]))
        billing_day = sub.get("billing_day")
        billing_month = sub.get("billing_month")
        due = _coerce_date(sub["next_charge_on"])
        end_on = _coerce_date(sub.get("end_on"))
        last_charged = _coerce_date(sub.get("last_charged_on"))
        currency = str(sub["currency"]).upper()
        amount = quantize_money(Decimal(str(sub["amount"])), currency)
        if not is_supported_currency(currency):
            logger.warning(
                "Skipping materialization for subscription %s with unsupported currency %s",
                sub_id,
                currency,
            )
            continue
        cadence_label = format_cadence_label(unit, interval, billing_day, billing_month)
        schedule_summary = format_schedule_summary(unit, interval, billing_day, billing_month)

        cycles_done = 0
        changed = False
        ended = False

        while due is not None and due <= ref_today and cycles_done < max_cycles_per_sub:
            if end_on is not None and due > end_on:
                ended = True
                changed = True
                break

            existing = connection.execute(
                """
                SELECT 1 AS exists_flag
                FROM entries
                WHERE subscription_id = %s AND billing_period_date = %s AND user_id = %s
                LIMIT 1
                """,
                (sub_id, due, user_id),
            ).fetchone()
            already_billed = isinstance(existing, dict) and bool(existing.get("exists_flag"))

            if not already_billed:
                doc_id = uuid4()
                entry_id = uuid4()
                filename = _subscription_cycle_filename(str(sub["counterparty"]), due, doc_id)
                note = _subscription_cycle_note(doc_id, sub, due, cadence_label, schedule_summary)
                data = note.encode("utf-8")
                digest = sha256(data).hexdigest()
                base_reference = f"SUB-{sub_id.hex[:8].upper()}-{due.strftime('%Y%m%d')}"
                evidence = f"Auto-billed {cadence_label} cycle ({due.isoformat()})"
                candidate_references = (
                    base_reference,
                    f"{base_reference}-{entry_id.hex[:4].upper()}",
                )
                inserted_cycle = False
                for reference in candidate_references:
                    _lock(
                        connection,
                        f"invoice:{user_id}:{sub['direction']}:{currency}:"
                        f"{sub['counterparty']}:{reference}",
                    )
                    draft = DraftValues(
                        direction=sub["direction"],
                        status="paid",
                        counterparty=str(sub["counterparty"]),
                        reference=reference,
                        description=str(sub["description"]),
                        category=str(sub["category"]),
                        amount=amount,
                        currency=currency,
                        issued_on=due,
                        paid_on=due,
                        evidence=evidence,
                        is_recurring=True,
                        cadence_unit=unit,
                        cadence_interval=interval,
                        billing_day=billing_day,
                        billing_month=billing_month,
                    ).confirmed(currency)
                    try:
                        with _savepoint(connection):
                            connection.execute(
                                """
                                INSERT INTO documents (
                                    id, user_id, filename, media_type, sha256, status, draft,
                                    source_label, source_text
                                )
                                VALUES (%s, %s, %s, 'text/plain', %s, 'approved', %s, 'Recurring subscription', %s)
                                """,
                                (
                                    doc_id,
                                    user_id,
                                    filename,
                                    digest,
                                    Jsonb(draft.model_dump(mode="json")),
                                    note,
                                ),
                            )
                            connection.execute(
                                """
                                INSERT INTO entries (
                                    id, user_id, document_id, subscription_id, billing_period_date,
                                    direction, status, counterparty, reference, description, category,
                                    amount, currency, issued_on, paid_on, evidence
                                )
                                VALUES (
                                    %(id)s, %(user_id)s, %(document_id)s, %(subscription_id)s,
                                    %(billing_period_date)s, %(direction)s, %(status)s, %(counterparty)s,
                                    %(reference)s, %(description)s, %(category)s, %(amount)s, %(currency)s,
                                    %(issued_on)s, %(paid_on)s, %(evidence)s
                                )
                                """,
                                {
                                    "id": entry_id,
                                    "user_id": user_id,
                                    "document_id": doc_id,
                                    "subscription_id": sub_id,
                                    "billing_period_date": due,
                                    **draft.model_dump(),
                                },
                            )
                        inserted_cycle = True
                        break
                    except UniqueViolation:
                        logger.warning(
                            "Invoice reference collision while materializing subscription %s cycle %s (%s)",
                            sub_id,
                            due.isoformat(),
                            reference,
                        )
                        continue
                if inserted_cycle:
                    if notes is not None:
                        notes.append((digest, data))
                    materialized += 1

            last_charged = due
            cycles_done += 1
            changed = True
            if end_on is not None and due >= end_on:
                try:
                    due = next_occurrence(due, unit, interval, billing_day, billing_month)
                except ValueError:
                    pass
                ended = True
                break
            try:
                due = next_occurrence(due, unit, interval, billing_day, billing_month)
            except ValueError:
                ended = True
                break

        if not ended and end_on is not None and (due is None or due > end_on or end_on < ref_today):
            ended = True
            changed = True

        if changed:
            if ended:
                connection.execute(
                    """
                    UPDATE subscriptions
                    SET status = 'cancelled',
                        cancelled_at = COALESCE(cancelled_at, now()),
                        last_charged_on = %s,
                        next_charge_on = %s,
                        updated_at = now()
                    WHERE id = %s AND user_id = %s
                    """,
                    (last_charged, due, sub_id, user_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE subscriptions
                    SET last_charged_on = %s,
                        next_charge_on = %s,
                        updated_at = now()
                    WHERE id = %s AND user_id = %s
                    """,
                    (last_charged, due, sub_id, user_id),
                )

    return materialized


_ORIG_MATERIALIZE_DUE_SUBSCRIPTIONS = materialize_due_subscriptions


def materialize_due_subscriptions_pool(
    pool: Any,
    *,
    user_id: UUID = DEMO_USER_ID,
    today: date | None = None,
    originals: Any | None = None,
    max_cycles_per_sub: int = 60,
) -> int:
    """Materialize due cycles in one transaction, then store their notes in ``originals``."""
    if pool is None or not hasattr(pool, "connection"):
        return 0
    fn = _resolve_hook(
        "materialize_due_subscriptions",
        materialize_due_subscriptions,
        _ORIG_MATERIALIZE_DUE_SUBSCRIPTIONS,
    )
    notes: list[CycleNote] = []
    with pool.connection() as connection:
        count = fn(
            connection,
            user_id=user_id,
            today=today,
            notes=notes,
            max_cycles_per_sub=max_cycles_per_sub,
        )
    store_cycle_notes(originals, notes, user_id=user_id)
    return count
