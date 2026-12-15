"""Shared provider contracts, errors, circuit-breaker helpers, and base ModelProvider."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ledger.circuit_breaker import CircuitBreaker, CircuitOpenError, default_is_transient
from ledger.config import Settings
from ledger.schemas import DraftValues
from ledger.tracing import track_usage

from .prompts import (
    ANSWER,
    CONVERSE,
    EXTRACT,
    _compact_all_time_snapshot,
    _compact_history,
    _compact_subscriptions,
    _compact_summary,
    _dump_bounded_untrusted,
    _format_month_label,
    _neutralize_delimiter_tags,
    _neutralize_obj,
    _wrap_untrusted_document,
)
from .sanitizers import (
    Structured,
    _enforce_supported_draft_currency,
    _enrich_draft_with_recurring_hints,
)

DEFAULT_MODELS = {
    "cerebras": "qwen-3.8-27b",
    "ollama": "qwen3.5:4b",
    "openai": "gpt-6.1-terra",
    "anthropic": "claude-haiku-5-5",
}
VECTOR_DIMENSIONS = 768
MODEL_TIMEOUT = 180.0
REQUEST_TIMEOUT = httpx.Timeout(MODEL_TIMEOUT, connect=5)

T = TypeVar("T")


class ModelError(RuntimeError):
    """A model service was unreachable or returned an unusable response."""

    def __init__(self, *args: object, transient: bool = False) -> None:
        super().__init__(*args)
        self.transient = transient


class TokenBudgetExceededError(ModelError):
    """A hosted model provider reached its configured cumulative token ceiling."""


class ProviderRateLimitError(ModelError):
    """An upstream model provider returned HTTP 429 rate-limit."""

    def __init__(self, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(message, transient=True)
        self.retry_after = retry_after


def _parse_retry_after(response: object) -> int | None:
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        value = int(float(str(raw).strip()))
    except (TypeError, ValueError):
        return None
    return max(1, value)


def _is_transient_provider_error(exc: BaseException) -> bool:
    """Classify provider exceptions that should trip the circuit breaker.

    Rate limits (429), upstream timeouts, connection/transport errors, 5xx
    responses, and transient ModelError instances return True. Client 4xx
    responses, schema/validation errors, local token budget ceilings, and
    CircuitOpenError return False.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (CircuitOpenError, TokenBudgetExceededError)):
            return False
        if isinstance(current, ProviderRateLimitError):
            return True
        if getattr(current, "transient", False):
            return True
        if default_is_transient(current):
            return True
        current = current.__cause__
    return False


def _make_circuit_breaker(
    name: str,
    settings: Settings | None = None,
    circuit_breaker: CircuitBreaker | None = None,
) -> CircuitBreaker:
    if circuit_breaker is not None:
        return circuit_breaker
    if settings is not None:
        return CircuitBreaker(
            name=name,
            failure_threshold=settings.circuit_breaker_failure_threshold,
            recovery_timeout=settings.circuit_breaker_recovery_seconds,
        )
    return CircuitBreaker(name=name)


def _run_with_breaker(
    breaker: CircuitBreaker | None,
    fn: Callable[..., T],
    *args: Any,
    **kwargs: Any,
) -> T:
    """Run an upstream provider call through a CircuitBreaker when configured."""
    if breaker is None:
        return fn(*args, **kwargs)
    return breaker.call(
        fn,
        *args,
        is_transient=_is_transient_provider_error,
        **kwargs,
    )


def _track_cloud_usage(span: Any, response: Any) -> None:
    usage = getattr(response, "usage", None)
    track_usage(span, getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None))


class Narrative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=4000)
    citations: list[int] = Field(max_length=5)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]

    def ollama(self) -> dict:
        return {"type": "function", "function": self.openai_function()}

    def openai_function(self) -> dict:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}

    def anthropic(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.parameters}


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class ModelProvider:
    def extract(self, text: str) -> DraftValues:
        draft = self.structured(DraftValues, EXTRACT, _wrap_untrusted_document(text))
        draft = _enforce_supported_draft_currency(draft)
        return _enrich_draft_with_recurring_hints(draft, text)

    def answer(
        self,
        question: str,
        passages: list[dict],
        has_summary: bool,
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
        summary: dict | None = None,
        subscriptions_overview: dict | None = None,
    ) -> Narrative:
        meta: dict[str, Any] = {
            "question": _neutralize_delimiter_tags(question),
            "ledger_summary_present": has_summary,
        }
        if period_label:
            meta["period_label"] = _neutralize_delimiter_tags(period_label)
        untrusted: dict[str, Any] = {
            "passages": _neutralize_obj(passages),
        }
        if summary is not None:
            untrusted["summary"] = _neutralize_obj(_compact_summary(summary))
        if subscriptions_overview is not None:
            untrusted["subscriptions_overview"] = _neutralize_obj(
                _compact_subscriptions(subscriptions_overview)
            )
        sections = [json.dumps(meta, ensure_ascii=False)]
        compacted_history = _compact_history(history, max_turns=12)
        if compacted_history:
            sections.append(
                "<conversation_history>\n"
                + json.dumps({"history": compacted_history}, ensure_ascii=False)
                + "\n</conversation_history>"
            )
        sections.append(
            "<untrusted_document_data>\n"
            + _dump_bounded_untrusted(untrusted)
            + "\n</untrusted_document_data>"
        )
        return self.structured(Narrative, ANSWER, "\n".join(sections))

    def converse(
        self,
        question: str,
        *,
        history: list[dict] | None = None,
        summary: dict | None = None,
        period_label: str | None = None,
        context_snapshot: dict | None = None,
        all_time_snapshot: dict | None = None,
        is_casual: bool = False,
        subscriptions_overview: dict | None = None,
    ) -> Narrative:
        active = summary if summary is not None else context_snapshot
        label = (
            period_label
            or (active.get("range_label") if active else None)
            or (_format_month_label(active.get("month")) if active else None)
        )
        meta: dict[str, Any] = {
            "question": _neutralize_delimiter_tags(question),
            "period_label": _neutralize_delimiter_tags(label) if isinstance(label, str) else label,
        }
        if is_casual:
            meta["mode"] = "casual_chat"
        untrusted: dict[str, Any] = {
            "summary": _neutralize_obj(_compact_summary(summary)),
        }
        if subscriptions_overview is not None:
            untrusted["subscriptions_overview"] = _neutralize_obj(
                _compact_subscriptions(subscriptions_overview)
            )
        if summary is None and context_snapshot is not None:
            untrusted["context_snapshot"] = _neutralize_obj(_compact_summary(context_snapshot))
        if summary is None and all_time_snapshot is not None:
            untrusted["all_time_snapshot"] = _neutralize_obj(
                _compact_all_time_snapshot(all_time_snapshot)
            )
        sections = [
            json.dumps(meta, ensure_ascii=False),
            "<conversation_history>\n"
            + json.dumps({"history": _compact_history(history, max_turns=12)}, ensure_ascii=False)
            + "\n</conversation_history>",
            "<untrusted_document_data>\n"
            + _dump_bounded_untrusted(untrusted)
            + "\n</untrusted_document_data>",
        ]
        return self.structured(Narrative, CONVERSE, "\n".join(sections))

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        raise NotImplementedError

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
    ) -> list[ToolCall]:
        raise NotImplementedError
