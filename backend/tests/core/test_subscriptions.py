from contextlib import nullcontext
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from psycopg.types.json import Jsonb

from ledger import api, auth, db, search, subscriptions
from ledger.approval import ApprovalFlow
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider, detect_recurring_metadata
from ledger.schemas import DraftValues, SubscriptionCreate, SubscriptionUpdate
from tests.core.test_money_summary import emulate_summary_totals


def _fake_pool(handler):
    conn = SimpleNamespace(execute=handler)
    return SimpleNamespace(connection=lambda: nullcontext(conn))


def _client_with_state(pool, *, settings=None, originals=None):
    app = api.create_app()
    client = TestClient(app)
    app.state.pool = pool
    app.state.settings = settings or Settings(_env_file=None, llm_provider="fixture", currency="USD")
    app.state.originals = originals or SimpleNamespace(put=Mock(), get=Mock(return_value=b""))
    app.state.provider = FixtureProvider()
    app.state.embedder = FixtureEmbedder()
    app.state.approval = ApprovalFlow(InMemorySaver())
    return client, app


def _make_subscription_memory_store():
    """In-memory relational store for users, documents, entries, and subscriptions."""
    documents: dict[UUID, dict] = {}
    entries: dict[UUID, dict] = {}
    subs: dict[UUID, dict] = {}
    locks: list[str] = []

    def _unwrap(value):
        return value.obj if isinstance(value, Jsonb) else value

    def execute(sql, params=None):
        norm = " ".join(sql.split())

        if "pg_advisory_xact_lock" in norm:
            locks.append(params[0])
            return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])

        # --- Subscriptions fast-path probe ---
        if "SELECT 1 AS has_due_subscription FROM subscriptions" in norm:
            user_id = params[0]
            ref_today = params[1]
            found = any(
                s["user_id"] == user_id
                and s["status"] == "active"
                and (
                    s["next_charge_on"] <= ref_today
                    or (s.get("end_on") is not None and s["end_on"] < ref_today)
                )
                for s in subs.values()
            )
            return SimpleNamespace(
                fetchone=lambda: {"has_due_subscription": 1} if found else None
            )

        # --- Materialization FOR UPDATE query ---
        if (
            "SELECT * FROM subscriptions WHERE user_id = %s AND status = 'active'" in norm
            and "next_charge_on <= %s" in norm
        ):
            user_id = params[0]
            ref_today = params[1]
            due = [
                dict(s)
                for s in subs.values()
                if s["user_id"] == user_id
                and s["status"] == "active"
                and (
                    s["next_charge_on"] <= ref_today
                    or (s.get("end_on") is not None and s["end_on"] < ref_today)
                )
            ]
            due.sort(key=lambda s: (s["next_charge_on"], str(s["id"])))
            return SimpleNamespace(fetchall=lambda: due)

        # --- Existing entry check by (subscription_id, billing_period_date) ---
        if "SELECT 1 AS exists_flag FROM entries WHERE subscription_id = %s AND billing_period_date = %s" in norm:
            if "AND id <> %s" in norm:
                sub_id, due_date, excl_id = params
                hit = any(
                    e.get("subscription_id") == sub_id
                    and e.get("billing_period_date") == due_date
                    and e["id"] != excl_id
                    for e in entries.values()
                )
            else:
                sub_id, due_date, *_ = params
                hit = any(
                    e.get("subscription_id") == sub_id
                    and e.get("billing_period_date") == due_date
                    for e in entries.values()
                )
            return SimpleNamespace(fetchone=lambda: {"exists_flag": 1} if hit else None)

        # --- List subscriptions with charge_count ---
        if "FROM subscriptions s LEFT JOIN (" in norm:
            user_id = params[1]
            status_order = {"active": 0, "paused": 1, "cancelled": 2}
            rows = []
            for s in subs.values():
                if s["user_id"] != user_id:
                    continue
                cnt = sum(
                    1
                    for e in entries.values()
                    if e["user_id"] == user_id and e.get("subscription_id") == s["id"]
                )
                rows.append({**s, "charge_count": cnt})
            rows.sort(
                key=lambda r: (
                    status_order.get(r["status"], 9),
                    r["next_charge_on"],
                    r["counterparty"].lower(),
                    str(r["id"]),
                )
            )
            return SimpleNamespace(fetchall=lambda: rows)

        # --- Get single subscription with charge_count ---
        if "FROM subscriptions s WHERE s.id = %s AND s.user_id = %s" in norm:
            sub_id, user_id = params
            s = subs.get(sub_id)
            if not s or s["user_id"] != user_id:
                return SimpleNamespace(fetchone=lambda: None)
            cnt = sum(
                1
                for e in entries.values()
                if e["user_id"] == user_id and e.get("subscription_id") == sub_id
            )
            return SimpleNamespace(fetchone=lambda: {**s, "charge_count": cnt})

        # --- Select single subscription FOR UPDATE ---
        if norm.startswith("SELECT * FROM subscriptions WHERE id = %s AND user_id = %s"):
            sub_id, user_id = params
            s = subs.get(sub_id)
            return SimpleNamespace(fetchone=lambda: dict(s) if s and s["user_id"] == user_id else None)

        if norm.startswith("SELECT id FROM subscriptions WHERE id = %s AND user_id = %s"):
            sub_id, user_id = params
            s = subs.get(sub_id)
            return SimpleNamespace(
                fetchone=lambda: {"id": s["id"]} if s and s["user_id"] == user_id else None
            )

        # --- Review lookup existing active subscription ---
        if "FROM subscriptions WHERE user_id = %s AND status = 'active' AND lower(counterparty) = lower(%s)" in norm:
            user_id, cp, direction, currency = params
            matches = [
                dict(s)
                for s in subs.values()
                if s["user_id"] == user_id
                and s["status"] == "active"
                and s["counterparty"].lower() == cp.lower()
                and s["direction"] == direction
                and s["currency"] == currency
            ]
            matches.sort(key=lambda s: s["created_at"])
            return SimpleNamespace(fetchone=lambda: matches[0] if matches else None)

        # --- Insert subscription ---
        if norm.startswith("INSERT INTO subscriptions"):
            now_ts = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
            if "ON CONFLICT (id) DO NOTHING" in norm:
                (
                    sub_id,
                    user_id,
                    source_doc_id,
                    direction,
                    status,
                    counterparty,
                    description,
                    category,
                    amount,
                    currency,
                    cadence_unit,
                    cadence_interval,
                    billing_day,
                    billing_month,
                    start_on,
                    next_charge_on,
                    last_charged_on,
                    paused_at,
                    cancelled_at,
                    notes,
                ) = params
                if sub_id in subs:
                    return SimpleNamespace(fetchone=lambda: None)
                row = {
                    "id": sub_id,
                    "user_id": user_id,
                    "source_document_id": source_doc_id,
                    "direction": direction,
                    "status": status,
                    "counterparty": counterparty,
                    "description": description,
                    "category": category,
                    "amount": amount,
                    "currency": currency,
                    "cadence_unit": cadence_unit,
                    "cadence_interval": cadence_interval,
                    "billing_day": billing_day,
                    "billing_month": billing_month,
                    "start_on": start_on,
                    "next_charge_on": next_charge_on,
                    "last_charged_on": last_charged_on,
                    "end_on": None,
                    "paused_at": paused_at,
                    "cancelled_at": cancelled_at,
                    "notes": notes,
                    "created_at": now_ts,
                    "updated_at": now_ts,
                }
                subs[sub_id] = row
                return SimpleNamespace(fetchone=lambda: {"id": sub_id})
            if "last_charged_on" in norm:
                (
                    sub_id,
                    user_id,
                    source_doc_id,
                    direction,
                    counterparty,
                    description,
                    category,
                    amount,
                    currency,
                    cadence_unit,
                    cadence_interval,
                    billing_day,
                    billing_month,
                    start_on,
                    next_charge_on,
                    last_charged_on,
                ) = params
                row = {
                    "id": sub_id,
                    "user_id": user_id,
                    "source_document_id": source_doc_id,
                    "direction": direction,
                    "status": "active",
                    "counterparty": counterparty,
                    "description": description,
                    "category": category,
                    "amount": amount,
                    "currency": currency,
                    "cadence_unit": cadence_unit,
                    "cadence_interval": cadence_interval,
                    "billing_day": billing_day,
                    "billing_month": billing_month,
                    "start_on": start_on,
                    "next_charge_on": next_charge_on,
                    "last_charged_on": last_charged_on,
                    "end_on": None,
                    "paused_at": None,
                    "cancelled_at": None,
                    "notes": None,
                    "created_at": now_ts,
                    "updated_at": now_ts,
                }
                subs[sub_id] = row
                return SimpleNamespace(fetchone=lambda: dict(row))
            (
                sub_id,
                user_id,
                source_doc_id,
                direction,
                counterparty,
                description,
                category,
                amount,
                currency,
                cadence_unit,
                cadence_interval,
                billing_day,
                billing_month,
                start_on,
                next_charge_on,
                end_on,
                notes,
            ) = params
            row = {
                "id": sub_id,
                "user_id": user_id,
                "source_document_id": source_doc_id,
                "direction": direction,
                "status": "active",
                "counterparty": counterparty,
                "description": description,
                "category": category,
                "amount": amount,
                "currency": currency,
                "cadence_unit": cadence_unit,
                "cadence_interval": cadence_interval,
                "billing_day": billing_day,
                "billing_month": billing_month,
                "start_on": start_on,
                "next_charge_on": next_charge_on,
                "last_charged_on": None,
                "end_on": end_on,
                "paused_at": None,
                "cancelled_at": None,
                "notes": notes,
                "created_at": now_ts,
                "updated_at": now_ts,
            }
            subs[sub_id] = row
            return SimpleNamespace(fetchone=lambda: dict(row))

        # --- Update subscription ---
        if norm.startswith("UPDATE subscriptions SET status = 'cancelled'"):
            last_charged, next_due, sub_id, user_id = params
            s = subs[sub_id]
            assert s["user_id"] == user_id
            s["status"] = "cancelled"
            if s["cancelled_at"] is None:
                s["cancelled_at"] = datetime.now(timezone.utc)
            s["last_charged_on"] = last_charged
            s["next_charge_on"] = next_due
            s["updated_at"] = datetime.now(timezone.utc)
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("UPDATE subscriptions SET last_charged_on = %s, next_charge_on = %s"):
            last_charged, next_due, sub_id, user_id = params
            s = subs[sub_id]
            assert s["user_id"] == user_id
            s["last_charged_on"] = last_charged
            s["next_charge_on"] = next_due
            s["updated_at"] = datetime.now(timezone.utc)
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("UPDATE subscriptions SET direction = %s"):
            (
                direction,
                status,
                counterparty,
                description,
                category,
                amount,
                currency,
                unit,
                interval,
                billing_day,
                billing_month,
                next_charge_on,
                end_on,
                paused_at,
                cancelled_at,
                notes,
                sub_id,
                user_id,
            ) = params
            s = subs[sub_id]
            assert s["user_id"] == user_id
            s.update(
                {
                    "direction": direction,
                    "status": status,
                    "counterparty": counterparty,
                    "description": description,
                    "category": category,
                    "amount": amount,
                    "currency": currency,
                    "cadence_unit": unit,
                    "cadence_interval": interval,
                    "billing_day": billing_day,
                    "billing_month": billing_month,
                    "next_charge_on": next_charge_on,
                    "end_on": end_on,
                    "paused_at": paused_at,
                    "cancelled_at": cancelled_at,
                    "notes": notes,
                    "updated_at": datetime.now(timezone.utc),
                }
            )
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("DELETE FROM subscriptions WHERE id = %s AND user_id = %s"):
            sub_id, user_id = params
            if sub_id in subs and subs[sub_id]["user_id"] == user_id:
                subs.pop(sub_id, None)
                # Emulate FK ON DELETE SET NULL on entries.subscription_id
                for e in entries.values():
                    if e.get("subscription_id") == sub_id:
                        e["subscription_id"] = None
            return SimpleNamespace(fetchone=lambda: None)

        # --- Documents ---
        if "SELECT id FROM documents WHERE user_id = %s AND status = 'approved'" in norm:
            user_id, cp = params
            matches = [
                d
                for d in documents.values()
                if d["user_id"] == user_id
                and d["status"] == "approved"
                and str((d.get("draft") or {}).get("counterparty") or "").lower() == cp.lower()
            ]
            matches.sort(key=lambda d: d["created_at"])
            return SimpleNamespace(
                fetchone=lambda: {"id": matches[0]["id"]} if matches else None
            )

        if norm.startswith("SELECT 1 FROM documents WHERE user_id = %s AND sha256 = %s"):
            user_id, digest = params
            hit = any(
                d["user_id"] == user_id and d["sha256"] == digest and d["status"] != "rejected"
                for d in documents.values()
            )
            return SimpleNamespace(fetchone=lambda: {"?column?": 1} if hit else None)

        if "SELECT id FROM documents WHERE user_id = %s AND sha256 = %s AND status = 'rejected'" in norm:
            return SimpleNamespace(fetchall=lambda: [])

        if "SELECT * FROM documents WHERE user_id = %s" in norm:
            user_id = params[0]
            exclude_sub = "<> 'Recurring subscription'" in norm
            rows = [
                dict(d)
                for d in documents.values()
                if d["user_id"] == user_id
                and (not exclude_sub or (d.get("source_label") or "") != "Recurring subscription")
            ]
            rows.sort(key=lambda d: (d["created_at"], str(d["id"])), reverse=True)
            return SimpleNamespace(fetchall=lambda: rows)

        if norm.startswith("SELECT * FROM documents WHERE id = %s AND user_id = %s"):
            doc_id, user_id = params
            d = documents.get(doc_id)
            return SimpleNamespace(
                fetchone=lambda: dict(d) if d and d["user_id"] == user_id else None
            )

        if norm.startswith("INSERT INTO documents"):
            now_ts = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
            if "'Recurring subscription'" in norm:
                doc_id, user_id, filename, digest, draft, source_text = params
                row = {
                    "id": doc_id,
                    "user_id": user_id,
                    "filename": filename,
                    "media_type": "text/plain",
                    "sha256": digest,
                    "created_at": now_ts,
                    "status": "approved",
                    "draft": _unwrap(draft),
                    "source_label": "Recurring subscription",
                    "source_text": source_text,
                }
            elif "'approved'" in norm:
                doc_id, user_id, filename, digest, draft, source_label, source_text = params
                row = {
                    "id": doc_id,
                    "user_id": user_id,
                    "filename": filename,
                    "media_type": "text/plain",
                    "sha256": digest,
                    "created_at": now_ts,
                    "status": "approved",
                    "draft": _unwrap(draft),
                    "source_label": source_label,
                    "source_text": source_text,
                }
            else:
                (
                    doc_id,
                    user_id,
                    filename,
                    media_type,
                    digest,
                    draft,
                    source_label,
                    source_text,
                ) = params
                row = {
                    "id": doc_id,
                    "user_id": user_id,
                    "filename": filename,
                    "media_type": media_type,
                    "sha256": digest,
                    "created_at": now_ts,
                    "status": "pending",
                    "draft": _unwrap(draft),
                    "source_label": source_label,
                    "source_text": source_text,
                }
            documents[doc_id] = row
            return SimpleNamespace(fetchone=lambda: dict(row))

        if norm.startswith("UPDATE documents SET status = %s, draft = COALESCE"):
            status, draft, doc_id, user_id = params
            doc = documents[doc_id]
            assert doc["user_id"] == user_id
            doc["status"] = status
            if draft is not None:
                doc["draft"] = _unwrap(draft)
            return SimpleNamespace(fetchone=lambda: dict(doc))

        if norm.startswith("DELETE FROM documents WHERE id = %s AND user_id = %s"):
            doc_id, user_id = params
            if doc_id in documents and documents[doc_id]["user_id"] == user_id:
                documents.pop(doc_id, None)
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("UPDATE documents SET status = 'pending' WHERE id = %s"):
            doc_id, user_id = params
            if doc_id in documents and documents[doc_id]["user_id"] == user_id:
                documents[doc_id]["status"] = "pending"
            return SimpleNamespace(fetchone=lambda: None)

        # --- Entries ---
        if "SELECT id, amount, status, issued_on, paid_on FROM entries" in norm:
            match = next(
                (
                    e
                    for e in entries.values()
                    if e["user_id"] == params["user_id"]
                    and e["direction"] == params["direction"]
                    and e["currency"] == params["currency"]
                    and e["counterparty"].lower() == params["counterparty"].lower()
                    and (e.get("reference") or "").lower() == (params.get("reference") or "").lower()
                ),
                None,
            )
            return SimpleNamespace(fetchone=lambda: dict(match) if match else None)

        if norm.startswith("INSERT INTO entries"):
            row = {
                "subscription_id": None,
                "billing_period_date": None,
                **dict(params),
            }
            entries[row["id"]] = row
            return SimpleNamespace(fetchone=lambda: dict(row))

        if "SELECT id, COALESCE(paid_on, issued_on) AS period_date FROM entries" in norm:
            user_id, cp = params
            rows = [
                {"id": e["id"], "period_date": e.get("paid_on") or e["issued_on"]}
                for e in entries.values()
                if e["user_id"] == user_id
                and e.get("subscription_id") is None
                and e["counterparty"].lower() == cp.lower()
            ]
            rows.sort(key=lambda r: (r["period_date"], str(r["id"])))
            return SimpleNamespace(fetchall=lambda: rows)

        if norm.startswith("UPDATE entries SET status = 'paid'"):
            paid_on, issued_on, eid, user_id = params
            e = entries.get(eid)
            if e and e["user_id"] == user_id:
                e.update(status="paid", paid_on=paid_on, issued_on=min(e["issued_on"], issued_on))
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("SELECT subscription_id, billing_period_date FROM entries WHERE id"):
            e = entries.get(params[0])
            row = (
                {"subscription_id": e.get("subscription_id"),
                 "billing_period_date": e.get("billing_period_date")}
                if e and e["user_id"] == params[1]
                else None
            )
            return SimpleNamespace(fetchone=lambda: row)

        if norm.startswith("SELECT billing_period_date FROM entries WHERE id = %s AND user_id = %s"):
            e = entries.get(params[0])
            row = {"billing_period_date": e.get("billing_period_date")} if e else None
            return SimpleNamespace(fetchone=lambda: row)

        if norm.startswith("UPDATE entries SET subscription_id = %s, billing_period_date = %s"):
            sub_id, period_date, eid, user_id = params
            e = entries.get(eid)
            if e and e["user_id"] == user_id:
                e["subscription_id"] = sub_id
                e["billing_period_date"] = period_date
            return SimpleNamespace(fetchone=lambda: None)

        if "FROM entries e JOIN documents d ON d.id = e.document_id WHERE e.subscription_id = %s" in norm:
            sub_id, user_id = params
            linked = []
            for e in entries.values():
                if e["user_id"] == user_id and e.get("subscription_id") == sub_id:
                    d = documents[e["document_id"]]
                    linked.append(
                        {
                            "id": e["id"],
                            "document_id": e["document_id"],
                            "filename": d["filename"],
                            "media_type": d["media_type"],
                            "source_label": d.get("source_label"),
                        }
                    )
            return SimpleNamespace(fetchall=lambda: linked)

        if "FROM entries e JOIN documents d ON d.id = e.document_id WHERE e.id = %s" in norm:
            eid, user_id = params
            e = entries.get(eid)
            if not e or e["user_id"] != user_id:
                return SimpleNamespace(fetchone=lambda: None)
            d = documents[e["document_id"]]
            return SimpleNamespace(
                fetchone=lambda: {
                    "id": e["id"],
                    "document_id": e["document_id"],
                    "direction": e["direction"],
                    "currency": e["currency"],
                    "counterparty": e["counterparty"],
                    "reference": e.get("reference"),
                    "filename": d["filename"],
                    "media_type": d["media_type"],
                    "source_label": d.get("source_label"),
                    "draft": d.get("draft"),
                    "sha256": d.get("sha256"),
                }
            )

        if norm.startswith("DELETE FROM entries WHERE subscription_id = %s AND user_id = %s"):
            sub_id, user_id = params
            for eid in [
                k
                for k, v in entries.items()
                if v["user_id"] == user_id and v.get("subscription_id") == sub_id
            ]:
                entries.pop(eid, None)
            return SimpleNamespace(fetchone=lambda: None)

        if norm.startswith("DELETE FROM entries WHERE id = %s AND user_id = %s"):
            eid, user_id = params
            if eid in entries and entries[eid]["user_id"] == user_id:
                entries.pop(eid, None)
            return SimpleNamespace(fetchone=lambda: None)

        if "GROUPING SETS" in norm:
            totals = emulate_summary_totals(sql, params, list(entries.values()))
            return SimpleNamespace(fetchall=lambda: totals)

        if "WITH monthly AS" in norm:
            user_id = params["user_id"]
            start = params["start"]
            end = params["end"]
            cat = params.get("category")
            out = []
            for e in entries.values():
                if e["user_id"] != user_id:
                    continue
                if cat is not None and e["category"].lower() != cat.lower():
                    continue
                paid_on = e.get("paid_on")
                issued_on = e["issued_on"]
                is_cash = paid_on is not None and start <= paid_on <= end
                is_unpaid = issued_on <= end and (paid_on is None or paid_on > end)
                if not (is_cash or is_unpaid):
                    continue
                sub = subs.get(e.get("subscription_id")) if e.get("subscription_id") else None
                out.append(
                    {
                        **e,
                        "sub_cadence_unit": sub["cadence_unit"] if sub else None,
                        "sub_cadence_interval": sub["cadence_interval"] if sub else None,
                        "sub_billing_day": sub["billing_day"] if sub else None,
                        "sub_billing_month": sub["billing_month"] if sub else None,
                        "cash": is_cash,
                        "unpaid": is_unpaid,
                    }
                )
            out.sort(key=lambda r: (r.get("paid_on") or r["issued_on"], str(r["id"])), reverse=True)
            return SimpleNamespace(fetchall=lambda: out)

        return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])

    return execute, documents, entries, subs, locks


def test_schema_sql_defines_subscriptions_table_and_entry_columns():
    schema_sql = Path(db.__file__).with_name("schema.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS subscriptions" in schema_sql
    assert "CREATE INDEX IF NOT EXISTS subscriptions_user_status_next" in schema_sql
    assert "CREATE INDEX IF NOT EXISTS subscriptions_user_counterparty" in schema_sql
    assert "ADD COLUMN IF NOT EXISTS subscription_id uuid REFERENCES subscriptions (id)" in schema_sql
    assert "ADD COLUMN IF NOT EXISTS billing_period_date date" in schema_sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS entries_subscription_period_key" in schema_sql
    assert "CREATE INDEX IF NOT EXISTS entries_user_subscription" in schema_sql


def test_cadence_math_clamping_quarterly_yearly_and_formatting():
    # Monthly day-31 clamping across Feb (common & leap year) and Apr with ZERO drift
    d = date(2026, 1, 31)
    d = subscriptions.next_occurrence(d, "month", 1, billing_day=31)
    assert d == date(2026, 2, 28)
    d = subscriptions.next_occurrence(d, "month", 1, billing_day=31)
    assert d == date(2026, 3, 31)
    d = subscriptions.next_occurrence(d, "month", 1, billing_day=31)
    assert d == date(2026, 4, 30)
    d = subscriptions.next_occurrence(d, "month", 1, billing_day=31)
    assert d == date(2026, 5, 31)

    assert subscriptions.next_occurrence(date(2028, 1, 31), "month", 1, billing_day=31) == date(
        2028, 2, 29
    )
    assert subscriptions.next_occurrence(date(2028, 2, 29), "month", 1, billing_day=31) == date(
        2028, 3, 31
    )

    # Every 3 months
    q = date(2026, 1, 15)
    assert subscriptions.next_occurrence(q, "month", 3, billing_day=15) == date(2026, 4, 15)
    assert subscriptions.next_occurrence(date(2026, 10, 15), "month", 3, billing_day=15) == date(
        2027, 1, 15
    )

    # Yearly "every 4th of October"
    assert subscriptions.first_occurrence(
        date(2026, 12, 14), "year", 1, billing_day=4, billing_month=10
    ) == date(2027, 10, 4)
    assert subscriptions.first_occurrence(
        date(2026, 10, 4), "year", 1, billing_day=4, billing_month=10
    ) == date(2026, 10, 4)
    assert subscriptions.first_occurrence(
        date(2026, 3, 1), "year", 1, billing_day=4, billing_month=10
    ) == date(2026, 10, 4)
    assert subscriptions.next_occurrence(
        date(2026, 10, 4), "year", 1, billing_day=4, billing_month=10
    ) == date(2027, 10, 4)

    # Leap-day yearly clamping
    assert subscriptions.next_occurrence(
        date(2024, 2, 29), "year", 1, billing_day=29, billing_month=2
    ) == date(2025, 2, 28)
    assert subscriptions.next_occurrence(
        date(2027, 2, 28), "year", 1, billing_day=29, billing_month=2
    ) == date(2028, 2, 29)

    # Daily & weekly
    assert subscriptions.next_occurrence(date(2026, 5, 1), "day", 10) == date(2026, 5, 11)
    assert subscriptions.next_occurrence(date(2026, 5, 1), "week", 2) == date(2026, 5, 15)

    # Labels & natural schedule summaries
    assert subscriptions.format_cadence_label("month", 1, 15) == "Monthly"
    assert subscriptions.format_cadence_label("month", 3, 9) == "Every 3 months"
    assert subscriptions.format_cadence_label("year", 1, 4, 10) == "Yearly · Oct 4"
    assert subscriptions.format_cadence_label("week", 2) == "Every 2 weeks"
    assert subscriptions.format_cadence_label("day", 1) == "Daily"

    assert (
        subscriptions.format_schedule_summary("year", 1, 4, 10)
        == "Charged every 4th of October"
    )
    assert (
        subscriptions.format_schedule_summary("month", 1, 1)
        == "Charged monthly on the 1st"
    )
    assert (
        subscriptions.format_schedule_summary("month", 3, 9)
        == "Charged every 3 months on the 9th"
    )

    # Run-rate normalization
    assert subscriptions.monthly_equivalent_amount(Decimal("17.99"), "month", 1) == Decimal("17.99")
    assert subscriptions.monthly_equivalent_amount(Decimal("195.00"), "month", 3) == Decimal("65.00")
    assert subscriptions.monthly_equivalent_amount(Decimal("120.00"), "year", 1) == Decimal("10.00")
    assert subscriptions.monthly_equivalent_amount(Decimal("12.00"), "week", 1) == Decimal("52.00")
    assert subscriptions.monthly_equivalent_amount(Decimal("1.00"), "day", 1) == Decimal("30.44")
    assert subscriptions.annual_equivalent_amount(Decimal("100.00"), "year", 1) == Decimal("100.00")
    assert subscriptions.annual_equivalent_amount(Decimal("195.00"), "month", 3) == Decimal("780.00")


def test_recurring_detector_guards_fixture_invoice_and_parses_explicit_schedules():
    # Must NOT flag examples/hosting-invoice.txt ("Description: Monthly hosting for studio website")
    hosting_invoice = (
        Path(__file__).resolve().parents[3] / "examples" / "hosting-invoice.txt"
    ).read_text()
    assert detect_recurring_metadata(hosting_invoice)["is_recurring"] is False

    # Explicit Recurring: no disables detection even if phrase appears
    explicit_no = "Recurring: no\nBilled monthly on the 15th\n"
    assert detect_recurring_metadata(explicit_no)["is_recurring"] is False

    # Explicit headers
    hdr = detect_recurring_metadata(
        "Recurring: yes\nCadence: every 3 months\nBilling day: 9\nAmount: 195.00\n"
    )
    assert hdr == {
        "is_recurring": True,
        "cadence_unit": "month",
        "cadence_interval": 3,
        "billing_day": 9,
        "billing_month": None,
    }

    # Natural yearly phrase ("Charged every 4th of October")
    oct4 = detect_recurring_metadata(
        "Domain Registry\nCharged every 4th of October\nTotal: 24.00 USD\n"
    )
    assert oct4 == {
        "is_recurring": True,
        "cadence_unit": "year",
        "cadence_interval": 1,
        "billing_day": 4,
        "billing_month": 10,
    }

    # Natural monthly auto-renew phrase with anchor fallback
    auto = detect_recurring_metadata(
        "Figma Pro Seat\nAuto-renews monthly\nTotal: 15.00 USD\n",
        reference_date=date(2026, 5, 19),
    )
    assert auto == {
        "is_recurring": True,
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 19,
        "billing_month": None,
    }


def test_idempotent_auto_materialization_overview_deduction_and_synthetic_doc_handling():
    execute, documents, entries, subs, locks = _make_subscription_memory_store()
    pool = _fake_pool(execute)
    s3_store: dict[str, bytes] = {}
    originals = SimpleNamespace(
        put=lambda digest, data, _mt, **_kwargs: s3_store.__setitem__(digest, data),
        get=lambda digest, **_kwargs: s3_store[digest],
    )
    notes: list[subscriptions.CycleNote] = []

    with pool.connection() as conn:
        created = subscriptions.create_subscription(
            conn,
            SubscriptionCreate(
                counterparty="Figma",
                description="Figma Professional design seat",
                category="software",
                amount=Decimal("20.00"),
                currency="EUR",  # 21.60 USD
                cadence_unit="month",
                cadence_interval=1,
                billing_day=15,
                start_on=date(2026, 9, 15),
            ),
            currency="USD",
            today=date(2026, 12, 14),
            materialize=True,
            notes=notes,
        )
        # Notes wait for the caller to commit before anything is written to S3.
        assert len(notes) == 3 and s3_store == {}
    subscriptions.store_cycle_notes(originals, notes, user_id=auth.DEMO_USER_ID)
    assert set(s3_store) == {digest for digest, _data in notes}

    sub_id = UUID(created["id"])
    # 3 due cycles materialized (Sep 15, Oct 15, Nov 15); Dec 15 is future so NOT materialized
    assert created["charge_count"] == 3
    assert created["last_charged_on"] == "2026-11-15"
    assert created["next_charge_on"] == "2026-12-15"
    assert created["base_amount"] == "21.60"
    assert created["monthly_equivalent"] == "21.60"
    assert len(entries) == 3
    assert sorted(e["paid_on"] for e in entries.values()) == [
        date(2026, 9, 15),
        date(2026, 10, 15),
        date(2026, 11, 15),
    ]
    assert f"subscriptions:materialize:{auth.DEMO_USER_ID}" in locks

    # Re-running materialization is 100% idempotent -> 0 new entries
    second_pass = subscriptions.materialize_due_subscriptions_pool(
        pool, today=date(2026, 12, 14), originals=originals
    )
    assert second_pass == 0
    assert len(entries) == 3

    # Overview for November 2026 automatically reflects the deducted charge with recurring metadata
    nov = db.summarize(pool, "2026-11", currency="USD")
    assert nov["expenses"] == "21.60"
    assert len(nov["entries"]) == 1
    nov_entry = nov["entries"][0]
    assert nov_entry["subscription_id"] == str(sub_id)
    assert nov_entry["is_recurring"] is True
    assert nov_entry["cadence_label"] == "Monthly"
    assert nov_entry["billing_period_date"] == "2026-11-15"

    # Document Vault hides auto-generated Recurring subscription notes
    with pool.connection() as conn:
        vault_docs = db.list_documents(conn)
    assert vault_docs == []
    assert len(documents) == 3  # Synthetic docs still exist for entry click-through

    # Synthetic text fallback when S3 fails on GET /api/documents/{id}/file
    def failing_s3_get(_digest):
        raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "Not found"}}, "GetObject")

    client, _ = _client_with_state(
        pool,
        originals=SimpleNamespace(put=Mock(), get=failing_s3_get),
    )
    cycle_doc_id = nov_entry["document_id"]
    preview = client.get(f"/api/documents/{cycle_doc_id}/file")
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith("text/plain")
    assert "RECURRING SUBSCRIPTION CHARGE" in preview.text
    assert "Counterparty: Figma" in preview.text
    assert "Billing cycle date: 2026-11-15" in preview.text

    # Deleting a materialized entry removes its synthetic doc cleanly (does NOT revert to pending)
    del_entry_res = client.delete(f"/api/entries/{nov_entry['id']}")
    assert del_entry_res.status_code == 200
    assert UUID(cycle_doc_id) not in documents
    assert len(entries) == 2


def test_pause_resume_cancel_end_on_and_cadence_edit_lifecycle():
    execute, documents, entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)

    with pool.connection() as conn:
        created = subscriptions.create_subscription(
            conn,
            SubscriptionCreate(
                counterparty="Netflix",
                amount=Decimal("17.99"),
                currency="USD",
                cadence_unit="month",
                cadence_interval=1,
                billing_day=10,
                start_on=date(2026, 8, 10),
            ),
            today=date(2026, 9, 15),
        )
    sub_id = UUID(created["id"])
    assert created["charge_count"] == 2  # Aug 10, Sep 10
    assert created["next_charge_on"] == "2026-10-10"

    # Pause before Oct 10 -> advancing clock to Dec 14 creates ZERO new entries, keeps 2 historical
    with pool.connection() as conn:
        paused = subscriptions.update_subscription(
            conn,
            sub_id,
            SubscriptionUpdate(status="paused"),
            today=date(2026, 10, 1),
        )
    assert paused is not None
    assert paused["status"] == "paused"
    assert paused["paused_at"] is not None

    assert (
        subscriptions.materialize_due_subscriptions_pool(pool, today=date(2026, 12, 14)) == 0
    )
    assert len(entries) == 2

    # Resume on Dec 14 -> clears paused_at and advances next_charge_on >= Dec 14 (2027-01-10)
    # so skipped Oct/Nov/Dec paused cycles are NEVER retroactively dumped!
    with pool.connection() as conn:
        resumed = subscriptions.update_subscription(
            conn,
            sub_id,
            SubscriptionUpdate(status="active"),
            today=date(2026, 12, 14),
        )
    assert resumed is not None
    assert resumed["status"] == "active"
    assert resumed["paused_at"] is None
    assert resumed["next_charge_on"] == "2027-01-10"
    assert len(entries) == 2  # Still 2!

    # Cadence change: switch to every 3 months (from last_charged_on 2026-09-10 -> 2026-12-10 < Dec 14 -> 2027-03-10)
    with pool.connection() as conn:
        quarterly = subscriptions.update_subscription(
            conn,
            sub_id,
            SubscriptionUpdate(cadence_unit="month", cadence_interval=3, amount=Decimal("48.00")),
            today=date(2026, 12, 14),
        )
    assert quarterly is not None
    assert quarterly["cadence_label"] == "Every 3 months"
    assert quarterly["monthly_equivalent"] == "16.00"
    assert quarterly["next_charge_on"] == "2027-03-10"

    # Cancel -> stops future charges even past 2027-03-10, keeps historical entries
    with pool.connection() as conn:
        cancelled = subscriptions.update_subscription(
            conn,
            sub_id,
            SubscriptionUpdate(status="cancelled"),
            today=date(2026, 12, 20),
        )
    assert cancelled is not None
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancelled_at"] is not None
    assert (
        subscriptions.materialize_due_subscriptions_pool(pool, today=date(2027, 6, 1)) == 0
    )
    assert len(entries) == 2

    # end_on auto-cancellation after billing final eligible cycle
    with pool.connection() as conn:
        limited = subscriptions.create_subscription(
            conn,
            SubscriptionCreate(
                counterparty="Gym Pass",
                amount=Decimal("40.00"),
                currency="USD",
                cadence_unit="month",
                cadence_interval=1,
                billing_day=5,
                start_on=date(2026, 10, 5),
                end_on=date(2026, 11, 20),
            ),
            today=date(2026, 12, 14),
        )
    assert limited["charge_count"] == 2  # Oct 5 and Nov 5 only (Dec 5 > end_on -> auto-cancelled!)
    assert limited["status"] == "cancelled"
    assert limited["last_charged_on"] == "2026-11-05"


def test_subscriptions_api_crud_delete_modes_and_summary_kpis():
    execute, documents, entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)
    client, _ = _client_with_state(pool)

    # Create active monthly EUR subscription due earlier this month (auto-materializes on create)
    res_1 = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Hetzner",
            "amount": "50.00",
            "currency": "EUR",  # 54.00 USD
            "cadence_unit": "month",
            "cadence_interval": 1,
            "billing_day": 1,
            "start_on": "2026-11-01",
        },
    )
    assert res_1.status_code == 201
    sub_1 = res_1.json()
    assert sub_1["category"] == "hosting"
    assert sub_1["base_amount"] == "54.00"
    assert sub_1["charge_count"] >= 1

    # Create active yearly USD subscription (every 4th of October)
    res_2 = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Cloudflare",
            "description": "Annual domain renewal",
            "amount": "120.00",
            "currency": "USD",
            "cadence_unit": "year",
            "cadence_interval": 1,
            "billing_month": 10,
            "billing_day": 4,
            "start_on": "2026-12-14",
        },
    )
    assert res_2.status_code == 201
    sub_2 = res_2.json()
    assert sub_2["cadence_label"] == "Yearly · Oct 4"
    assert sub_2["schedule_summary"] == "Charged every 4th of October"
    assert sub_2["next_charge_on"] == "2027-10-04"
    assert sub_2["monthly_equivalent"] == "10.00"

    # Create active recurring income (monthly retainer)
    res_3 = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Nordik Commerce",
            "description": "Monthly advisory retainer",
            "direction": "income",
            "category": "revenue",
            "amount": "500.00",
            "currency": "USD",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "next_charge_on": "2027-01-05",
        },
    )
    assert res_3.status_code == 201

    # GET /api/subscriptions returns accurate summary KPIs
    listed = client.get("/api/subscriptions")
    assert listed.status_code == 200
    body = listed.json()
    assert body["summary"]["active_count"] == 3
    assert body["summary"]["monthly_recurring_expenses"] == "64.00"  # 54.00 + 10.00
    assert body["summary"]["monthly_recurring_income"] == "500.00"
    assert body["summary"]["annual_recurring_expenses"] == "768.00"  # 54*12 + 120
    assert len(body["subscriptions"]) == 3

    # Query filter & status filter
    q_res = client.get("/api/subscriptions?query=cloudflare")
    assert q_res.status_code == 200
    assert [s["counterparty"] for s in q_res.json()["subscriptions"]] == ["Cloudflare"]

    # GET single & 404
    assert client.get(f"/api/subscriptions/{sub_2['id']}").status_code == 200
    assert client.get(f"/api/subscriptions/{uuid4()}").status_code == 404

    # PATCH status to paused -> status filter works while summary preserves all counts
    patched = client.patch(f"/api/subscriptions/{sub_2['id']}", json={"status": "paused"})
    assert patched.status_code == 200
    assert patched.json()["status"] == "paused"

    paused_list = client.get("/api/subscriptions?status=paused").json()
    assert len(paused_list["subscriptions"]) == 1
    assert paused_list["summary"]["active_count"] == 2
    assert paused_list["summary"]["paused_count"] == 1

    # Manual materialize endpoint
    mat_res = client.post("/api/subscriptions/materialize", json={"as_of": "2026-12-14"})
    assert mat_res.status_code == 200
    assert mat_res.json() == {"materialized_count": 0}

    # DELETE with delete_entries=false preserves historical entries
    before_entries = len(entries)
    assert before_entries >= 1
    del_keep = client.delete(f"/api/subscriptions/{sub_1['id']}?delete_entries=false")
    assert del_keep.status_code == 200
    assert del_keep.json() == {
        "deleted": True,
        "subscription_id": sub_1["id"],
        "deleted_entries": 0,
    }
    assert len(entries) == before_entries
    assert all(e["subscription_id"] is None for e in entries.values())

    # Create another due subscription and delete WITH delete_entries=true
    res_del_all = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Adobe",
            "amount": "60.00",
            "currency": "USD",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "billing_day": 2,
            "start_on": "2026-11-02",
        },
    )
    assert res_del_all.status_code == 201
    adobe_id = res_del_all.json()["id"]
    adobe_charges = res_del_all.json()["charge_count"]
    assert adobe_charges >= 1

    del_purge = client.delete(f"/api/subscriptions/{adobe_id}?delete_entries=true")
    assert del_purge.status_code == 200
    assert del_purge.json()["deleted_entries"] == adobe_charges
    assert len(entries) == before_entries

    # 404 on missing delete & 403 on cross-site write
    assert client.delete(f"/api/subscriptions/{uuid4()}").status_code == 404
    assert (
        client.post(
            "/api/subscriptions",
            json={"counterparty": "Evil", "amount": "10.00"},
            headers={"sec-fetch-site": "cross-site"},
        ).status_code
        == 403
    )


def test_document_upload_and_approval_creates_and_links_subscription(monkeypatch):
    execute, documents, entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)
    monkeypatch.setattr(search, "insert_chunks", lambda *_args: None)
    client, _ = _client_with_state(pool)

    receipt = (
        b"Direction: expense\n"
        b"Status: paid\n"
        b"Counterparty: Linear\n"
        b"Reference: LIN-2026-11\n"
        b"Description: Linear Plus workspace seat\n"
        b"Category: software\n"
        b"Amount: 24.00\n"
        b"Currency: USD\n"
        b"Issued on: 2026-11-21\n"
        b"Paid on: 2026-11-21\n"
        b"Billing cycle: every 3 months\n"
        b"Billing day: 21\n"
    )
    upload = client.post(
        "/api/documents", files={"file": ("linear-q4.txt", receipt, "text/plain")}
    )
    assert upload.status_code == 201
    doc_body = upload.json()
    assert doc_body["draft"]["is_recurring"] is True
    assert doc_body["draft"]["cadence_unit"] == "month"
    assert doc_body["draft"]["cadence_interval"] == 3
    assert doc_body["draft"]["billing_day"] == 21

    # Approve the document -> creates active subscription and links approved entry
    doc_id = doc_body["id"]
    approved = client.post(
        f"/api/documents/{doc_id}/review",
        json={"decision": "approve", "draft": doc_body["draft"]},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert len(subs) == 1
    created_sub = next(iter(subs.values()))
    assert created_sub["counterparty"] == "Linear"
    assert created_sub["source_document_id"] == UUID(doc_id)
    assert created_sub["cadence_unit"] == "month"
    assert created_sub["cadence_interval"] == 3
    assert created_sub["last_charged_on"] == date(2026, 11, 21)
    assert created_sub["next_charge_on"] == date(2027, 2, 21)

    linked_entry = next(iter(entries.values()))
    assert linked_entry["subscription_id"] == created_sub["id"]
    assert linked_entry["billing_period_date"] == date(2026, 11, 21)

    # Approving a second receipt for the same counterparty links to the EXISTING subscription
    receipt_2 = (
        b"Direction: expense\n"
        b"Status: paid\n"
        b"Counterparty: Linear\n"
        b"Reference: LIN-2027-02\n"
        b"Description: Linear Plus workspace seat renewal\n"
        b"Category: software\n"
        b"Amount: 24.00\n"
        b"Currency: USD\n"
        b"Issued on: 2027-02-21\n"
        b"Paid on: 2027-02-21\n"
        b"Billing cycle: every 3 months\n"
        b"Billing day: 21\n"
    )
    upload_2 = client.post(
        "/api/documents", files={"file": ("linear-q1.txt", receipt_2, "text/plain")}
    )
    assert upload_2.status_code == 201
    doc_2 = upload_2.json()
    approved_2 = client.post(
        f"/api/documents/{doc_2['id']}/review",
        json={"decision": "approve", "draft": doc_2["draft"]},
    )
    assert approved_2.status_code == 200
    assert len(subs) == 1
    assert created_sub["last_charged_on"] == date(2027, 2, 21)
    assert created_sub["next_charge_on"] == date(2027, 5, 21)
    assert all(e["subscription_id"] == created_sub["id"] for e in entries.values())


def test_overview_endpoint_auto_materializes_due_subscriptions_idempotently():
    execute, documents, entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)
    client, _ = _client_with_state(pool)

    # Insert an active subscription directly (unmaterialized) with a due date in November 2026
    sub_id = uuid4()
    now_ts = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    subs[sub_id] = {
        "id": sub_id,
        "user_id": auth.DEMO_USER_ID,
        "source_document_id": None,
        "direction": "expense",
        "status": "active",
        "counterparty": "Vercel",
        "description": "Vercel Pro hosting",
        "category": "hosting",
        "amount": Decimal("20.00"),
        "currency": "USD",
        "cadence_unit": "month",
        "cadence_interval": 1,
        "billing_day": 5,
        "billing_month": None,
        "start_on": date(2026, 11, 5),
        "next_charge_on": date(2026, 11, 5),
        "last_charged_on": None,
        "end_on": None,
        "paused_at": None,
        "cancelled_at": None,
        "notes": None,
        "created_at": now_ts,
        "updated_at": now_ts,
    }

    # Opening /api/overview?month=2026-11 automatically materializes the due charge and deducts it
    first = client.get("/api/overview?month=2026-11")
    assert first.status_code == 200
    body = first.json()
    assert body["expenses"] == "20.00"
    assert len(body["entries"]) == 1
    assert body["entries"][0]["subscription_id"] == str(sub_id)
    assert body["entries"][0]["is_recurring"] is True
    assert body["entries"][0]["cadence_label"] == "Monthly"

    # Re-opening /api/overview produces identical totals with zero duplicate entries
    second = client.get("/api/overview?month=2026-11")
    assert second.status_code == 200
    assert second.json()["expenses"] == "20.00"
    assert len(second.json()["entries"]) == 1


def test_subscriptions_enforce_per_user_isolation(monkeypatch):
    execute, _docs, _entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)
    client, _ = _client_with_state(pool)

    alice_id = uuid4()
    bob_id = uuid4()
    current_user = {"id": alice_id}
    monkeypatch.setattr(auth, "effective_user_id", lambda _req: current_user["id"])

    created = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Figma",
            "amount": "15.00",
            "currency": "USD",
            "cadence_unit": "month",
            "cadence_interval": 1,
            "next_charge_on": "2027-01-15",
        },
    )
    assert created.status_code == 201
    sub_id = created.json()["id"]

    # Switch to Bob -> cannot view, update, or delete Alice's subscription
    current_user["id"] = bob_id
    bob_list = client.get("/api/subscriptions")
    assert bob_list.status_code == 200
    assert bob_list.json()["subscriptions"] == []
    assert bob_list.json()["summary"]["active_count"] == 0
    assert client.get(f"/api/subscriptions/{sub_id}").status_code == 404
    assert client.patch(f"/api/subscriptions/{sub_id}", json={"status": "paused"}).status_code == 404
    assert client.delete(f"/api/subscriptions/{sub_id}").status_code == 404
    assert UUID(sub_id) in subs


def test_seed_demo_subscriptions_is_idempotent_and_backfills_entries():
    execute, documents, entries, subs, _ = _make_subscription_memory_store()
    pool = _fake_pool(execute)

    # Pre-populate a couple of matching historical demo entries
    for cp, amt, ccy, dt in (
        ("Netflix", Decimal("17.99"), "USD", date(2026, 11, 16)),
        ("Hetzner", Decimal("34.90"), "EUR", date(2026, 1, 27)),
        ("Apex Accounting", Decimal("195.00"), "GBP", date(2026, 6, 9)),
        ("Cloudflare", Decimal("120.00"), "USD", date(2026, 6, 17)),
    ):
        eid = uuid4()
        did = uuid4()
        documents[did] = {
            "id": did,
            "user_id": auth.DEMO_USER_ID,
            "filename": f"{cp.lower()}.pdf",
            "media_type": "application/pdf",
            "sha256": f"hash-{cp.lower()}",
            "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
            "status": "approved",
            "draft": {"counterparty": cp},
            "source_label": "Page 1",
            "source_text": cp,
        }
        entries[eid] = {
            "id": eid,
            "user_id": auth.DEMO_USER_ID,
            "document_id": did,
            "subscription_id": None,
            "billing_period_date": None,
            "direction": "expense",
            "status": "paid",
            "counterparty": cp,
            "reference": f"REF-{cp}",
            "description": cp,
            "category": "software",
            "amount": amt,
            "currency": ccy,
            "issued_on": dt,
            "paid_on": dt,
            "evidence": None,
        }

    with pool.connection() as conn:
        first = subscriptions.seed_demo_subscriptions(conn)
        second = subscriptions.seed_demo_subscriptions(conn)

    assert first == {"inserted_subscriptions": 7, "linked_entries": 4}
    assert second == {"inserted_subscriptions": 0, "linked_entries": 0}
    assert len(subs) == 7
    assert all(e["subscription_id"] is not None for e in entries.values())

    # Active demo subscriptions all have next_charge_on > 2026-12-14 -> 0 phantom charges on 2026-12-14
    assert (
        subscriptions.materialize_due_subscriptions_pool(pool, today=date(2026, 12, 14)) == 0
    )


def test_draft_values_confirmed_normalizes_and_clears_recurring_fields():
    base = DraftValues(
        direction="expense",
        status="paid",
        counterparty="Spotify",
        description="Music plan",
        category="entertainment",
        amount=Decimal("14.99"),
        currency="USD",
        issued_on=date(2026, 5, 18),
        paid_on=date(2026, 5, 18),
        is_recurring=True,
    )
    confirmed = base.confirmed("USD")
    assert confirmed.is_recurring is True
    assert confirmed.cadence_unit == "month"
    assert confirmed.cadence_interval == 1
    assert confirmed.billing_day == 18
    assert confirmed.billing_month is None

    yearly = base.model_copy(update={"cadence_unit": "year"}).confirmed("USD")
    assert yearly.billing_day == 18
    assert yearly.billing_month == 5

    non_recurring = base.model_copy(
        update={
            "is_recurring": False,
            "cadence_unit": "month",
            "cadence_interval": 3,
            "billing_day": 10,
            "billing_month": 4,
        }
    ).confirmed("USD")
    assert non_recurring.is_recurring is False
    assert non_recurring.cadence_unit is None
    assert non_recurring.cadence_interval is None
    assert non_recurring.billing_day is None
    assert non_recurring.billing_month is None
