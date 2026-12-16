"""PostgresUsageStore against a real PostgreSQL database.

Skipped unless LEDGER_TEST_DATABASE_URL is set.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from psycopg_pool import ConnectionPool

from ledger import providers
from ledger.providers import CerebrasProvider, PostgresUsageStore, TokenUsage

DATABASE_URL = os.environ.get("LEDGER_TEST_DATABASE_URL")
# Same definition as the token_usage table in ledger/migrations/0001_initial.sql.
TOKEN_USAGE_DDL = """
CREATE TABLE token_usage (
    provider text NOT NULL,
    model text NOT NULL,
    input_tokens bigint NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens bigint NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    total_tokens bigint NOT NULL DEFAULT 0 CHECK (total_tokens >= 0),
    cost_usd numeric(14, 6),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (provider, model)
)
"""


@pytest.fixture
def pool():
    if not DATABASE_URL:
        pytest.skip("LEDGER_TEST_DATABASE_URL is not set")
    schema = f"usage_test_{uuid4().hex}"
    with ConnectionPool(DATABASE_URL, min_size=1, max_size=2, open=True) as admin:
        with admin.connection() as connection:
            connection.execute(f'CREATE SCHEMA "{schema}"')
        try:
            with ConnectionPool(
                DATABASE_URL,
                min_size=1,
                max_size=2,
                open=True,
                kwargs={"options": f"-c search_path={schema}"},
            ) as scoped:
                with scoped.connection() as connection:
                    connection.execute(TOKEN_USAGE_DDL)
                yield scoped
        finally:
            with admin.connection() as connection:
                connection.execute(f'DROP SCHEMA "{schema}" CASCADE')


def test_usage_accumulates_per_provider_and_model(pool):
    store = PostgresUsageStore(pool)
    assert store.load("cerebras") == 0

    assert store.add("cerebras", "qwen-3.8-27b", TokenUsage(100, 20, 120), Decimal("0.0001")) == 120
    assert store.add("cerebras", "qwen-3.8-27b", TokenUsage(10, 5, 15), Decimal("0.0002")) == 135
    assert store.add("cerebras", "gpt-oss-120b", TokenUsage(None, None, 40), None) == 175
    assert store.add("openai", "gpt-6.1-terra", TokenUsage(1, 1, 2), Decimal("0.00001")) == 2

    assert store.load("cerebras") == 175
    with pool.connection() as connection:
        rows = connection.execute(
            "SELECT model, input_tokens, output_tokens, total_tokens, cost_usd FROM token_usage "
            "WHERE provider = 'cerebras' ORDER BY model"
        ).fetchall()
    assert rows == [
        ("gpt-oss-120b", 0, 0, 40, None),
        ("qwen-3.8-27b", 110, 25, 135, Decimal("0.000300")),
    ]


def test_cost_starts_accumulating_once_a_model_is_priced(pool):
    store = PostgresUsageStore(pool)
    store.add("ollama", "qwen3.5:4b", TokenUsage(100, 20, 120), None)
    store.add("ollama", "qwen3.5:4b", TokenUsage(10, 5, 15), Decimal("0.0002"))
    store.add("ollama", "qwen3.5:4b", TokenUsage(1, 1, 2), None)
    store.add("ollama", "qwen3.5:4b", TokenUsage(10, 5, 15), Decimal("0.0003"))

    with pool.connection() as connection:
        row = connection.execute(
            "SELECT total_tokens, cost_usd FROM token_usage WHERE provider = 'ollama'"
        ).fetchone()
    assert row == (152, Decimal("0.000500"))


def test_cerebras_budget_survives_a_restart(pool, monkeypatch):
    reply = httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps({"answer": "Done.", "citations": []})}}],
            "usage": {"prompt_tokens": 1_000_000, "completion_tokens": 500_000},
        },
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )
    monkeypatch.setattr(httpx, "post", Mock(return_value=reply))

    before = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=1_500_000)
    before.attach_usage_store(PostgresUsageStore(pool))
    before.converse("hey", is_casual=True)

    after = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=1_500_000)
    after.attach_usage_store(PostgresUsageStore(pool))
    assert after.tokens_used == 1_500_000
    with pytest.raises(providers.TokenBudgetExceededError):
        after.converse("again", is_casual=True)
