"""Demo recurring subscription definitions and idempotent database seeding."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid5

from psycopg import Connection

from ledger.auth import DEMO_USER_ID

from .schedule import _coerce_date

SEED_NAMESPACE = UUID("6b8a2f14-9c3d-4e5a-8b71-2026b0d9e701")

DEMO_SUBSCRIPTION_SEEDS: tuple[dict[str, Any], ...] = (
    {
        "slug": "netflix",
        "counterparty": "Netflix",
        "description": "Netflix Standard 4K monthly plan",
        "category": "entertainment",
        "direction": "expense",
        "amount": Decimal("17.99"),
        "currency": "USD",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 16,
        "billing_month": None,
        "status": "active",
        "start_on": date(2026, 2, 16),
        "last_charged_on": date(2026, 11, 16),
        "next_charge_on": date(2026, 12, 16),
        "paused_at": None,
        "cancelled_at": None,
        "notes": "Household 4K streaming subscription.",
    },
    {
        "slug": "adobe",
        "counterparty": "Adobe",
        "description": "Adobe Creative Cloud All Apps monthly license",
        "category": "software",
        "direction": "expense",
        "amount": Decimal("62.49"),
        "currency": "USD",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 19,
        "billing_month": None,
        "status": "active",
        "start_on": date(2026, 10, 19),
        "last_charged_on": date(2026, 11, 19),
        "next_charge_on": date(2026, 12, 19),
        "paused_at": None,
        "cancelled_at": None,
        "notes": "Creative Cloud All Apps seat for design production.",
    },
    {
        "slug": "hetzner",
        "counterparty": "Hetzner",
        "description": "Dedicated cloud VPS and automated backups",
        "category": "hosting",
        "direction": "expense",
        "amount": Decimal("34.90"),
        "currency": "EUR",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 27,
        "billing_month": None,
        "status": "active",
        "start_on": date(2026, 1, 27),
        "last_charged_on": date(2026, 11, 27),
        "next_charge_on": date(2026, 12, 27),
        "paused_at": None,
        "cancelled_at": None,
        "notes": "CX42 Cloud Server in Falkenstein with automated snapshots.",
    },
    {
        "slug": "apex-accounting",
        "counterparty": "Apex Accounting",
        "description": "Quarterly bookkeeping and VAT return filing",
        "category": "services",
        "direction": "expense",
        "amount": Decimal("195.00"),
        "currency": "GBP",
        "cadence_unit": "month",
        "cadence_interval": 3,
        "billing_day": 9,
        "billing_month": None,
        "status": "active",
        "start_on": date(2026, 6, 9),
        "last_charged_on": date(2026, 12, 9),
        "next_charge_on": date(2027, 3, 9),
        "paused_at": None,
        "cancelled_at": None,
        "notes": "Quarterly ledger reconciliation and tax filing.",
    },
    {
        "slug": "cloudflare",
        "counterparty": "Cloudflare",
        "description": "Annual domain registration and Cloudflare Pro DNS",
        "category": "hosting",
        "direction": "expense",
        "amount": Decimal("120.00"),
        "currency": "USD",
        "cadence_unit": "year",
        "cadence_interval": 1,
        "billing_day": 4,
        "billing_month": 10,
        "status": "active",
        "start_on": date(2025, 10, 4),
        "last_charged_on": date(2026, 10, 4),
        "next_charge_on": date(2027, 10, 4),
        "paused_at": None,
        "cancelled_at": None,
        "notes": "Annual domain renewal and Cloudflare Pro edge zone.",
    },
    {
        "slug": "fitclub-gym",
        "counterparty": "FitClub Gym",
        "description": "All-Access gym and pool membership",
        "category": "health",
        "direction": "expense",
        "amount": Decimal("55.00"),
        "currency": "GBP",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 21,
        "billing_month": None,
        "status": "paused",
        "start_on": date(2026, 5, 21),
        "last_charged_on": date(2026, 11, 21),
        "next_charge_on": date(2026, 12, 21),
        "paused_at": datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc),
        "cancelled_at": None,
        "notes": "Paused for winter travel; resume in January.",
    },
    {
        "slug": "oreilly",
        "counterparty": "O'Reilly",
        "description": "O'Reilly learning platform monthly membership",
        "category": "education",
        "direction": "expense",
        "amount": Decimal("49.00"),
        "currency": "GBP",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 14,
        "billing_month": None,
        "status": "cancelled",
        "start_on": date(2026, 2, 14),
        "last_charged_on": date(2026, 9, 14),
        "next_charge_on": date(2026, 10, 14),
        "paused_at": None,
        "cancelled_at": datetime(2026, 9, 25, 16, 30, tzinfo=timezone.utc),
        "notes": "Cancelled after finishing systems architecture track.",
    },
)


def seed_demo_subscriptions(
    connection: Connection,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> dict[str, int]:
    """Idempotently seed demo recurring subscriptions and backfill matching demo entries."""
    inserted = 0
    linked_entries = 0

    for spec in DEMO_SUBSCRIPTION_SEEDS:
        sub_id = uuid5(SEED_NAMESPACE, f"sub:{spec['slug']}")
        source_row = connection.execute(
            """
            SELECT id
            FROM documents
            WHERE user_id = %s
              AND status = 'approved'
              AND lower(COALESCE(draft ->> 'counterparty', '')) = lower(%s)
            ORDER BY created_at ASC
            LIMIT 1
            """,
            (user_id, spec["counterparty"]),
        ).fetchone()
        source_doc_id = (
            source_row["id"] if isinstance(source_row, dict) and source_row.get("id") else None
        )
        res = connection.execute(
            """
            INSERT INTO subscriptions (
                id, user_id, source_document_id, direction, status, counterparty, description,
                category, amount, currency, cadence_unit, cadence_interval, billing_day,
                billing_month, start_on, next_charge_on, last_charged_on, paused_at,
                cancelled_at, notes
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s
            )
            ON CONFLICT (id) DO NOTHING
            RETURNING id
            """,
            (
                sub_id,
                user_id,
                source_doc_id,
                spec["direction"],
                spec["status"],
                spec["counterparty"],
                spec["description"],
                spec["category"],
                spec["amount"],
                spec["currency"],
                spec["cadence_unit"],
                spec["cadence_interval"],
                spec["billing_day"],
                spec["billing_month"],
                spec["start_on"],
                spec["next_charge_on"],
                spec["last_charged_on"],
                spec["paused_at"],
                spec["cancelled_at"],
                spec["notes"],
            ),
        ).fetchone()
        if res is not None:
            inserted += 1

        # Backfill matching historical entries so Transactions' Recurring filter lights up
        # immediately without creating duplicates.
        candidate_entries = connection.execute(
            """
            SELECT id, COALESCE(paid_on, issued_on) AS period_date
            FROM entries
            WHERE user_id = %s
              AND subscription_id IS NULL
              AND lower(counterparty) = lower(%s)
            ORDER BY COALESCE(paid_on, issued_on) ASC, id ASC
            """,
            (user_id, spec["counterparty"]),
        ).fetchall()
        for entry_row in candidate_entries:
            period_date = _coerce_date(entry_row.get("period_date"))
            if period_date is None:
                continue
            conflict = connection.execute(
                """
                SELECT 1 AS exists_flag
                FROM entries
                WHERE subscription_id = %s AND billing_period_date = %s AND user_id = %s
                LIMIT 1
                """,
                (sub_id, period_date, user_id),
            ).fetchone()
            if isinstance(conflict, dict) and conflict.get("exists_flag"):
                continue
            connection.execute(
                """
                UPDATE entries
                SET subscription_id = %s,
                    billing_period_date = %s
                WHERE id = %s AND user_id = %s AND subscription_id IS NULL
                """,
                (sub_id, period_date, entry_row["id"], user_id),
            )
            linked_entries += 1

    return {"inserted_subscriptions": inserted, "linked_entries": linked_entries}
