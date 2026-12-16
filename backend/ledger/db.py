"""PostgreSQL operations for documents and the ledger."""

import logging
from calendar import monthrange
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger import migrations, search
from ledger.auth import DEMO_USER_ID
from ledger.cadence import format_cadence_label
from ledger.errors import Conflict
from ledger.fx import (
    RATES_TO_USD,
    minor_unit,
    quantize_money,
    rate_between,
    safe_rate_and_convert,
    to_usd,
)
from ledger.schemas import (
    MAX_STORED_MONEY,
    CategoryBudget,
    CategoryMainItem,
    CategorySubItem,
    CategoryTotal,
    ConfirmedEntry,
    Document,
    DraftValues,
    Entry,
    MonthlyTotal,
    Overview,
    OverviewJson,
    SourcePage,
    WorkspaceMeta,
    ledger_today,
    stored_money,
)

logger = logging.getLogger(__name__)

_NON_ENTRY_COLUMNS = frozenset(
    {
        "user_id",
        "cash",
        "unpaid",
        "income",
        "expenses",
        "open_income",
        "open_expenses",
        "sub_cadence_unit",
        "sub_cadence_interval",
        "sub_billing_day",
        "sub_billing_month",
    }
)


# Generated notes stand in for the original file of manual entries and billed cycles.
MANUAL_ENTRY_SOURCE = "Manual entry"
RECURRING_CHARGE_SOURCE = "Recurring subscription"

# The document vault and every document count show the same documents: uploads and manual
# entries. A billed cycle's note is reachable only through its entry.
_LISTED_DOCUMENT = f"COALESCE(source_label, '') <> '{RECURRING_CHARGE_SOURCE}'"

# Other approved documents that were merged into an entry carry its invoice key in their draft
# and have no entry of their own.
_MERGED_DOCUMENTS = """
    d.user_id = %(user_id)s
    AND d.id <> %(document_id)s
    AND d.status = 'approved'
    AND d.draft IS NOT NULL
    AND d.draft ->> 'direction' = %(direction)s
    AND d.draft ->> 'currency' = %(currency)s
    AND lower(COALESCE(d.draft ->> 'counterparty', '')) = lower(%(counterparty)s)
    AND lower(COALESCE(d.draft ->> 'reference', '')) = lower(%(reference)s)
    AND NOT EXISTS (
        SELECT 1 FROM entries e2 WHERE e2.document_id = d.id AND e2.user_id = d.user_id
    )
"""


class InvoiceConflict(Conflict):
    """A reviewed invoice would conflict with an existing entry."""


def setup(pool: ConnectionPool) -> None:
    """Bring the schema up to date and detect the installed pgvector features."""
    with pool.connection() as connection:
        lock(connection, "ledger:setup")
        migrations.migrate(connection)
        search.configure_vector_scan(connection)


def lock(connection: Connection, name: str) -> None:
    """Take a transaction-scoped advisory lock on ``name`` (case-insensitive)."""
    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(lower(%s), 0))", (name,))


def try_lock(connection: Connection, name: str) -> bool:
    """Take the advisory lock on ``name`` if it is free, without waiting."""
    row = connection.execute(
        "SELECT pg_try_advisory_xact_lock(hashtextextended(lower(%s), 0)) AS locked", (name,)
    ).fetchone()
    return bool(row and row["locked"])


def lock_invoice(
    connection: Connection,
    *,
    user_id: UUID,
    direction: str,
    currency: str,
    counterparty: str,
    reference: str | None,
) -> None:
    """Serialise writers of one invoice key; entries without a reference have no key."""
    if reference is not None:
        lock(connection, f"invoice:{user_id}:{direction}:{currency}:{counterparty}:{reference}")


def _entry_dict(row: dict, base_currency: str | None = None) -> dict:
    clean = {key: value for key, value in row.items() if key not in _NON_ENTRY_COLUMNS}
    source_currency = str(clean["currency"]).upper()
    target_currency = (base_currency or source_currency).upper()
    raw_amount = Decimal(str(clean["amount"]))
    base_amt, fx_r = safe_rate_and_convert(raw_amount, source_currency, target_currency)
    clean["base_amount"] = base_amt
    clean["base_currency"] = target_currency
    clean["fx_rate"] = fx_r
    sub_id = row.get("subscription_id")
    clean["subscription_id"] = sub_id
    clean["billing_period_date"] = row.get("billing_period_date")
    clean["is_recurring"] = bool(sub_id) or bool(row.get("is_recurring"))
    sub_unit = row.get("sub_cadence_unit")
    if sub_unit:
        sub_interval = int(row.get("sub_cadence_interval") or 1)
        sub_day = row.get("sub_billing_day")
        sub_month = row.get("sub_billing_month")
        clean["cadence_unit"] = sub_unit
        clean["cadence_interval"] = sub_interval
        clean["billing_day"] = sub_day
        clean["billing_month"] = sub_month
        clean["cadence_label"] = format_cadence_label(sub_unit, sub_interval, sub_day, sub_month)
    else:
        clean.setdefault("cadence_label", row.get("cadence_label"))
    return clean


def has_original(connection: Connection, digest: str, *, user_id: UUID) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE user_id = %s AND sha256 = %s AND status <> 'rejected'",
            (user_id, digest),
        ).fetchone()
        is not None
    )


def has_document_digest(connection: Connection, digest: str, *, user_id: UUID) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE user_id = %s AND sha256 = %s",
            (user_id, digest),
        ).fetchone()
        is not None
    )


def has_any_document_digest(connection: Connection, digest: str) -> bool:
    # Deliberately unscoped: legacy originals were stored under a shared, digest-only key,
    # which may only be purged once no user's document references that digest.
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE sha256 = %s LIMIT 1",
            (digest,),
        ).fetchone()
        is not None
    )


def delete_rejected_originals(
    connection: Connection, digest: str, *, user_id: UUID
) -> list[UUID]:
    rows = connection.execute(
        """
        SELECT id FROM documents
        WHERE user_id = %s AND sha256 = %s AND status = 'rejected'
        FOR UPDATE
        """,
        (user_id, digest),
    ).fetchall()
    deleted_ids = [row["id"] for row in rows]
    if not deleted_ids:
        return []
    connection.execute(
        "DELETE FROM chunks WHERE document_id = ANY(%s) AND user_id = %s",
        (deleted_ids, user_id),
    )
    connection.execute(
        "DELETE FROM documents WHERE id = ANY(%s) AND user_id = %s",
        (deleted_ids, user_id),
    )
    return deleted_ids


def pending_documents(connection: Connection) -> list[dict]:
    """Return the id and draft of every user's pending documents."""
    return connection.execute(
        "SELECT id, draft FROM documents WHERE status = 'pending' ORDER BY created_at, id"
    ).fetchall()


def list_documents(connection: Connection, *, user_id: UUID) -> list[Document]:
    rows = connection.execute(
        f"""
        SELECT * FROM documents
        WHERE user_id = %s AND {_LISTED_DOCUMENT}
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()
    return [document_from_row(row) for row in rows]


def count_documents(connection: Connection, *, user_id: UUID) -> int:
    """Count the documents ``list_documents`` returns."""
    row = connection.execute(
        f"SELECT count(*) AS count FROM documents WHERE user_id = %s AND {_LISTED_DOCUMENT}",
        (user_id,),
    ).fetchone()
    return int(row["count"])


def find_document(
    connection: Connection,
    document_id: UUID,
    *,
    for_update: bool = False,
    user_id: UUID,
) -> dict | None:
    query = "SELECT * FROM documents WHERE id = %s AND user_id = %s"
    if for_update:
        query += " FOR UPDATE"
    return connection.execute(query, (document_id, user_id)).fetchone()


def document_from_row(row: dict) -> Document:
    source = None
    if row["source_label"] is not None:
        source = SourcePage(label=row["source_label"], text=row["source_text"])
    return Document(
        id=row["id"],
        filename=row["filename"],
        status=row["status"],
        created_at=row["created_at"],
        draft=row["draft"],
        source=source,
    )


def insert_document(
    connection: Connection,
    document_id: UUID,
    filename: str,
    media_type: str,
    digest: str,
    draft: DraftValues | ConfirmedEntry,
    source: SourcePage,
    *,
    user_id: UUID,
    status: str = "pending",
) -> Document:
    row = connection.execute(
        """
        INSERT INTO documents (
            id, user_id, filename, media_type, sha256, status, draft, source_label, source_text
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            document_id,
            user_id,
            filename,
            media_type,
            digest,
            status,
            Jsonb(draft.model_dump(mode="json")),
            source.label,
            source.text,
        ),
    ).fetchone()
    return document_from_row(row)


def insert_entry(
    connection: Connection,
    entry_id: UUID,
    document_id: UUID,
    entry: ConfirmedEntry,
    *,
    user_id: UUID,
    subscription_id: UUID | None = None,
    billing_period_date: date | None = None,
) -> dict:
    """Insert ``entry`` for ``document_id``; a taken invoice reference raises UniqueViolation."""
    return connection.execute(
        """
        INSERT INTO entries (
            id, user_id, document_id, subscription_id, billing_period_date, direction, status,
            counterparty, reference, description, category, amount, currency, issued_on,
            paid_on, evidence
        )
        VALUES (
            %(id)s, %(user_id)s, %(document_id)s, %(subscription_id)s, %(billing_period_date)s,
            %(direction)s, %(status)s, %(counterparty)s, %(reference)s, %(description)s,
            %(category)s, %(amount)s, %(currency)s, %(issued_on)s, %(paid_on)s, %(evidence)s
        )
        RETURNING *
        """,
        {
            "id": entry_id,
            "user_id": user_id,
            "document_id": document_id,
            "subscription_id": subscription_id,
            "billing_period_date": billing_period_date,
            **entry.model_dump(),
        },
    ).fetchone()


def record_review(
    connection: Connection,
    document_id: UUID,
    decision: str,
    entry: ConfirmedEntry | None,
    *,
    user_id: UUID,
) -> Document:
    """Mark a document approved or rejected, keeping the reviewed values as its draft."""
    row = connection.execute(
        """
        UPDATE documents
        SET status = %s, draft = COALESCE(%s, draft)
        WHERE id = %s AND user_id = %s
        RETURNING *
        """,
        (
            "approved" if decision == "approve" else "rejected",
            Jsonb(entry.model_dump(mode="json")) if entry else None,
            document_id,
            user_id,
        ),
    ).fetchone()
    return document_from_row(row)


def save_entry(
    connection: Connection, document_id: UUID, entry: ConfirmedEntry, *, user_id: UUID
) -> UUID:
    """Record an approved document's entry, merging it into an entry with its invoice key."""
    rate_between(entry.currency, "USD")
    lock_invoice(
        connection,
        user_id=user_id,
        direction=entry.direction,
        currency=entry.currency,
        counterparty=entry.counterparty,
        reference=entry.reference,
    )
    if entry.reference is not None:
        existing = connection.execute(
            """
            SELECT id, amount, status, issued_on, paid_on FROM entries
            WHERE user_id = %(user_id)s
              AND direction = %(direction)s AND currency = %(currency)s
              AND lower(counterparty) = lower(%(counterparty)s)
              AND lower(reference) = lower(%(reference)s)
            FOR UPDATE
            """,
            {"user_id": user_id, **entry.model_dump()},
        ).fetchone()
        if existing is not None:
            _merge_invoice(connection, existing, entry, user_id=user_id)
            return existing["id"]

    entry_id = uuid4()
    try:
        insert_entry(connection, entry_id, document_id, entry, user_id=user_id)
    except UniqueViolation as exc:
        raise InvoiceConflict("An entry already uses this invoice reference.") from exc
    return entry_id


def _merge_invoice(
    connection: Connection, existing: dict, entry: ConfirmedEntry, *, user_id: UUID
) -> None:
    if existing["amount"] != entry.amount:
        raise InvoiceConflict("An entry uses this invoice reference with a different amount.")
    if entry.status == "paid":
        if existing["status"] == "paid" and existing["paid_on"] != entry.paid_on:
            raise InvoiceConflict(
                "An entry uses this invoice reference with a different payment date."
            )
        if existing["status"] == "open":
            connection.execute(
                """
                UPDATE entries
                SET status = 'paid', paid_on = %s, issued_on = LEAST(issued_on, %s)
                WHERE id = %s AND user_id = %s
                """,
                (entry.paid_on, entry.issued_on, existing["id"], user_id),
            )
    elif entry.issued_on < existing["issued_on"]:
        connection.execute(
            "UPDATE entries SET issued_on = LEAST(issued_on, %s) WHERE id = %s AND user_id = %s",
            (entry.issued_on, existing["id"], user_id),
        )


def format_range_label(start: date, end: date) -> str:
    end_last_day = monthrange(end.year, end.month)[1]
    if start.day == 1 and end.day == end_last_day:
        if start.year == end.year and start.month == end.month:
            return start.strftime("%B %Y")
        return f"{start.strftime('%b %Y')} – {end.strftime('%b %Y')}"
    if start == end:
        return start.strftime("%b %d, %Y")
    if start.year == end.year:
        return f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}"
    return f"{start.strftime('%b %d, %Y')} – {end.strftime('%b %d, %Y')}"


_ENTRY_FILTERS = """
    e.user_id = %(user_id)s
    AND (%(category)s::text IS NULL OR lower(e.category) = lower(%(category)s))
    AND (%(categories)s::text[] IS NULL OR lower(e.category) = ANY (%(categories)s::text[]))
    AND (%(vendor)s::text IS NULL OR strpos(lower(e.counterparty), lower(%(vendor)s)) > 0)
"""

# Each entry is converted and rounded to the base currency's minor unit before summing, exactly
# like ``fx.convert_amount`` does for the entry list, so totals equal the sum of listed rows.
# The numeric(40, 20) cast keeps the division precise enough to round half-cents identically.
_SCOPED_ENTRIES = f"""
WITH fx (code, usd) AS (
    SELECT * FROM unnest(%(fx_codes)s::text[], %(fx_usd)s::numeric[])
),
scoped AS (
    SELECT e.*,
           COALESCE(
               round(
                   (e.amount * fx.usd)::numeric(40, 20) / %(target_usd)s::numeric,
                   %(target_scale)s::int
               ),
               0
           ) AS base_amount
    FROM entries e
    LEFT JOIN fx ON fx.code = upper(e.currency)
    WHERE {_ENTRY_FILTERS}
)"""

_TOTAL_COLUMNS = """
    COALESCE(sum(base_amount) FILTER (WHERE settled AND direction = 'income'), 0) AS income,
    COALESCE(sum(base_amount) FILTER (WHERE settled AND direction = 'expense'), 0) AS expenses,
    COALESCE(sum(base_amount) FILTER (WHERE outstanding AND direction = 'income'), 0)
        AS open_income,
    COALESCE(sum(base_amount) FILTER (WHERE outstanding AND direction = 'expense'), 0)
        AS open_expenses,
    count(*) AS count
"""

# Categories group case-insensitively and sort bytewise, so the breakdown order does not
# depend on the database locale.
_RANGE_TOTALS = f"""
{_SCOPED_ENTRIES},
flagged AS (
    SELECT lower(category) COLLATE "C" AS category, direction, base_amount,
           COALESCE(paid_on BETWEEN %(start)s AND %(end)s, false) AS settled,
           issued_on <= %(end)s AND (paid_on IS NULL OR paid_on > %(end)s) AS outstanding
    FROM scoped
)
SELECT category, GROUPING(category) = 1 AS is_total, {_TOTAL_COLUMNS}
FROM flagged
WHERE settled OR outstanding
GROUP BY GROUPING SETS ((category), ())
ORDER BY is_total, category
"""

_ALL_TIME_TOTALS = f"""
{_SCOPED_ENTRIES},
flagged AS (
    SELECT lower(category) COLLATE "C" AS category, direction, base_amount,
           status = 'paid' AS settled,
           status = 'open' AS outstanding,
           COALESCE(paid_on, issued_on) AS effective_on,
           date_trunc('month', COALESCE(paid_on, issued_on))::date AS month_start
    FROM scoped
)
SELECT month_start, category,
       GROUPING(month_start) = 0 AS by_month,
       GROUPING(category) = 0 AS by_category,
       min(effective_on) AS first_on,
       max(effective_on) AS last_on,
       {_TOTAL_COLUMNS}
FROM flagged
GROUP BY GROUPING SETS ((month_start), (category), ())
ORDER BY month_start, category
"""

_RANGE_ENTRIES = f"""
WITH monthly AS (
    SELECT e.*,
           s.cadence_unit AS sub_cadence_unit,
           s.cadence_interval AS sub_cadence_interval,
           s.billing_day AS sub_billing_day,
           s.billing_month AS sub_billing_month,
           e.paid_on BETWEEN %(start)s AND %(end)s AS cash,
           e.issued_on <= %(end)s AND (e.paid_on IS NULL OR e.paid_on > %(end)s) AS unpaid
    FROM entries e
    LEFT JOIN subscriptions s ON s.id = e.subscription_id AND s.user_id = e.user_id
    WHERE {_ENTRY_FILTERS}
)
SELECT *
FROM monthly
WHERE cash OR unpaid
ORDER BY COALESCE(paid_on, issued_on) DESC, id DESC
"""

_ALL_TIME_ENTRIES = f"""
WITH joined AS (
    SELECT e.*,
           s.cadence_unit AS sub_cadence_unit,
           s.cadence_interval AS sub_cadence_interval,
           s.billing_day AS sub_billing_day,
           s.billing_month AS sub_billing_month
    FROM entries e
    LEFT JOIN subscriptions s ON s.id = e.subscription_id AND s.user_id = e.user_id
    WHERE {_ENTRY_FILTERS}
)
SELECT *
FROM joined
ORDER BY COALESCE(paid_on, issued_on) DESC, id DESC
"""

_MONEY_TOTALS = ("income", "expenses", "open_income", "open_expenses")


def _summary_params(
    *,
    user_id: UUID,
    currency: str,
    category: str | None,
    categories: Sequence[str] | None,
    vendor: str | None,
) -> dict:
    if isinstance(categories, str):
        # A lone string is a Sequence[str] too, and would filter on its characters.
        raise TypeError("Pass categories as a list of category names, not a string.")
    cleaned_categories = [item.strip().lower() for item in categories or () if item.strip()]
    cleaned_vendor = vendor.strip() if vendor else ""
    return {
        "user_id": user_id,
        "category": category,
        "categories": cleaned_categories or None,
        "vendor": cleaned_vendor or None,
        "fx_codes": list(RATES_TO_USD),
        "fx_usd": list(RATES_TO_USD.values()),
        "target_usd": to_usd(currency),
        "target_scale": minor_unit(currency),
    }


def _read_snapshot(connection: Connection) -> None:
    # Totals and the entry list come from separate statements; one snapshot keeps them equal.
    connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")


def _money(row: dict | None, currency: str) -> dict[str, Decimal]:
    return {
        key: quantize_money(Decimal(row[key]) if row else Decimal(0), currency)
        for key in _MONEY_TOTALS
    }


def _category_total(row: dict, currency: str) -> CategoryTotal:
    return CategoryTotal(category=row["category"], count=row["count"], **_money(row, currency))


def summarize_range(
    pool: ConnectionPool,
    start: date,
    end: date,
    *,
    month: str | None = None,
    range_label: str | None = None,
    category: str | None = None,
    currency: str = "USD",
    user_id: UUID,
    vendor: str | None = None,
    categories: Sequence[str] | None = None,
) -> OverviewJson:
    """Summarize cash moved and balances still open for ``start``..``end``.

    ``vendor`` keeps entries whose counterparty contains it (case-insensitive) and
    ``categories`` keeps entries in any of the listed categories. Every total, including the
    per-category ``category_breakdown``, is computed by PostgreSQL in the base currency.
    """
    if start > end:
        raise ValueError("start_date must be on or before end_date.")
    target_currency = currency.strip().upper()
    params = {
        **_summary_params(
            user_id=user_id,
            currency=target_currency,
            category=category,
            categories=categories,
            vendor=vendor,
        ),
        "start": start,
        "end": end,
    }
    with pool.connection() as connection:
        _read_snapshot(connection)
        total_rows = connection.execute(_RANGE_TOTALS, params).fetchall()
        rows = connection.execute(_RANGE_ENTRIES, params).fetchall()

    grand_total = next((row for row in total_rows if row["is_total"]), None)
    overview = Overview(
        month=month or end.strftime("%Y-%m"),
        start_date=start,
        end_date=end,
        range_label=range_label or format_range_label(start, end),
        currency=target_currency,
        **_money(grand_total, target_currency),
        entries=[_entry_dict(row, base_currency=target_currency) for row in rows],
        category_breakdown=[
            _category_total(row, target_currency) for row in total_rows if not row["is_total"]
        ],
    )
    return cast(OverviewJson, overview.model_dump(mode="json"))


def summarize(
    pool: ConnectionPool,
    month: str,
    category: str | None = None,
    currency: str = "USD",
    *,
    user_id: UUID,
    vendor: str | None = None,
    categories: Sequence[str] | None = None,
) -> OverviewJson:
    start = date.fromisoformat(f"{month}-01")
    end = start.replace(day=monthrange(start.year, start.month)[1])
    return summarize_range(
        pool,
        start,
        end,
        month=month,
        category=category,
        currency=currency,
        user_id=user_id,
        vendor=vendor,
        categories=categories,
    )


def summarize_all_time(
    pool: ConnectionPool,
    *,
    category: str | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
    vendor: str | None = None,
    categories: Sequence[str] | None = None,
) -> OverviewJson:
    """Summarize every entry in scope with SQL-computed monthly and per-category totals.

    Takes the same ``vendor`` and ``categories`` filters as ``summarize_range``.
    """
    target_currency = currency.strip().upper()
    params = _summary_params(
        user_id=user_id,
        currency=target_currency,
        category=category,
        categories=categories,
        vendor=vendor,
    )
    with pool.connection() as connection:
        _read_snapshot(connection)
        total_rows = connection.execute(_ALL_TIME_TOTALS, params).fetchall()
        rows = connection.execute(_ALL_TIME_ENTRIES, params).fetchall()

    monthly_breakdown = [
        _monthly_total(row, target_currency) for row in total_rows if row["by_month"]
    ]
    grand_total = next(
        (row for row in total_rows if not row["by_month"] and not row["by_category"]), None
    )
    if monthly_breakdown and grand_total is not None:
        start, end = grand_total["first_on"], grand_total["last_on"]
        label = _all_time_label(monthly_breakdown)
    else:
        start = end = ledger_today()
        label = "All time"

    overview = Overview(
        month=end.strftime("%Y-%m"),
        start_date=start,
        end_date=end,
        range_label=label,
        currency=target_currency,
        **_money(grand_total, target_currency),
        entries=[_entry_dict(row, base_currency=target_currency) for row in rows],
        monthly_breakdown=monthly_breakdown,
        category_breakdown=[
            _category_total(row, target_currency) for row in total_rows if row["by_category"]
        ],
        all_time=True,
    )
    return cast(OverviewJson, overview.model_dump(mode="json"))


def _monthly_total(row: dict, currency: str) -> MonthlyTotal:
    month_start: date = row["month_start"]
    return MonthlyTotal(
        month=month_start.strftime("%Y-%m"),
        label=month_start.strftime("%B %Y"),
        count=row["count"],
        **_money(row, currency),
    )


def _all_time_label(monthly_breakdown: list[MonthlyTotal]) -> str:
    if len(monthly_breakdown) == 1:
        return monthly_breakdown[0].label
    first = date.fromisoformat(f"{monthly_breakdown[0].month}-01")
    last = date.fromisoformat(f"{monthly_breakdown[-1].month}-01")
    return f"All time ({first.strftime('%b %Y')} to {last.strftime('%b %Y')})"


def workspace_meta(
    pool: ConnectionPool,
    *,
    currency: str,
    provider: str,
    model: str,
    cerebras_tokens_used: int | None = None,
    cerebras_token_limit: int | None = None,
    user_id: UUID,
) -> dict:
    with pool.connection() as connection:
        month_rows = connection.execute(
            """
            SELECT DISTINCT to_char(COALESCE(paid_on, issued_on), 'YYYY-MM') AS month
            FROM entries
            WHERE user_id = %s
            ORDER BY month DESC
            """,
            (user_id,),
        ).fetchall()
        counts = connection.execute(
            f"""
            SELECT
                (SELECT count(*) FROM entries WHERE user_id = %(user_id)s) AS total_entries,
                (
                    SELECT count(*) FROM documents
                    WHERE user_id = %(user_id)s AND {_LISTED_DOCUMENT}
                ) AS total_documents
            """,
            {"user_id": user_id},
        ).fetchone()
    return WorkspaceMeta(
        currency=currency,
        provider=provider,
        model=model,
        recorded_months=[row["month"] for row in month_rows],
        total_entries=counts["total_entries"],
        total_documents=counts["total_documents"],
        cerebras_tokens_used=cerebras_tokens_used,
        cerebras_token_limit=cerebras_token_limit,
    ).model_dump(mode="json")


def entry_with_cadence(
    row: dict, cadence: dict | None, *, base_currency: str | None
) -> dict:
    """Serialise an entry row, labelling it with the cadence of the subscription it pays."""
    enriched = dict(row)
    if cadence is not None:
        enriched.update({f"sub_{key}": value for key, value in cadence.items()})
    return Entry.model_validate(_entry_dict(enriched, base_currency=base_currency)).model_dump(
        mode="json"
    )


def _subscription_cadence(
    connection: Connection, subscription_id: UUID | None, *, user_id: UUID
) -> dict | None:
    if subscription_id is None:
        return None
    return connection.execute(
        """
        SELECT cadence_unit, cadence_interval, billing_day, billing_month
        FROM subscriptions
        WHERE id = %s AND user_id = %s
        """,
        (subscription_id, user_id),
    ).fetchone()


def update_entry(
    connection: Connection,
    entry_id: UUID,
    entry: ConfirmedEntry,
    *,
    user_id: UUID,
    base_currency: str | None = None,
) -> dict | None:
    """Replace an entry's values and keep its document and merged documents in step."""
    rate_between(entry.currency, base_currency or "USD")
    existing = connection.execute(
        """
        SELECT id, document_id, direction, currency, counterparty, reference, subscription_id
        FROM entries
        WHERE id = %s AND user_id = %s
        FOR UPDATE
        """,
        (entry_id, user_id),
    ).fetchone()
    if existing is None:
        return None
    lock_invoice(
        connection,
        user_id=user_id,
        direction=entry.direction,
        currency=entry.currency,
        counterparty=entry.counterparty,
        reference=entry.reference,
    )
    try:
        row = connection.execute(
            """
            UPDATE entries
            SET direction = %(direction)s,
                status = %(status)s,
                counterparty = %(counterparty)s,
                reference = %(reference)s,
                description = %(description)s,
                category = %(category)s,
                amount = %(amount)s,
                currency = %(currency)s,
                issued_on = %(issued_on)s,
                paid_on = %(paid_on)s,
                evidence = %(evidence)s
            WHERE id = %(id)s AND user_id = %(user_id)s
            RETURNING *
            """,
            {"id": entry_id, "user_id": user_id, **entry.model_dump()},
        ).fetchone()
    except UniqueViolation as exc:
        raise InvoiceConflict("Another entry already uses this invoice reference.") from exc

    cadence = _subscription_cadence(connection, row["subscription_id"], user_id=user_id)
    saved = entry
    if cadence is not None:
        saved = entry.model_copy(update={"is_recurring": True, **cadence})
    connection.execute(
        "UPDATE documents SET draft = %s WHERE id = %s AND user_id = %s",
        (Jsonb(saved.model_dump(mode="json")), existing["document_id"], user_id),
    )
    _rekey_merged_documents(connection, existing, entry, user_id=user_id)
    return entry_with_cadence(row, cadence, base_currency=base_currency)


def _invoice_key(values: dict) -> tuple:
    return (
        values["direction"],
        values["currency"],
        str(values["counterparty"] or "").lower(),
        str(values["reference"] or "").lower(),
    )


def _rekey_merged_documents(
    connection: Connection, existing: dict, entry: ConfirmedEntry, *, user_id: UUID
) -> None:
    """Move documents merged into an entry onto its new invoice key, so they stay merged."""
    if existing["reference"] is None or _invoice_key(existing) == _invoice_key(entry.model_dump()):
        return
    new_key = {
        "direction": entry.direction,
        "currency": entry.currency,
        "counterparty": entry.counterparty,
        "reference": entry.reference,
    }
    connection.execute(
        f"UPDATE documents d SET draft = d.draft || %(new_key)s WHERE {_MERGED_DOCUMENTS}",
        {
            "new_key": Jsonb(new_key),
            "user_id": user_id,
            "document_id": existing["document_id"],
            **{key: existing[key] for key in new_key},
        },
    )


def is_manual_document(row: dict | None) -> bool:
    """Whether a document is a generated note rather than an uploaded file."""
    if not row:
        return False
    filename = str(row.get("filename") or "")
    return (
        row.get("media_type") == "text/plain" and filename.startswith(("manual-", "sub-"))
    ) or row.get("source_label") in (MANUAL_ENTRY_SOURCE, RECURRING_CHARGE_SOURCE)


def update_document_source(
    connection: Connection,
    document_id: UUID,
    *,
    source_text: str,
    digest: str,
    user_id: UUID,
) -> None:
    connection.execute(
        """
        UPDATE documents
        SET source_text = %s, sha256 = %s
        WHERE id = %s AND user_id = %s
        """,
        (source_text, digest, document_id, user_id),
    )


def delete_entry(
    connection: Connection,
    entry_id: UUID,
    *,
    user_id: UUID,
    reverted_documents: list[dict] | None = None,
    purged_digests: list[str] | None = None,
) -> bool:
    """Delete an entry; its uploaded documents go back to pending review, notes are deleted.

    Documents put back to pending are appended to ``reverted_documents`` so the caller can
    restart their review threads in the same transaction. Digests no other document of the
    user references are appended to ``purged_digests``.
    """
    row = connection.execute(
        """
        SELECT e.id, e.document_id, e.direction, e.currency, e.counterparty, e.reference,
               d.filename, d.media_type, d.source_label, d.draft, d.sha256
        FROM entries e
        JOIN documents d ON d.id = e.document_id
        WHERE e.id = %s AND e.user_id = %s
        FOR UPDATE
        """,
        (entry_id, user_id),
    ).fetchone()
    if row is None:
        return False
    reverted = reverted_documents if reverted_documents is not None else []
    connection.execute("DELETE FROM entries WHERE id = %s AND user_id = %s", (entry_id, user_id))
    if is_manual_document(row):
        connection.execute(
            "DELETE FROM documents WHERE id = %s AND user_id = %s",
            (row["document_id"], user_id),
        )
        digest = row["sha256"]
        if purged_digests is not None and not has_document_digest(
            connection, digest, user_id=user_id
        ):
            purged_digests.append(digest)
    else:
        connection.execute(
            "UPDATE documents SET status = 'pending' WHERE id = %s AND user_id = %s",
            (row["document_id"], user_id),
        )
        reverted.append({"id": row["document_id"], "draft": row["draft"]})

    if row["reference"] is not None:
        reverted.extend(
            connection.execute(
                f"""
                UPDATE documents d SET status = 'pending'
                WHERE {_MERGED_DOCUMENTS}
                RETURNING d.id, d.draft
                """,
                {**row, "user_id": user_id},
            ).fetchall()
        )
    return True


def list_budgets(connection: Connection, *, currency: str = "USD", user_id: UUID) -> list[dict]:
    """Return the user's monthly limits in the base ``currency``, at its minor unit.

    A limit saved under another base currency can round to zero or past the largest storable
    amount in this one. Such a limit cannot be shown or saved again, so it is left out.
    """
    rows = connection.execute(
        "SELECT category, monthly_limit FROM category_budgets WHERE user_id = %s ORDER BY category ASC",
        (user_id,),
    ).fetchall()
    budgets = []
    for row in rows:
        limit = quantize_money(Decimal(row["monthly_limit"]), currency)
        if 0 < limit <= MAX_STORED_MONEY:
            budget = CategoryBudget(category=row["category"], monthly_limit=limit)
            budgets.append(budget.model_dump(mode="json"))
        else:
            logger.warning(
                "Hiding the %s budget of user %s: %s rounds to %s in %s.",
                row["category"],
                user_id,
                row["monthly_limit"],
                limit,
                currency,
            )
    return budgets


def replace_budgets(
    connection: Connection,
    budgets: list[CategoryBudget],
    *,
    currency: str = "USD",
    user_id: UUID,
) -> list[dict]:
    """Replace the user's monthly limits, which are in the base ``currency``."""
    deduped: dict[str, Decimal] = {}
    for item in budgets:
        key = item.category.strip().lower()
        if key:
            deduped[key] = stored_money(item.monthly_limit, currency)
    ordered = sorted(deduped.items())

    lock(connection, f"ledger:budgets:{user_id}")
    if not ordered:
        connection.execute("DELETE FROM category_budgets WHERE user_id = %s", (user_id,))
        return []

    categories = [category for category, _ in ordered]
    connection.execute(
        "DELETE FROM category_budgets WHERE user_id = %s AND NOT (category = ANY(%s))",
        (user_id, categories),
    )
    for category, limit in ordered:
        connection.execute(
            """
            INSERT INTO category_budgets (user_id, category, monthly_limit, updated_at)
            VALUES (%s, %s, %s, now())
            ON CONFLICT (user_id, category) DO UPDATE
            SET monthly_limit = EXCLUDED.monthly_limit,
                updated_at = now()
            """,
            (user_id, category, limit),
        )
    return [
        CategoryBudget(category=category, monthly_limit=limit).model_dump(mode="json")
        for category, limit in ordered
    ]


def _normalize_categories(categories: list[CategoryMainItem]) -> list[dict]:
    deduped_main: dict[str, CategoryMainItem] = {}
    for item in categories:
        main_id = item.id.strip().lower()
        if not main_id:
            continue
        deduped_subs: dict[str, CategorySubItem] = {}
        for sub in item.subcategories:
            sub_id = sub.id.strip().lower()
            if not sub_id:
                continue
            deduped_subs[sub_id] = sub.model_copy(update={"id": sub_id})
        deduped_main[main_id] = item.model_copy(
            update={"id": main_id, "subcategories": list(deduped_subs.values())}
        )
    return [entry.model_dump(mode="json") for entry in deduped_main.values()]


def get_user_categories(connection: Connection, *, user_id: UUID) -> tuple[list[dict], bool]:
    row = connection.execute(
        "SELECT taxonomy FROM user_categories WHERE user_id = %s",
        (user_id,),
    ).fetchone()
    if row is None:
        return [], False
    raw = row.get("taxonomy")
    if not isinstance(raw, list) or not raw:
        return [], False
    items = [CategoryMainItem.model_validate(item).model_dump(mode="json") for item in raw]
    return items, True


def save_user_categories(
    connection: Connection,
    categories: list[CategoryMainItem],
    *,
    user_id: UUID,
) -> list[dict]:
    serialized = _normalize_categories(categories)
    if not serialized:
        raise ValueError("Provide at least one category.")
    lock(connection, f"ledger:categories:{user_id}")
    connection.execute(
        """
        INSERT INTO user_categories (user_id, taxonomy, updated_at)
        VALUES (%s, %s, now())
        ON CONFLICT (user_id) DO UPDATE
        SET taxonomy = EXCLUDED.taxonomy,
            updated_at = now()
        """,
        (user_id, Jsonb(serialized)),
    )
    return serialized


def delete_user_categories(connection: Connection, *, user_id: UUID) -> None:
    lock(connection, f"ledger:categories:{user_id}")
    connection.execute("DELETE FROM user_categories WHERE user_id = %s", (user_id,))
