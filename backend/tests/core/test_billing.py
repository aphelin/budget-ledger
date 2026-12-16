"""Due subscription cycles are billed on a timer and on request, never by a read."""

import asyncio
import threading
from contextlib import nullcontext, suppress
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from ledger import api, subscriptions
from ledger.approval import ApprovalFlow
from ledger.config import Settings
from ledger.services import recurring
from tests.core.test_adversarial_regressions import _build_client, _fake_pool

READS = (
    "/api/overview",
    "/api/overview?month=2026-11&materialize=true",
    "/api/overview?start_date=2026-11-01&end_date=2026-11-30",
    "/api/overview?start_month=2026-10&end_month=2026-11",
    "/api/subscriptions",
    "/api/documents",
    "/api/budgets",
    "/api/categories",
    "/api/meta",
)


def test_reads_take_no_billing_lock_and_write_nothing():
    statements: list[str] = []

    def execute(sql, _params=None):
        statements.append(" ".join(sql.split()))
        row = {"count": 0, "total_entries": 0, "total_documents": 0} if "count(*)" in sql else None
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: row)

    client, _app = _build_client(pool=_fake_pool(execute))

    for path in READS:
        assert client.get(path).status_code == 200, path

    assert statements
    writes = [sql for sql in statements if sql.split()[0] in ("INSERT", "UPDATE", "DELETE")]
    assert writes == []
    assert not any("pg_advisory" in sql for sql in statements)


def _billing_pool(users, *, locked=True):
    statements: list[str] = []

    def execute(sql, _params=None):
        statements.append(sql)
        if "pg_try_advisory_xact_lock" in sql:
            return SimpleNamespace(fetchone=lambda: {"locked": locked})
        return SimpleNamespace(fetchall=lambda: [{"user_id": user} for user in users])

    return _fake_pool(execute), statements


def test_scheduled_billing_bills_every_due_user_and_survives_one_failure(monkeypatch, caplog):
    users = [uuid4(), uuid4(), uuid4()]
    pool, _statements = _billing_pool(users)
    billed: list = []

    def bill(_pool, *, user_id, originals, today):
        assert (originals, today) == ("originals", date(2026, 12, 16))
        if user_id == users[1]:
            raise psycopg.OperationalError("connection lost")
        billed.append(user_id)
        return 2

    monkeypatch.setattr(subscriptions, "materialize_due_subscriptions_pool", bill)

    assert recurring.bill_all_users(pool, "originals", today=date(2026, 12, 16)) == 4
    assert billed == [users[0], users[2]]
    assert f"Could not bill the due subscription cycles of user {users[1]}" in caplog.text


def test_scheduled_billing_skips_a_run_another_process_is_doing(monkeypatch):
    pool, statements = _billing_pool([uuid4()], locked=False)

    def refuse(*_args, **_kwargs):
        raise AssertionError("A second process must not bill the same cycles.")

    monkeypatch.setattr(subscriptions, "materialize_due_subscriptions_pool", refuse)

    assert recurring.bill_all_users(pool, "originals") == 0
    assert len(statements) == 1


def test_the_billing_timer_keeps_running_after_a_failed_run(monkeypatch, caplog):
    runs: list[tuple] = []

    def bill(pool, originals):
        runs.append((pool, originals))
        if len(runs) == 1:
            raise psycopg.OperationalError("the database is restarting")
        return 0

    monkeypatch.setattr(api, "bill_all_users", bill)
    monkeypatch.setattr(api, "BILLING_INTERVAL_SECONDS", 0)

    async def run_three_times():
        timer = asyncio.create_task(api._bill_due_subscriptions("pool", "originals"))
        while len(runs) < 3:
            await asyncio.sleep(0.01)
        timer.cancel()
        with suppress(asyncio.CancelledError):
            await timer

    asyncio.run(asyncio.wait_for(run_three_times(), timeout=5))

    assert runs[:3] == [("pool", "originals")] * 3
    assert "Scheduled subscription billing failed." in caplog.text


class _UsageStore:
    def __init__(self, _pool):
        pass

    def load(self, _provider):
        return 0


class _Originals:
    def __init__(self, _settings):
        pass

    def ensure_bucket(self):
        pass

    def close(self):
        pass


def test_the_api_bills_due_cycles_as_soon_as_it_starts(monkeypatch):
    started = threading.Event()
    pool = SimpleNamespace(connection=lambda: nullcontext())

    def bill(billed_pool, originals):
        assert billed_pool is pool and isinstance(originals, _Originals)
        started.set()
        return 0

    monkeypatch.setattr(api, "bill_all_users", bill)
    monkeypatch.setattr(api, "_open_pool", lambda _settings: nullcontext(pool))
    monkeypatch.setattr(
        api, "_prepare_database", lambda _pool, _settings: ApprovalFlow(InMemorySaver())
    )
    monkeypatch.setattr(api, "PostgresUsageStore", _UsageStore)
    monkeypatch.setattr(api, "Originals", _Originals)

    with TestClient(api.create_app(Settings(_env_file=None, llm_provider="fixture"))):
        assert started.wait(timeout=5)
