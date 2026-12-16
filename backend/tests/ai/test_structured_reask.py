"""Malformed structured replies are re-asked once before lenient coercion."""

from __future__ import annotations

import json
from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest

from ledger import providers
from ledger.circuit_breaker import CircuitOpenError
from ledger.providers import (
    CerebrasProvider,
    ModelError,
    ModelProvider,
    Narrative,
    OllamaProvider,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.schemas import DraftValues

VALID_DRAFT = {
    "direction": "expense",
    "status": "paid",
    "counterparty": "Acorn Hosting",
    "reference": None,
    "description": "Monthly hosting",
    "category": "hosting",
    "amount": "120.50",
    "currency": "EUR",
    "issued_on": "2026-05-08",
    "paid_on": "2026-05-09",
    "evidence": "Total: 120,50",
    "is_recurring": False,
    "cadence_unit": None,
    "cadence_interval": None,
    "billing_day": None,
    "billing_month": None,
}


def _ollama_reply(content: object) -> httpx.Response:
    return httpx.Response(
        200,
        json={"message": {"content": content}},
        request=httpx.Request("POST", "http://ollama:11434/api/chat"),
    )


def test_valid_reply_is_accepted_without_a_second_call(monkeypatch):
    post = Mock(return_value=_ollama_reply(json.dumps(VALID_DRAFT)))
    monkeypatch.setattr(providers.httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    assert model.extract("Acorn Hosting invoice").amount == Decimal("120.50")
    assert post.call_count == 1
    assert model.structured_outcomes == {"valid": 1}


def test_schema_miss_is_reasked_with_the_validation_error(monkeypatch):
    post = Mock(
        side_effect=[
            _ollama_reply(json.dumps({**VALID_DRAFT, "amount": "-120,50", "currency": "€"})),
            _ollama_reply(json.dumps(VALID_DRAFT)),
        ]
    )
    monkeypatch.setattr(providers.httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    draft = model.extract("Acorn Hosting invoice")

    assert (draft.amount, draft.currency, draft.direction) == (Decimal("120.50"), "EUR", "expense")
    assert model.structured_outcomes == {"reasked": 1}
    retry_messages = post.call_args_list[1].kwargs["json"]["messages"]
    assert [message["role"] for message in retry_messages] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    assert "-120,50" in retry_messages[2]["content"]
    assert "amount" in retry_messages[3]["content"]
    assert "currency" in retry_messages[3]["content"]


def test_second_miss_falls_back_to_lenient_coercion_and_records_it(monkeypatch):
    messy = {**VALID_DRAFT, "direction": "bill", "status": "unpaid", "currency": "€"}
    post = Mock(side_effect=[_ollama_reply(json.dumps(messy)), _ollama_reply(json.dumps(messy))])
    monkeypatch.setattr(providers.httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    draft = model.extract("Acorn Hosting invoice")

    assert (draft.direction, draft.status, draft.currency) == ("expense", "open", "EUR")
    assert draft.paid_on is None
    assert model.structured_outcomes == {"coerced": 1}
    assert post.call_count == 2


def test_unusable_replies_raise_model_error_after_one_reask(monkeypatch):
    post = Mock(return_value=_ollama_reply("I cannot help with that."))
    monkeypatch.setattr(providers.httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    with pytest.raises(ModelError, match="invalid structured response"):
        model.converse("hi", is_casual=True)
    assert post.call_count == 2
    assert not model.structured_outcomes


def test_timed_out_reask_falls_back_to_the_first_reply(monkeypatch):
    messy = {**VALID_DRAFT, "amount": "120,50", "currency": "€"}
    post = Mock(side_effect=[_ollama_reply(json.dumps(messy)), httpx.ReadTimeout("slow model")])
    monkeypatch.setattr(providers.httpx, "post", post)
    model = OllamaProvider("http://ollama:11434", "qwen3.5:4b")

    draft = model.extract("Acorn Hosting invoice")

    assert (draft.amount, draft.currency) == (Decimal("120.50"), "EUR")
    assert model.structured_outcomes == {"coerced": 1}
    assert post.call_count == 2


def _cerebras_reply(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
        },
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )


def test_rate_limited_cerebras_reask_falls_back_to_the_first_reply(monkeypatch):
    rate_limited = httpx.Response(
        429,
        headers={"retry-after": "3"},
        request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
    )
    messy = {"answer": " You spent EUR 120.50. ", "citations": ["1"], "note": "extra"}
    post = Mock(side_effect=[_cerebras_reply(json.dumps(messy)), rate_limited])
    monkeypatch.setattr(providers.httpx, "post", post)
    model = CerebrasProvider("csk-test", "qwen-3.8-27b")

    reply = model.converse("how much?", is_casual=True)

    assert reply == Narrative(answer="You spent EUR 120.50.", citations=[])
    assert model.structured_outcomes == {"coerced": 1}
    assert post.call_count == 2


class _ScriptedProvider(ModelProvider):
    """Answers the first request with ``first`` and fails the re-ask with ``failure``."""

    def __init__(self, first: str, failure: Exception) -> None:
        super().__init__("scripted")
        self.replies: list[str | Exception] = [first, failure]

    def structured(self, schema, system, text):
        def complete(conversation):
            reply = self.replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return self._structured_from_text(schema, [{"role": "user", "content": text}], complete)


REASK_FAILURES = [
    ModelError("The model could not complete the request.", transient=True),
    ProviderRateLimitError("Rate limit reached.", retry_after=3),
    TokenBudgetExceededError("Token budget reached."),
    CircuitOpenError("scripted", retry_after=30),
]


@pytest.mark.parametrize("failure", REASK_FAILURES, ids=lambda error: type(error).__name__)
def test_any_failed_reask_keeps_a_coercible_first_reply(failure):
    messy = json.dumps({**VALID_DRAFT, "direction": "bill", "currency": "€"})
    model = _ScriptedProvider(messy, failure)

    draft = model.structured(DraftValues, "system", "invoice")

    assert (draft.direction, draft.currency) == ("expense", "EUR")
    assert model.structured_outcomes == {"coerced": 1}


@pytest.mark.parametrize("failure", REASK_FAILURES, ids=lambda error: type(error).__name__)
def test_failed_reask_after_an_unusable_reply_raises_the_reask_failure(failure):
    model = _ScriptedProvider("I cannot help with that.", failure)

    with pytest.raises(type(failure)) as raised:
        model.structured(Narrative, "system", "hi")
    assert raised.value is failure
    assert not model.structured_outcomes


def test_cerebras_reasks_inside_the_same_budget(monkeypatch):
    def reply(content: str) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10},
            },
            request=httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions"),
        )

    post = Mock(
        side_effect=[
            reply(json.dumps({"answer": "", "citations": []})),
            reply(json.dumps({"answer": "Fixed.", "citations": []})),
        ]
    )
    monkeypatch.setattr(providers.httpx, "post", post)
    model = CerebrasProvider("csk-test", "qwen-3.8-27b")

    assert model.converse("hi", is_casual=True) == Narrative(answer="Fixed.", citations=[])
    assert model.tokens_used == 220
    assert model.structured_outcomes == {"reasked": 1}


def test_unclosed_think_block_is_not_mined_for_json():
    assert providers._strip_json_wrappers('<think>maybe {"answer": "leak"}') == ""
    assert providers._strip_json_wrappers('{"answer": "ok"}<think>trailing') == '{"answer": "ok"}'
