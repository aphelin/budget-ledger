"""PostgreSQL operations for documents and the ledger."""

from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ledger.auth import DEMO_USER_ID
from ledger.fx import rate_between, safe_rate_and_convert
from ledger.schemas import (
    CategoryBudget,
    CategoryMainItem,
    CategorySubItem,
    Document,
    DraftValues,
    Entry,
    MonthlyTotal,
    Overview,
    SourcePage,
    WorkspaceMeta,
)
from ledger.subscriptions import (
    format_cadence_label,
    link_or_create_subscription_from_review,
)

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


class InvoiceConflict(ValueError):
    """A reviewed invoice would conflict with an existing entry."""


def setup(pool: ConnectionPool) -> None:
    with pool.connection() as connection:
        lock(connection, "ledger:setup")
        connection.execute(Path(__file__).with_name("schema.sql").read_text(), prepare=False)


def lock(connection: Connection, name: str) -> None:
    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(lower(%s), 0))", (name,))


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


def has_original(
    connection: Connection, digest: str, *, user_id: UUID = DEMO_USER_ID
) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE user_id = %s AND sha256 = %s AND status <> 'rejected'",
            (user_id, digest),
        ).fetchone()
        is not None
    )


def has_document_digest(
    connection: Connection, digest: str, *, user_id: UUID = DEMO_USER_ID
) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE user_id = %s AND sha256 = %s",
            (user_id, digest),
        ).fetchone()
        is not None
    )


def has_any_document_digest(connection: Connection, digest: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM documents WHERE sha256 = %s LIMIT 1",
            (digest,),
        ).fetchone()
        is not None
    )


def delete_rejected_originals(
    connection: Connection, digest: str, *, user_id: UUID = DEMO_USER_ID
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
        "DELETE FROM chunks WHERE document_id = ANY(%s)",
        (deleted_ids,),
    )
    connection.execute(
        "DELETE FROM documents WHERE id = ANY(%s) AND user_id = %s",
        (deleted_ids, user_id),
    )
    return deleted_ids


def list_documents(connection: Connection, *, user_id: UUID = DEMO_USER_ID) -> list[Document]:
    rows = connection.execute(
        """
        SELECT * FROM documents
        WHERE user_id = %s
          AND COALESCE(source_label, '') <> 'Recurring subscription'
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()
    return [document_from_row(row) for row in rows]


def find_document(
    connection: Connection,
    document_id: UUID,
    *,
    for_update: bool = False,
    user_id: UUID = DEMO_USER_ID,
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
    draft: DraftValues,
    source: SourcePage,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> Document:
    row = connection.execute(
        """
        INSERT INTO documents (
            id, user_id, filename, media_type, sha256, draft, source_label, source_text
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING *
        """,
        (
            document_id,
            user_id,
            filename,
            media_type,
            digest,
            Jsonb(draft.model_dump(mode="json")),
            source.label,
            source.text,
        ),
    ).fetchone()
    return document_from_row(row)


def apply_review(
    connection: Connection,
    document_id: UUID,
    decision: str,
    draft: DraftValues | None,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> Document:
    status = "approved" if decision == "approve" else "rejected"
    if draft is not None:
        entry_id = _save_entry(connection, document_id, draft, user_id=user_id)
        if draft.is_recurring:
            link_or_create_subscription_from_review(
                connection,
                document_id=document_id,
                entry_id=entry_id,
                draft=draft,
                user_id=user_id,
            )
    row = connection.execute(
        """
        UPDATE documents
        SET status = %s, draft = COALESCE(%s, draft)
        WHERE id = %s AND user_id = %s
        RETURNING *
        """,
        (status, Jsonb(draft.model_dump(mode="json")) if draft else None, document_id, user_id),
    ).fetchone()
    return document_from_row(row)


def _save_entry(
    connection: Connection,
    document_id: UUID,
    entry: DraftValues,
    *,
    user_id: UUID = DEMO_USER_ID,
) -> UUID:
    assert entry.currency is not None
    rate_between(entry.currency, "USD")
    if entry.reference is not None:
        key = (
            f"invoice:{user_id}:{entry.direction}:{entry.currency}:"
            f"{entry.counterparty}:{entry.reference}"
        )
        lock(connection, key)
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
            _merge_invoice(connection, existing, entry)
            return existing["id"]

    entry_id = uuid4()
    try:
        connection.execute(
            """
            INSERT INTO entries (id, user_id, document_id, direction, status, counterparty, reference,
                                 description, category, amount, currency, issued_on, paid_on, evidence)
            VALUES (%(id)s, %(user_id)s, %(document_id)s, %(direction)s, %(status)s, %(counterparty)s,
                    %(reference)s, %(description)s, %(category)s, %(amount)s, %(currency)s,
                    %(issued_on)s, %(paid_on)s, %(evidence)s)
            """,
            {"id": entry_id, "user_id": user_id, "document_id": document_id, **entry.model_dump()},
        )
    except UniqueViolation as exc:
        raise InvoiceConflict("An entry already uses this invoice reference.") from exc
    return entry_id


def _merge_invoice(connection: Connection, existing: dict, entry: DraftValues) -> None:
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
                WHERE id = %s
                """,
                (entry.paid_on, entry.issued_on, existing["id"]),
            )
    elif entry.issued_on < existing["issued_on"]:
        connection.execute(
            "UPDATE entries SET issued_on = LEAST(issued_on, %s) WHERE id = %s",
            (entry.issued_on, existing["id"]),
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


def summarize_range(
    pool: ConnectionPool,
    start: date,
    end: date,
    *,
    month: str | None = None,
    range_label: str | None = None,
    category: str | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict:
    if start > end:
        raise ValueError("start_date must be on or before end_date.")
    target_currency = currency.strip().upper()
    with pool.connection() as connection:
        rows = connection.execute(
            """
            WITH monthly AS (
                SELECT e.*,
                       s.cadence_unit AS sub_cadence_unit,
                       s.cadence_interval AS sub_cadence_interval,
                       s.billing_day AS sub_billing_day,
                       s.billing_month AS sub_billing_month,
                       e.paid_on BETWEEN %(start)s AND %(end)s AS cash,
                       e.issued_on <= %(end)s AND (e.paid_on IS NULL OR e.paid_on > %(end)s) AS unpaid
                FROM entries e
                LEFT JOIN subscriptions s ON s.id = e.subscription_id
                WHERE e.user_id = %(user_id)s
                  AND (%(category)s::text IS NULL OR lower(e.category) = lower(%(category)s))
            )
            SELECT *
            FROM monthly
            WHERE cash OR unpaid
            ORDER BY COALESCE(paid_on, issued_on) DESC, id DESC
            """,
            {"start": start, "end": end, "category": category, "user_id": user_id},
        ).fetchall()

    income = Decimal("0.00")
    expenses = Decimal("0.00")
    open_income = Decimal("0.00")
    open_expenses = Decimal("0.00")
    entries: list[dict] = []

    for row in rows:
        entry_data = _entry_dict(row, base_currency=target_currency)
        base_amt: Decimal = entry_data["base_amount"]
        is_cash = bool(row.get("cash"))
        is_unpaid = bool(row.get("unpaid"))
        direction = row.get("direction")
        if is_cash and direction == "income":
            income += base_amt
        elif is_cash and direction == "expense":
            expenses += base_amt
        if is_unpaid and direction == "income":
            open_income += base_amt
        elif is_unpaid and direction == "expense":
            open_expenses += base_amt
        entries.append(entry_data)

    resolved_month = month or end.strftime("%Y-%m")
    resolved_label = range_label or format_range_label(start, end)
    return Overview(
        month=resolved_month,
        start_date=start,
        end_date=end,
        range_label=resolved_label,
        currency=target_currency,
        income=income.quantize(Decimal("0.01")),
        expenses=expenses.quantize(Decimal("0.01")),
        open_income=open_income.quantize(Decimal("0.01")),
        open_expenses=open_expenses.quantize(Decimal("0.01")),
        entries=entries,
    ).model_dump(mode="json")


def summarize(
    pool: ConnectionPool,
    month: str,
    category: str | None = None,
    currency: str = "USD",
    *,
    user_id: UUID = DEMO_USER_ID,
) -> dict:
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
    )


def _coerce_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value)
    return None


def summarize_all_time(
    pool: ConnectionPool,
    *,
    category: str | None = None,
    currency: str = "USD",
    user_id: UUID = DEMO_USER_ID,
) -> dict:
    target_currency = currency.strip().upper()
    with pool.connection() as connection:
        rows = connection.execute(
            """
            WITH joined AS (
                SELECT e.*,
                       s.cadence_unit AS sub_cadence_unit,
                       s.cadence_interval AS sub_cadence_interval,
                       s.billing_day AS sub_billing_day,
                       s.billing_month AS sub_billing_month
                FROM entries e
                LEFT JOIN subscriptions s ON s.id = e.subscription_id
                WHERE e.user_id = %(user_id)s
                  AND (%(category)s::text IS NULL OR lower(e.category) = lower(%(category)s))
            )
            SELECT *
            FROM joined
            ORDER BY COALESCE(paid_on, issued_on) DESC, id DESC
            """,
            {"category": category, "user_id": user_id},
        ).fetchall()

    income = Decimal("0.00")
    expenses = Decimal("0.00")
    open_income = Decimal("0.00")
    open_expenses = Decimal("0.00")
    entries: list[dict] = []
    buckets: dict[str, dict[str, Decimal | int]] = {}
    earliest_date: date | None = None
    latest_date: date | None = None

    for row in rows:
        entry_data = _entry_dict(row, base_currency=target_currency)
        base_amt: Decimal = entry_data["base_amount"]
        direction = row.get("direction")
        is_paid = row.get("status") == "paid" or (
            row.get("status") != "open" and row.get("paid_on") is not None
        )
        effective_date = _coerce_date(row.get("paid_on")) or _coerce_date(row.get("issued_on"))

        bucket: dict[str, Decimal | int] | None = None
        if effective_date is not None:
            if earliest_date is None or effective_date < earliest_date:
                earliest_date = effective_date
            if latest_date is None or effective_date > latest_date:
                latest_date = effective_date
            month_key = effective_date.strftime("%Y-%m")
            bucket = buckets.get(month_key)
            if bucket is None:
                bucket = {
                    "income": Decimal("0.00"),
                    "expenses": Decimal("0.00"),
                    "open_income": Decimal("0.00"),
                    "open_expenses": Decimal("0.00"),
                    "count": 0,
                }
                buckets[month_key] = bucket
            bucket["count"] = int(bucket["count"]) + 1

        if is_paid and direction == "income":
            income += base_amt
            if bucket is not None:
                bucket["income"] = Decimal(bucket["income"]) + base_amt
        elif is_paid and direction == "expense":
            expenses += base_amt
            if bucket is not None:
                bucket["expenses"] = Decimal(bucket["expenses"]) + base_amt
        elif not is_paid and direction == "income":
            open_income += base_amt
            if bucket is not None:
                bucket["open_income"] = Decimal(bucket["open_income"]) + base_amt
        elif not is_paid and direction == "expense":
            open_expenses += base_amt
            if bucket is not None:
                bucket["open_expenses"] = Decimal(bucket["open_expenses"]) + base_amt

        entries.append(entry_data)

    monthly_breakdown = [
        MonthlyTotal(
            month=month_key,
            label=date.fromisoformat(f"{month_key}-01").strftime("%B %Y"),
            income=Decimal(buckets[month_key]["income"]).quantize(Decimal("0.01")),
            expenses=Decimal(buckets[month_key]["expenses"]).quantize(Decimal("0.01")),
            open_income=Decimal(buckets[month_key]["open_income"]).quantize(Decimal("0.01")),
            open_expenses=Decimal(buckets[month_key]["open_expenses"]).quantize(Decimal("0.01")),
            count=int(buckets[month_key]["count"]),
        )
        for month_key in sorted(buckets)
    ]

    if earliest_date is not None and latest_date is not None:
        start = earliest_date
        end = latest_date
        resolved_month = latest_date.strftime("%Y-%m")
        if len(monthly_breakdown) > 1:
            first_dt = date.fromisoformat(f"{monthly_breakdown[0].month}-01")
            last_dt = date.fromisoformat(f"{monthly_breakdown[-1].month}-01")
            resolved_label = (
                f"All time ({first_dt.strftime('%b %Y')} to {last_dt.strftime('%b %Y')})"
            )
        else:
            resolved_label = monthly_breakdown[0].label
    else:
        today = date.today()
        start = today
        end = today
        resolved_month = today.strftime("%Y-%m")
        resolved_label = "All time"

    return Overview(
        month=resolved_month,
        start_date=start,
        end_date=end,
        range_label=resolved_label,
        currency=target_currency,
        income=income.quantize(Decimal("0.01")),
        expenses=expenses.quantize(Decimal("0.01")),
        open_income=open_income.quantize(Decimal("0.01")),
        open_expenses=open_expenses.quantize(Decimal("0.01")),
        entries=entries,
        monthly_breakdown=monthly_breakdown,
        all_time=True,
    ).model_dump(mode="json")


def workspace_meta(
    pool: ConnectionPool,
    *,
    currency: str,
    provider: str,
    model: str,
    cerebras_tokens_used: int | None = None,
    cerebras_token_limit: int | None = None,
    user_id: UUID = DEMO_USER_ID,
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
            """
            SELECT
                (SELECT COUNT(*) FROM entries WHERE user_id = %s) AS total_entries,
                (
                    SELECT COUNT(*) FROM documents
                    WHERE user_id = %s
                      AND COALESCE(source_label, '') <> 'Recurring subscription'
                ) AS total_documents
            """,
            (user_id, user_id),
        ).fetchone()
    return WorkspaceMeta(
        currency=currency,
        provider=provider,
        model=model,
        recorded_months=[row["month"] for row in month_rows],
        total_entries=int(counts["total_entries"]) if counts else 0,
        total_documents=int(counts["total_documents"]) if counts else 0,
        cerebras_tokens_used=cerebras_tokens_used,
        cerebras_token_limit=cerebras_token_limit,
    ).model_dump(mode="json")


def create_manual_entry(
    connection: Connection,
    document_id: UUID,
    filename: str,
    digest: str,
    entry: DraftValues,
    source: SourcePage,
    *,
    user_id: UUID = DEMO_USER_ID,
    base_currency: str | None = None,
) -> dict:
    assert entry.currency is not None
    rate_between(entry.currency, base_currency or "USD")
    if entry.reference is not None:
        key = (
            f"invoice:{user_id}:{entry.direction}:{entry.currency}:"
            f"{entry.counterparty}:{entry.reference}"
        )
        lock(connection, key)
    connection.execute(
        """
        INSERT INTO documents (
            id, user_id, filename, media_type, sha256, status, draft, source_label, source_text
        )
        VALUES (%s, %s, %s, 'text/plain', %s, 'approved', %s, %s, %s)
        """,
        (
            document_id,
            user_id,
            filename,
            digest,
            Jsonb(entry.model_dump(mode="json")),
            source.label,
            source.text,
        ),
    )
    try:
        row = connection.execute(
            """
            INSERT INTO entries (
                id, user_id, document_id, direction, status, counterparty, reference,
                description, category, amount, currency, issued_on, paid_on, evidence
            )
            VALUES (
                %(id)s, %(user_id)s, %(document_id)s, %(direction)s, %(status)s, %(counterparty)s,
                %(reference)s, %(description)s, %(category)s, %(amount)s, %(currency)s,
                %(issued_on)s, %(paid_on)s, %(evidence)s
            )
            RETURNING *
            """,
            {"id": uuid4(), "user_id": user_id, "document_id": document_id, **entry.model_dump()},
        ).fetchone()
    except UniqueViolation as exc:
        raise InvoiceConflict("An entry already uses this invoice reference.") from exc
    enriched = dict(row)
    if entry.is_recurring:
        sub_id = link_or_create_subscription_from_review(
            connection,
            document_id=document_id,
            entry_id=row["id"],
            draft=entry,
            user_id=user_id,
        )
        if sub_id is not None:
            enriched["subscription_id"] = sub_id
            enriched["billing_period_date"] = entry.paid_on or entry.issued_on
            enriched["sub_cadence_unit"] = entry.cadence_unit
            enriched["sub_cadence_interval"] = entry.cadence_interval
            enriched["sub_billing_day"] = entry.billing_day
            enriched["sub_billing_month"] = entry.billing_month
    return Entry.model_validate(_entry_dict(enriched, base_currency=base_currency)).model_dump(
        mode="json"
    )


def update_entry(
    connection: Connection,
    entry_id: UUID,
    entry: DraftValues,
    *,
    user_id: UUID = DEMO_USER_ID,
    base_currency: str | None = None,
) -> dict | None:
    assert entry.currency is not None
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
    if entry.reference is not None:
        key = (
            f"invoice:{user_id}:{entry.direction}:{entry.currency}:"
            f"{entry.counterparty}:{entry.reference}"
        )
        lock(connection, key)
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

    enriched = dict(row)
    sub_id = enriched.get("subscription_id") or existing.get("subscription_id")
    draft_to_save = entry
    if sub_id is not None:
        enriched["subscription_id"] = sub_id
        sub_row = connection.execute(
            """
            SELECT cadence_unit, cadence_interval, billing_day, billing_month
            FROM subscriptions
            WHERE id = %s AND user_id = %s
            """,
            (sub_id, user_id),
        ).fetchone()
        if isinstance(sub_row, dict) and sub_row.get("cadence_unit"):
            enriched["sub_cadence_unit"] = sub_row["cadence_unit"]
            enriched["sub_cadence_interval"] = sub_row.get("cadence_interval")
            enriched["sub_billing_day"] = sub_row.get("billing_day")
            enriched["sub_billing_month"] = sub_row.get("billing_month")
            draft_to_save = entry.model_copy(
                update={
                    "is_recurring": True,
                    "cadence_unit": sub_row["cadence_unit"],
                    "cadence_interval": sub_row.get("cadence_interval") or 1,
                    "billing_day": sub_row.get("billing_day"),
                    "billing_month": sub_row.get("billing_month"),
                }
            )

    connection.execute(
        "UPDATE documents SET draft = %s WHERE id = %s AND user_id = %s",
        (Jsonb(draft_to_save.model_dump(mode="json")), existing["document_id"], user_id),
    )

    old_reference = existing.get("reference")
    old_direction = existing.get("direction")
    old_currency = existing.get("currency")
    old_counterparty = existing.get("counterparty")
    if old_reference is not None and (
        old_direction != entry.direction
        or old_currency != entry.currency
        or str(old_counterparty or "").lower() != str(entry.counterparty or "").lower()
        or str(old_reference).lower() != str(entry.reference or "").lower()
    ):
        updated_key_patch = {
            "direction": entry.direction,
            "currency": entry.currency,
            "counterparty": entry.counterparty,
            "reference": entry.reference,
        }
        connection.execute(
            """
            UPDATE documents d
            SET draft = d.draft || %s
            WHERE d.user_id = %s
              AND d.id <> %s
              AND d.status = 'approved'
              AND d.draft IS NOT NULL
              AND d.draft ->> 'direction' = %s
              AND d.draft ->> 'currency' = %s
              AND lower(COALESCE(d.draft ->> 'counterparty', '')) = lower(%s)
              AND lower(COALESCE(d.draft ->> 'reference', '')) = lower(%s)
              AND NOT EXISTS (
                  SELECT 1 FROM entries e2 WHERE e2.document_id = d.id
              )
            """,
            (
                Jsonb(updated_key_patch),
                user_id,
                existing["document_id"],
                old_direction,
                old_currency,
                old_counterparty,
                old_reference,
            ),
        )

    return Entry.model_validate(_entry_dict(enriched, base_currency=base_currency)).model_dump(
        mode="json"
    )


def is_manual_document(row: dict | None) -> bool:
    if not row:
        return False
    filename = str(row.get("filename") or "")
    media_type = str(row.get("media_type") or "")
    source_label = str(row.get("source_label") or "")
    return (
        media_type == "text/plain"
        and (filename.startswith("manual-") or filename.startswith("sub-"))
    ) or source_label in ("Manual entry", "Recurring subscription")


def update_document_source(
    connection: Connection,
    document_id: UUID,
    *,
    source_text: str,
    digest: str,
    user_id: UUID = DEMO_USER_ID,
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
    user_id: UUID = DEMO_USER_ID,
    reverted_documents: list[dict] | None = None,
    purged_digests: list[str] | None = None,
) -> bool:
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
    connection.execute("DELETE FROM entries WHERE id = %s AND user_id = %s", (entry_id, user_id))
    if is_manual_document(row):
        connection.execute(
            "DELETE FROM documents WHERE id = %s AND user_id = %s",
            (row["document_id"], user_id),
        )
        digest = row.get("sha256")
        if purged_digests is not None and digest:
            if not has_document_digest(connection, str(digest), user_id=user_id):
                purged_digests.append(str(digest))
    else:
        connection.execute(
            "UPDATE documents SET status = 'pending' WHERE id = %s AND user_id = %s",
            (row["document_id"], user_id),
        )
        if reverted_documents is not None:
            reverted_documents.append({"id": row["document_id"], "draft": row.get("draft")})

    if row.get("reference") is not None:
        merged_cursor = connection.execute(
            """
            UPDATE documents d
            SET status = 'pending'
            WHERE d.user_id = %s
              AND d.id <> %s
              AND d.status = 'approved'
              AND d.draft IS NOT NULL
              AND d.draft ->> 'direction' = %s
              AND d.draft ->> 'currency' = %s
              AND lower(COALESCE(d.draft ->> 'counterparty', '')) = lower(%s)
              AND lower(COALESCE(d.draft ->> 'reference', '')) = lower(%s)
              AND NOT EXISTS (
                  SELECT 1 FROM entries e2 WHERE e2.document_id = d.id
              )
            RETURNING d.id, d.draft
            """,
            (
                user_id,
                row["document_id"],
                row["direction"],
                row["currency"],
                row["counterparty"],
                row["reference"],
            ),
        )
        if reverted_documents is not None and merged_cursor is not None:
            merged_rows = merged_cursor.fetchall() if hasattr(merged_cursor, "fetchall") else []
            for merged in merged_rows:
                reverted_documents.append({"id": merged["id"], "draft": merged.get("draft")})
    return True


def list_budgets(connection: Connection, *, user_id: UUID = DEMO_USER_ID) -> list[dict]:
    rows = connection.execute(
        "SELECT category, monthly_limit FROM category_budgets WHERE user_id = %s ORDER BY category ASC",
        (user_id,),
    ).fetchall()
    return [
        CategoryBudget(
            category=row["category"],
            monthly_limit=row["monthly_limit"],
        ).model_dump(mode="json")
        for row in rows
    ]


def replace_budgets(
    connection: Connection,
    budgets: list[CategoryBudget],
    *,
    user_id: UUID = DEMO_USER_ID,
) -> list[dict]:
    deduped: dict[str, Decimal] = {}
    for item in budgets:
        key = item.category.strip().lower()
        if key:
            deduped[key] = item.monthly_limit.quantize(Decimal("0.01"))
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


def get_user_categories(
    connection: Connection, *, user_id: UUID = DEMO_USER_ID
) -> tuple[list[dict], bool]:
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
    user_id: UUID = DEMO_USER_ID,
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


def delete_user_categories(connection: Connection, *, user_id: UUID = DEMO_USER_ID) -> None:
    lock(connection, f"ledger:categories:{user_id}")
    connection.execute("DELETE FROM user_categories WHERE user_id = %s", (user_id,))
