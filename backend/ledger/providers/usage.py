"""Token usage accounting, cost estimates, and durable usage storage for model providers."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from psycopg.rows import tuple_row
from psycopg_pool import ConnectionPool

# List prices in USD per million tokens (input, output) for the default hosted models, as
# published by each provider in December 2026. They give an estimate for traces and the
# usage table; the provider's invoice stays authoritative. Other models are metered in
# tokens only.
PRICES_USD_PER_MTOK: dict[str, tuple[Decimal, Decimal]] = {
    "qwen-3.8-27b": (Decimal("0.99"), Decimal("1.49")),
    "gpt-6.1-terra": (Decimal("1.00"), Decimal("5.00")),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
}
_PER_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    billed_tokens: int = 0

    @classmethod
    def from_counts(
        cls,
        input_tokens: object,
        output_tokens: object,
        total_tokens: object = None,
        *,
        fallback_chars: int = 0,
    ) -> TokenUsage:
        """Build usage from provider-reported counts, ignoring anything that is not a count.

        When the provider reports nothing, ``fallback_chars`` (prompt plus reply length) is
        billed at roughly four characters per token so the budget still moves.
        """
        prompt, completion, total = (
            value if type(value) is int and value >= 0 else None
            for value in (input_tokens, output_tokens, total_tokens)
        )
        if prompt is not None or completion is not None:
            billed = (prompt or 0) + (completion or 0)
            billed = max(billed, total) if total is not None else billed
        elif total is not None:
            billed = total
        else:
            billed = max(1, fallback_chars // 4) if fallback_chars > 0 else 0
        return cls(prompt, completion, billed)


def estimate_cost_usd(model: str, usage: TokenUsage) -> tuple[Decimal, Decimal] | None:
    """Return the (input, output) USD cost of ``usage`` for ``model``, or None if unpriced."""
    prices = PRICES_USD_PER_MTOK.get(model)
    if prices is None:
        return None
    input_price, output_price = prices
    return (
        input_price * (usage.input_tokens or 0) / _PER_MILLION,
        output_price * (usage.output_tokens or 0) / _PER_MILLION,
    )


class UsageStore(Protocol):
    """Durable cumulative token usage per provider, shared across restarts and processes."""

    def load(self, provider: str) -> int: ...

    def add(
        self, provider: str, model: str, usage: TokenUsage, cost_usd: Decimal | None
    ) -> int: ...


class PostgresUsageStore:
    """Keep usage in the ``token_usage`` table, one row per provider and model."""

    def __init__(self, pool: ConnectionPool) -> None:
        self.pool = pool

    def load(self, provider: str) -> int:
        with self.pool.connection() as connection, connection.cursor(row_factory=tuple_row) as cur:
            cur.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) FROM token_usage WHERE provider = %s",
                (provider,),
            )
            row = cur.fetchone()
        return int(row[0]) if row else 0

    def add(self, provider: str, model: str, usage: TokenUsage, cost_usd: Decimal | None) -> int:
        """Add ``usage`` atomically and return the provider's new cumulative total.

        ``cost_usd`` is None for an unpriced model; its calls add tokens but no cost, so a row
        started before the model was priced still accumulates cost once it is.
        """
        with self.pool.connection() as connection, connection.cursor(row_factory=tuple_row) as cur:
            cur.execute(
                """
                INSERT INTO token_usage
                    (provider, model, input_tokens, output_tokens, total_tokens, cost_usd)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (provider, model) DO UPDATE
                SET input_tokens = token_usage.input_tokens + EXCLUDED.input_tokens,
                    output_tokens = token_usage.output_tokens + EXCLUDED.output_tokens,
                    total_tokens = token_usage.total_tokens + EXCLUDED.total_tokens,
                    cost_usd = CASE
                        WHEN EXCLUDED.cost_usd IS NULL THEN token_usage.cost_usd
                        ELSE COALESCE(token_usage.cost_usd, 0) + EXCLUDED.cost_usd
                    END,
                    updated_at = now()
                """,
                (
                    provider,
                    model,
                    usage.input_tokens or 0,
                    usage.output_tokens or 0,
                    usage.billed_tokens,
                    cost_usd,
                ),
            )
            cur.execute(
                "SELECT COALESCE(SUM(total_tokens), 0) FROM token_usage WHERE provider = %s",
                (provider,),
            )
            row = cur.fetchone()
        return int(row[0]) if row else 0
