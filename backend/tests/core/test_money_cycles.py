from contextlib import contextmanager, nullcontext
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
from botocore.exceptions import ClientError
from pydantic import ValidationError

from ledger import auth, db, schemas, search, subscriptions
from ledger.config import Settings
from ledger.routers import ledger_routes
from ledger.schemas import (
    ConfirmedEntry,
    DraftValues,
    SourcePage,
    SubscriptionCreate,
    SubscriptionUpdate,
    WorkspaceMeta,
    ledger_today,
)
from ledger.services import entries as entry_service
from ledger.subscriptions import repository
from tests.core.test_api_and_db import _client_with_state
from tests.core.test_subscriptions import _make_subscription_memory_store

TODAY = date(2026, 12, 16)
BILLING_LOCK = f"subscriptions:materialize:{auth.DEMO_USER_ID}"


@pytest.fixture(autouse=True)
def _utc_ledger_clock():
    yield
    schemas.configure_ledger_timezone("UTC")


def _store_with_cycle_lookup():
    """The shared memory store, extended with the billed-cycle lookup used on approval."""
    execute, documents, entries, subs, locks = _make_subscription_memory_store()
    statements: list[str] = []

    def run(sql, params=None):
        norm = " ".join(sql.split())
        statements.append(norm if "pg_advisory_xact_lock" not in norm else f"LOCK {params[0]}")
        if norm.startswith("SELECT e.id, e.billing_period_date, d.source_label FROM entries e"):
            user_id, sub_id, low, high, anchor = params
            hits = sorted(
                (
                    e
                    for e in entries.values()
                    if e["user_id"] == user_id
                    and e.get("subscription_id") == sub_id
                    and e.get("billing_period_date") is not None
                    and low <= e["billing_period_date"] <= high
                ),
                key=lambda e: (abs(e["billing_period_date"] - anchor), e["billing_period_date"]),
            )
            row = (
                {
                    "id": hits[0]["id"],
                    "billing_period_date": hits[0]["billing_period_date"],
                    "source_label": documents[hits[0]["document_id"]].get("source_label"),
                }
                if hits
                else None
            )
            return SimpleNamespace(fetchone=lambda: row)
        return execute(sql, params)

    conn = SimpleNamespace(execute=run, transaction=nullcontext)
    pool = SimpleNamespace(connection=lambda: nullcontext(conn))
    return conn, pool, documents, entries, subs, statements


def _receipt(paid_on: date, **overrides) -> ConfirmedEntry:
    fields = {
        "direction": "expense",
        "status": "paid",
        "counterparty": "Netflix",
        "reference": f"NF-{paid_on:%Y%m%d}",
        "description": "Netflix Standard plan",
        "category": "streaming",
        "amount": Decimal("17.99"),
        "currency": "USD",
        "issued_on": paid_on,
        "paid_on": paid_on,
        "is_recurring": True,
        "cadence_unit": "month",
        "cadence_interval": 1,
        **overrides,
    }
    return DraftValues(**fields).confirmed("USD")


def _approve(conn, draft: ConfirmedEntry):
    doc_id = uuid4()
    db.insert_document(
        conn,
        doc_id,
        f"{draft.counterparty}.pdf",
        "application/pdf",
        doc_id.hex,
        draft,
        SourcePage(label="Page 1", text=draft.description or ""),
        user_id=auth.DEMO_USER_ID,
    )
    entry_service.apply_review(conn, doc_id, "approve", draft, user_id=auth.DEMO_USER_ID)
    return doc_id


def _netflix(conn, start_on: date, today: date = TODAY) -> dict:
    return subscriptions.create_subscription(
        conn,
        SubscriptionCreate(
            counterparty="Netflix",
            description="Netflix Standard plan",
            category="streaming",
            amount=Decimal("17.99"),
            currency="USD",
            billing_day=16,
            start_on=start_on,
        ),
        today=today,
        user_id=auth.DEMO_USER_ID,
    )


def _december_charges(entries: dict) -> list[dict]:
    return [e for e in entries.values() if (e.get("paid_on") or e["issued_on"]).month == 12]


@pytest.mark.parametrize("paid_on", [date(2026, 12, 16), date(2026, 12, 17), date(2026, 12, 14)])
def test_receipt_for_an_auto_billed_cycle_replaces_the_placeholder(monkeypatch, paid_on):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, documents, entries, subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=date(2026, 12, 16))
    assert len(entries) == 1

    doc_id = _approve(conn, _receipt(paid_on))

    december = _december_charges(entries)
    assert len(december) == 1
    assert december[0]["document_id"] == doc_id
    assert december[0]["billing_period_date"] == date(2026, 12, 16)
    assert [d["source_label"] for d in documents.values()] == ["Page 1"]
    assert next(iter(subs.values()))["next_charge_on"] == date(2027, 1, 16)
    assert subscriptions.materialize_due_subscriptions(
        conn,
        today=TODAY,
        user_id=auth.DEMO_USER_ID,
    ) == 0


def test_receipt_paid_before_the_due_date_settles_that_cycle(monkeypatch):
    day_before = date(2026, 12, 15)
    monkeypatch.setattr(repository, "ledger_today", lambda: day_before)
    conn, _pool, _documents, entries, subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=TODAY, today=day_before)
    assert entries == {}

    _approve(conn, _receipt(day_before))

    assert next(iter(entries.values()))["billing_period_date"] == TODAY
    assert next(iter(subs.values()))["next_charge_on"] == date(2027, 1, 16)
    assert subscriptions.materialize_due_subscriptions(
        conn,
        today=TODAY,
        user_id=auth.DEMO_USER_ID,
    ) == 0
    assert len(_december_charges(entries)) == 1


def test_second_real_receipt_for_the_same_cycle_is_refused(monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, _documents, entries, _subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=TODAY)
    _approve(conn, _receipt(TODAY))

    with pytest.raises(db.InvoiceConflict, match="2026-12-16 billing cycle"):
        _approve(conn, _receipt(TODAY, reference="BANK-7781"))
    linked = [e for e in entries.values() if e.get("subscription_id") is not None]
    assert len(linked) == 1


@pytest.mark.parametrize("paid_on", [date(2026, 9, 10), date(2026, 8, 10)])
def test_approving_an_old_receipt_never_backfills_charges(monkeypatch, paid_on):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, _documents, entries, subs, _ = _store_with_cycle_lookup()

    _approve(conn, _receipt(paid_on, counterparty="Gym", billing_day=10))

    assert next(iter(subs.values()))["next_charge_on"] == date(2027, 1, 10)
    assert subscriptions.materialize_due_subscriptions(
        conn,
        today=TODAY,
        user_id=auth.DEMO_USER_ID,
    ) == 0
    assert len(entries) == 1


def _hosting_invoice() -> DraftValues:
    return DraftValues(
        direction="expense",
        status="open",
        counterparty="Acorn Hosting",
        reference="INV-HOST-030",
        description="Monthly hosting for studio website",
        category="software",
        amount=Decimal("30.00"),
        currency="EUR",
        issued_on=date(2026, 5, 12),
        is_recurring=True,
        cadence_unit="month",
        cadence_interval=1,
    ).confirmed("EUR")


def _pay(invoice: DraftValues, paid_on: date) -> DraftValues:
    return invoice.model_copy(update={"status": "paid", "paid_on": paid_on})


@pytest.mark.parametrize("paid_copy_approved_on", [date(2026, 6, 1), date(2026, 6, 20)])
def test_paid_copy_of_an_open_recurring_invoice_keeps_the_cycle_it_already_pays(
    monkeypatch, paid_copy_approved_on
):
    conn, pool, _documents, entries, subs, _ = _store_with_cycle_lookup()
    monkeypatch.setattr(repository, "ledger_today", lambda: date(2026, 5, 12))
    invoice = _hosting_invoice()
    _approve(conn, invoice)
    monkeypatch.setattr(repository, "ledger_today", lambda: paid_copy_approved_on)
    billed_first = subscriptions.materialize_due_subscriptions(
        conn,
        today=paid_copy_approved_on,
        user_id=auth.DEMO_USER_ID,
    )

    _approve(conn, _pay(invoice, date(2026, 6, 1)))

    paid = next(e for e in entries.values() if e["reference"] == "INV-HOST-030")
    assert (paid["status"], paid["billing_period_date"]) == ("paid", date(2026, 5, 12))
    # Unchanged by the paid copy: still June 12, or July 12 once June 12 was billed first.
    expected_next = date(2026, 7, 12) if billed_first else date(2026, 6, 12)
    assert next(iter(subs.values()))["next_charge_on"] == expected_next
    billed_after = subscriptions.materialize_due_subscriptions(
        conn,
        today=date(2026, 6, 30),
        user_id=auth.DEMO_USER_ID,
    )
    assert billed_first + billed_after == 1
    assert sorted(e["billing_period_date"] for e in entries.values()) == [
        date(2026, 5, 12),
        date(2026, 6, 12),
    ]
    assert db.summarize(
        pool,
        "2026-06",
        currency="EUR",
        user_id=auth.DEMO_USER_ID,
    )["expenses"] == "60.00"


def test_receipt_for_a_stale_schedule_leaves_the_later_due_cycles_to_the_materializer(
    monkeypatch,
):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, _documents, entries, subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=date(2026, 10, 16), today=date(2026, 10, 15))

    _approve(conn, _receipt(date(2026, 10, 16)))

    assert next(iter(subs.values()))["next_charge_on"] == date(2026, 11, 16)
    assert subscriptions.materialize_due_subscriptions(
        conn,
        today=TODAY,
        user_id=auth.DEMO_USER_ID,
    ) == 2
    assert sorted(e["billing_period_date"] for e in entries.values()) == [
        date(2026, 10, 16),
        date(2026, 11, 16),
        date(2026, 12, 16),
    ]


def test_receipt_after_unbilled_cycles_pays_its_own_cycle_and_the_gap_is_still_billed(
    monkeypatch,
):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, _documents, entries, subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=date(2026, 10, 16), today=date(2026, 10, 15))

    _approve(conn, _receipt(date(2026, 12, 17)))

    receipt = next(e for e in entries.values() if e["reference"] == "NF-20261217")
    assert receipt["billing_period_date"] == TODAY
    assert next(iter(subs.values()))["next_charge_on"] == date(2026, 10, 16)
    assert subscriptions.materialize_due_subscriptions(
        conn,
        today=TODAY,
        user_id=auth.DEMO_USER_ID,
    ) == 2
    assert len(_december_charges(entries)) == 1
    assert next(iter(subs.values()))["next_charge_on"] == date(2027, 1, 16)


def test_materialized_cycle_notes_reach_s3_only_after_the_billing_transaction(monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    _conn, pool, _documents, _entries, _subs, _ = _store_with_cycle_lookup()
    with pool.connection() as conn:
        _netflix(conn, start_on=TODAY, today=date(2026, 12, 15))
    in_transaction = [False]
    stored: list[bool] = []

    @contextmanager
    def connection():
        in_transaction[0] = True
        try:
            with pool.connection() as conn:
                yield conn
        finally:
            in_transaction[0] = False

    def put(_digest, _data, media_type, *, user_id):
        assert (media_type, user_id) == ("text/plain", auth.DEMO_USER_ID)
        stored.append(in_transaction[0])

    count = subscriptions.materialize_due_subscriptions_pool(
        SimpleNamespace(connection=connection),
        today=TODAY,
        originals=SimpleNamespace(put=put),
        user_id=auth.DEMO_USER_ID,
    )

    assert count == 1
    assert stored == [False]


def test_a_failed_note_upload_never_fails_billing(monkeypatch, caplog):
    def put(*_args, **_kwargs):
        raise ClientError({"Error": {"Code": "SlowDown", "Message": "busy"}}, "PutObject")

    subscriptions.store_cycle_notes(
        SimpleNamespace(put=put), [("digest", b"note")], user_id=auth.DEMO_USER_ID
    )

    assert "Could not store recurring subscription note digest" in caplog.text


def _client_purging_into(pool, deleted: list[str]):
    client, _app = _client_with_state(
        pool,
        originals=SimpleNamespace(
            put=lambda *_args, **_kwargs: None,
            get=lambda *_args, **_kwargs: b"",
            delete=lambda digest, **_kwargs: deleted.append(digest),
        ),
    )
    return client


def _cycle_note_digest(documents: dict) -> str:
    (note,) = [d for d in documents.values() if d.get("source_label") == "Recurring subscription"]
    return note["sha256"]


def test_approving_a_receipt_for_an_auto_billed_cycle_purges_the_cycle_note(monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, pool, documents, _entries, _subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=TODAY)
    note_digest = _cycle_note_digest(documents)
    deleted: list[str] = []
    client = _client_purging_into(pool, deleted)
    receipt = _receipt(TODAY)
    doc_id = uuid4()
    db.insert_document(
        conn, doc_id, "netflix.pdf", "application/pdf", doc_id.hex, receipt,
        SourcePage(label="Page 1", text="Netflix Standard plan"),
        user_id=auth.DEMO_USER_ID,
    )

    approved = client.post(
        f"/api/documents/{doc_id}/review",
        json={"decision": "approve", "draft": receipt.model_dump(mode="json")},
    )

    assert approved.status_code == 200, approved.text
    assert deleted == [note_digest]


def test_recurring_manual_entry_for_an_auto_billed_cycle_purges_the_cycle_note(monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    monkeypatch.setattr(search, "insert_chunks", lambda *_args: None)
    conn, pool, documents, entries, _subs, _ = _store_with_cycle_lookup()
    _netflix(conn, start_on=TODAY)
    note_digest = _cycle_note_digest(documents)
    deleted: list[str] = []
    client = _client_purging_into(pool, deleted)

    created = client.post("/api/entries", json=_receipt(TODAY).model_dump(mode="json"))

    assert created.status_code == 201, created.text
    assert created.json()["billing_period_date"] == TODAY.isoformat()
    assert deleted == [note_digest]
    assert len(_december_charges(entries)) == 1


def test_overview_defaults_to_the_current_month_in_the_ledger_timezone(monkeypatch):
    months: list[str] = []

    def summarize_range(_pool, _start, _end, *, month, **_kwargs):
        months.append(month)
        return {
            "month": month,
            "currency": "USD",
            "income": "0.00",
            "expenses": "0.00",
            "open_income": "0.00",
            "open_expenses": "0.00",
            "entries": [],
        }

    monkeypatch.setattr(db, "summarize_range", summarize_range)
    monkeypatch.setattr(ledger_routes, "ledger_today", lambda: date(2027, 1, 1))
    client, _app = _client_with_state()

    assert client.get("/api/overview").status_code == 200
    assert months == ["2027-01"]


@pytest.mark.parametrize(("raw", "expected"), [("Asia/Tbilisi", "Asia/Tbilisi"), (" utc ", "UTC")])
def test_ledger_timezone_setting_accepts_iana_zones(raw, expected):
    assert Settings(_env_file=None, ledger_timezone=raw).ledger_timezone == expected


@pytest.mark.parametrize("raw", ["Mars/Olympus_Mons", "../../etc/passwd", "GMT+25"])
def test_ledger_timezone_setting_rejects_unknown_zones(raw):
    with pytest.raises(ValidationError, match="Unknown IANA timezone"):
        Settings(_env_file=None, ledger_timezone=raw)


def _first(statements: list[str], needle: str) -> int:
    return next(i for i, sql in enumerate(statements) if needle in sql)


def test_every_subscription_writer_takes_the_billing_lock_before_row_locks(monkeypatch):
    monkeypatch.setattr(repository, "ledger_today", lambda: TODAY)
    conn, _pool, _documents, _entries, _subs, statements = _store_with_cycle_lookup()
    sub_id = UUID(_netflix(conn, start_on=date(2026, 12, 1), today=date(2026, 12, 10))["id"])

    statements.clear()
    subscriptions.update_subscription(
        conn, sub_id, SubscriptionUpdate(
            amount=Decimal("19.99"),
        ), today=TODAY, user_id=auth.DEMO_USER_ID
    )
    assert statements[0] == f"LOCK {BILLING_LOCK}"
    assert _first(statements, f"LOCK {BILLING_LOCK}") < _first(statements, "FOR UPDATE")

    statements.clear()
    subscriptions.delete_subscription(conn, sub_id, user_id=auth.DEMO_USER_ID)
    assert statements[0] == f"LOCK {BILLING_LOCK}"

    statements.clear()
    _approve(conn, _receipt(date(2027, 1, 16)))
    assert _first(statements, f"LOCK {BILLING_LOCK}") < _first(statements, "LOCK invoice:")


def test_ledger_today_follows_the_configured_timezone_not_the_server_clock():
    seen: list[date] = []

    def execute(sql, params=None):
        if sql.startswith("SELECT 1 FROM subscriptions"):
            seen.append(params[1])
        return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])

    conn = SimpleNamespace(execute=execute)
    # UTC+14 and UTC-12 are always on different calendar days.
    for zone in ("Pacific/Kiritimati", "Etc/GMT+12"):
        schemas.configure_ledger_timezone(zone)
        subscriptions.materialize_due_subscriptions(conn, user_id=auth.DEMO_USER_ID)
        assert seen[-1] == datetime.now(ZoneInfo(zone)).date()
        meta = WorkspaceMeta(
            currency="USD",
            provider="fixture",
            model="fixture",
            recorded_months=[],
            total_entries=0,
            total_documents=0,
        )
        assert (meta.timezone, meta.today) == (zone, ledger_today())
    assert seen[0] != seen[1]


def test_ledger_timezone_defaults_to_utc():
    assert schemas.ledger_timezone() == "UTC"
    assert ledger_today() == datetime.now(ZoneInfo("UTC")).date()
    with pytest.raises(ZoneInfoNotFoundError):
        schemas.configure_ledger_timezone("Mars/Olympus_Mons")
