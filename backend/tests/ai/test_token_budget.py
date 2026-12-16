"""Token budgets survive restarts through a usage store and apply to every hosted provider."""

from __future__ import annotations

import json
import logging
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import psycopg
import pytest

from ledger import providers
from ledger.config import Settings
from ledger.providers import (
    AnthropicProvider,
    CerebrasProvider,
    OpenAIProvider,
    TokenBudgetExceededError,
    TokenUsage,
    build_provider,
)
from ledger.providers.usage import estimate_cost_usd


class MemoryUsageStore:
    """Stands in for the token_usage table: totals outlive any one provider instance."""

    def __init__(self) -> None:
        self.tokens: dict[tuple[str, str], int] = {}
        self.cost: dict[tuple[str, str], Decimal | None] = {}

    def load(self, provider: str) -> int:
        return sum(total for (name, _), total in self.tokens.items() if name == provider)

    def add(self, provider: str, model: str, usage: TokenUsage, cost_usd: Decimal | None) -> int:
        key = (provider, model)
        self.tokens[key] = self.tokens.get(key, 0) + usage.billed_tokens
        previous = self.cost.get(key)
        self.cost[key] = previous if cost_usd is None else (previous or Decimal(0)) + cost_usd
        return self.load(provider)


def _cerebras_reply(prompt_tokens: int, completion_tokens: int) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps({"answer": "Done.", "citations": []})}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )


def test_cerebras_budget_survives_a_restart_through_the_usage_store(monkeypatch):
    post = Mock(return_value=_cerebras_reply(1_000_000, 500_000))
    monkeypatch.setattr(httpx, "post", post)
    store = MemoryUsageStore()

    first = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=1_500_000)
    first.attach_usage_store(store)
    assert first.converse("hey", is_casual=True).answer == "Done."
    assert store.load("cerebras") == 1_500_000

    restarted = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=1_500_000)
    assert restarted.tokens_used == 0
    restarted.attach_usage_store(store)
    assert restarted.tokens_used == 1_500_000
    with pytest.raises(TokenBudgetExceededError, match=r"Cerebras token budget limit \(1,500,000"):
        restarted.converse("again", is_casual=True)
    assert post.call_count == 1


def test_request_that_cannot_fit_the_remaining_budget_is_refused_before_sending(monkeypatch):
    post = Mock(return_value=_cerebras_reply(10, 10))
    monkeypatch.setattr(httpx, "post", post)
    model = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=2_000)

    with pytest.raises(TokenBudgetExceededError):
        model.converse("hey", is_casual=True)
    assert post.call_count == 0


def test_in_flight_reservations_count_against_the_budget():
    model = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=10_000)
    with model._reserve_tokens(6_000):
        with pytest.raises(TokenBudgetExceededError):
            with model._reserve_tokens(6_000):
                pass
    with model._reserve_tokens(6_000):
        pass


def _openai_with_usage(model: OpenAIProvider, input_tokens: int, output_tokens: int) -> Mock:
    parse = Mock(
        return_value=SimpleNamespace(
            output_parsed=providers.Narrative(answer="Ok.", citations=[]),
            usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
        )
    )
    model.client = SimpleNamespace(responses=SimpleNamespace(parse=parse))
    return parse


def test_openai_usage_is_metered_priced_and_capped():
    store = MemoryUsageStore()
    model = OpenAIProvider("sk-test", "gpt-6.1-terra", token_limit=4_000)
    model.attach_usage_store(store)
    parse = _openai_with_usage(model, 1_000, 500)

    model.converse("hi", is_casual=True)

    assert model.tokens_used == 1_500
    assert store.tokens[("openai", "gpt-6.1-terra")] == 1_500
    assert store.cost[("openai", "gpt-6.1-terra")] == Decimal("0.0035")
    with pytest.raises(TokenBudgetExceededError, match="OpenAI token budget"):
        model.converse("hi again", is_casual=True)
    assert parse.call_count == 1


def test_anthropic_usage_is_metered_and_unpriced_models_record_no_cost():
    store = MemoryUsageStore()
    model = AnthropicProvider("sk-ant-test", "claude-custom")
    model.attach_usage_store(store)
    model.client = SimpleNamespace(
        messages=SimpleNamespace(
            parse=Mock(
                return_value=SimpleNamespace(
                    parsed_output=providers.Narrative(answer="Ok.", citations=[]),
                    usage=SimpleNamespace(input_tokens=200, output_tokens=50),
                )
            )
        )
    )

    model.converse("hi", is_casual=True)

    assert store.tokens[("anthropic", "claude-custom")] == 250
    assert store.cost[("anthropic", "claude-custom")] is None


def test_cost_estimates_use_list_prices_per_million_tokens():
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=1_000_000, billed_tokens=2_000_000)
    assert estimate_cost_usd("gpt-6.1-terra", usage) == (Decimal("1.00"), Decimal("5.00"))
    assert estimate_cost_usd("unknown-model", usage) is None


def test_unavailable_usage_store_is_logged_and_budget_stays_in_memory(caplog):
    class BrokenStore(MemoryUsageStore):
        def load(self, provider: str) -> int:
            raise psycopg.OperationalError("relation token_usage does not exist")

    model = CerebrasProvider("csk-test", "qwen-3.8-27b")
    with caplog.at_level(logging.ERROR, logger="ledger.providers.base"):
        model.attach_usage_store(BrokenStore())
    assert model.usage_store is None
    assert "token usage could not be loaded" in caplog.text


@pytest.mark.parametrize("provider_name", ["openai", "anthropic"])
def test_llm_max_tokens_caps_openai_and_anthropic(provider_name):
    settings = Settings(
        _env_file=None,
        llm_provider=provider_name,
        openai_api_key="sk-test",
        anthropic_api_key="sk-ant-test",
        llm_max_tokens=5_000,
    )

    assert build_provider(settings).token_limit == 5_000
    uncapped = settings.model_copy(update={"llm_max_tokens": None})
    assert build_provider(uncapped).token_limit is None
