"""Shared provider contracts, errors, request plumbing, and the base ModelProvider."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol, TypeVar

import httpx
from psycopg import Error as DatabaseError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ledger.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
    _extract_status_code,
    default_is_transient,
)
from ledger.config import Settings
from ledger.schemas import DraftValues
from ledger.tracing import observe, trace_event, track_usage

from .fields import _enforce_supported_draft_currency, _ground_draft_currency
from .prompts import (
    ANSWER,
    CONVERSE,
    _compact_all_time_snapshot,
    _compact_history,
    _compact_subscriptions,
    _compact_summary,
    _dump_bounded_untrusted,
    _dump_untrusted_json,
    _format_month_label,
    _neutralize_delimiter_tags,
    _neutralize_obj,
    _tool_prompt,
    _wrap_untrusted_document,
    extract_prompt,
    tool_instructions,
)
from .recurring import _enrich_draft_with_recurring_hints
from .sanitizers import (
    Structured,
    _arguments,
    _load_json_object,
    _sanitize_draft_payload,
    _sanitize_narrative_payload,
    _strip_json_wrappers,
)
from .usage import TokenUsage, UsageStore, estimate_cost_usd

logger = logging.getLogger(__name__)

DEFAULT_MODELS = {
    "cerebras": "qwen-3.8-27b",
    "ollama": "qwen3.5:4b",
    "openai": "gpt-6.1-terra",
    "anthropic": "claude-haiku-5-5",
}
VECTOR_DIMENSIONS = 768
MODEL_TIMEOUT = 180.0
REQUEST_TIMEOUT = httpx.Timeout(MODEL_TIMEOUT, connect=5)
# The model's rejected reply is echoed back in a re-ask; longer replies are truncated.
_MAX_REASK_ECHO_CHARS = 4000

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


@contextmanager
def map_provider_errors(
    label: str, failure: str, errors: tuple[type[BaseException], ...]
) -> Iterator[None]:
    """Translate an upstream SDK, HTTP or parsing failure into ProviderRateLimitError or
    ModelError(``failure``). Breaker, budget and already-mapped errors pass through."""
    try:
        yield
    except (CircuitOpenError, ModelError):
        raise
    except errors as exc:
        if _extract_status_code(exc) == 429:
            raise ProviderRateLimitError(
                f"{label} rate limit reached. Try again shortly.",
                retry_after=_parse_retry_after(getattr(exc, "response", None)),
            ) from None
        raise ModelError(failure, transient=_is_transient_provider_error(exc)) from None


def _estimate_tokens(prompt_chars: int, max_output_tokens: int) -> int:
    """Upper-bound a request's tokens (about four characters per prompt token) for budgeting."""
    return prompt_chars // 4 + 1 + max_output_tokens


class Narrative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(min_length=1, max_length=4000)
    citations: list[int] = Field(max_length=5)


_LENIENT_PAYLOADS: dict[type[BaseModel], Callable[[dict[str, Any]], dict[str, Any]]] = {
    DraftValues: _sanitize_draft_payload,
    Narrative: _sanitize_narrative_payload,
}


def _parse_strict(schema: type[Structured], content: str) -> Structured:
    cleaned = _strip_json_wrappers(content) if isinstance(content, str) else ""
    if not cleaned:
        raise ValueError("Empty structured content")
    parsed = schema.model_validate_json(cleaned)
    if isinstance(parsed, DraftValues):
        return _enforce_supported_draft_currency(parsed)  # type: ignore[return-value]
    return parsed


def _coerce_structured(schema: type[Structured], content: str) -> Structured:
    """Rebuild ``schema`` from a malformed reply by cleaning each field one by one."""
    sanitize = _LENIENT_PAYLOADS.get(schema)
    if sanitize is None or not isinstance(content, str):
        raise ValueError(f"{schema.__name__} has no lenient parser.")
    return schema.model_validate(sanitize(_load_json_object(content)))


def _parse_structured(schema: type[Structured], content: str) -> Structured:
    """Validate a reply strictly, falling back to lenient coercion without a re-ask."""
    try:
        return _parse_strict(schema, content)
    except ValueError as exc:
        try:
            return _coerce_structured(schema, content)
        except ValueError:
            raise exc from None


def _reask_message(error: ValueError) -> str:
    if isinstance(error, ValidationError):
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'reply'}: {item['msg']}"
            for item in error.errors(include_url=False)[:8]
        ]
    else:
        problems = [str(error)]
    return (
        "Your previous reply did not match the required JSON schema:\n- "
        + "\n- ".join(problems)
        + "\nReply again with only the corrected JSON object."
    )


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


def _openai_style_tool_calls(message: dict, label: str) -> list[ToolCall]:
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        raise ModelError(f"{label} returned an invalid tool response.")
    return [
        ToolCall(function["name"], arguments)
        for item in calls
        if isinstance(item, dict)
        and isinstance(function := item.get("function"), dict)
        and isinstance(function.get("name"), str)
        and (arguments := _arguments(function.get("arguments"))) is not None
    ]


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class ModelProvider(ABC):
    """The model contract the app relies on, with token metering shared by every provider.

    The Copilot and the upload route call these four methods with these keywords, so every
    provider implements all of them with the full signature.
    """

    name: ClassVar[str] = "model"
    label: ClassVar[str] = "The model"

    def __init__(
        self,
        model: str = "",
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
        token_limit: int | None = None,
    ) -> None:
        self.model = model
        self.settings = settings
        self.circuit_breaker = circuit_breaker
        # Cumulative token ceiling across restarts once a usage store is attached; None
        # meters usage without refusing requests.
        self.token_limit = token_limit
        self.usage_store: UsageStore | None = None
        self._tokens_used = 0
        self._tokens_reserved = 0
        self._usage_lock = threading.Lock()
        # How structured replies were accepted: "valid", "reasked" or "coerced".
        self.structured_outcomes: Counter[str] = Counter()

    @property
    def tokens_used(self) -> int:
        with self._usage_lock:
            return self._tokens_used

    def attach_usage_store(self, store: UsageStore) -> None:
        """Record usage in ``store`` and continue the budget from the total it holds."""
        try:
            recorded = store.load(self.name)
        except DatabaseError:
            logger.exception(
                "%s token usage could not be loaded; usage is counted for this process only.",
                self.label,
            )
            return
        with self._usage_lock:
            self._tokens_used = max(self._tokens_used, recorded)
            self.usage_store = store

    @contextmanager
    def _reserve_tokens(self, estimate: int) -> Iterator[None]:
        """Hold ``estimate`` tokens of headroom so concurrent requests cannot overshoot."""
        with self._usage_lock:
            limit = self.token_limit
            if limit is not None and self._tokens_used + self._tokens_reserved + estimate > limit:
                raise TokenBudgetExceededError(
                    f"{self.label} token budget limit ({limit:,} tokens) reached."
                )
            self._tokens_reserved += estimate
        try:
            yield
        finally:
            with self._usage_lock:
                self._tokens_reserved -= estimate

    def _record_usage(self, span: Any, usage: TokenUsage) -> None:
        cost = estimate_cost_usd(self.model, usage)
        track_usage(span, usage.input_tokens, usage.output_tokens, cost_usd=cost)
        if usage.billed_tokens <= 0:
            return
        with self._usage_lock:
            self._tokens_used += usage.billed_tokens
            store = self.usage_store
        if store is None:
            return
        try:
            total = store.add(self.name, self.model, usage, sum(cost) if cost else None)
        except DatabaseError:
            logger.exception("%s token usage could not be saved.", self.label)
            return
        with self._usage_lock:
            self._tokens_used = max(self._tokens_used, total)

    def _send(
        self,
        operation: str,
        request: Callable[[], T],
        *,
        usage: Callable[[T], TokenUsage],
        estimate: int,
    ) -> T:
        """Send one upstream request inside the token budget, circuit breaker and a trace span."""
        with self._reserve_tokens(estimate):

            def traced() -> T:
                with observe(
                    self.settings,
                    f"{self.name}.{operation}",
                    {"provider": self.name},
                    model=self.model,
                ) as span:
                    result = request()
                    self._record_usage(span, usage(result))
                    return result

            return _run_with_breaker(self.circuit_breaker, traced)

    @abstractmethod
    def extract(self, text: str, *, categories: Sequence[str] | None = None) -> DraftValues:
        """Draft one ledger entry from a document's text."""

    @abstractmethod
    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
        categories: Sequence[str] | None = None,
    ) -> list[ToolCall]:
        """Pick the tool calls that answer ``question``; an empty list means none apply."""

    @abstractmethod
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
        """Answer from numbered document passages and, when given, the ledger summary."""

    @abstractmethod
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
        """Answer without document passages: small talk or a ledger summary."""


class LLMProvider(ModelProvider):
    """A language model reached through ``structured``: extraction, answers and conversation
    are prompts whose replies are validated against a schema."""

    def _structured_from_text(
        self,
        schema: type[Structured],
        messages: list[dict[str, str]],
        complete: Callable[[list[dict[str, str]]], str],
    ) -> Structured:
        """Validate a chat reply against ``schema``; on failure re-ask once with the
        validation errors, then fall back to lenient field coercion.

        ``complete`` reports a failed request as ModelError or CircuitOpenError.
        """
        content = complete(messages)
        try:
            return self._accept(schema, "valid", _parse_strict(schema, content))
        except ValueError as error:
            retry = [
                *messages,
                {"role": "assistant", "content": content[:_MAX_REASK_ECHO_CHARS]},
                {"role": "user", "content": _reask_message(error)},
            ]
        try:
            retry_content = complete(retry)
        except (ModelError, CircuitOpenError) as failure:
            # The re-ask only improves a reply; when it cannot be sent (timeout, rate limit,
            # open circuit, exhausted budget) a first reply that coerces still answers.
            try:
                coerced = _coerce_structured(schema, content)
            except ValueError:
                raise failure from None
            logger.warning(
                "%s %s re-ask failed (%s); using the first reply.",
                self.label,
                schema.__name__,
                type(failure).__name__,
            )
            return self._accept(schema, "coerced", coerced)
        try:
            return self._accept(schema, "reasked", _parse_strict(schema, retry_content))
        except ValueError as error:
            last_error = error
        coerced: list[Structured] = []
        for candidate in (retry_content, content):
            try:
                coerced.append(_coerce_structured(schema, candidate))
            except ValueError:
                continue
        if not coerced:
            raise last_error
        # Keep whichever attempt preserved more fields; on a tie the re-asked reply wins.
        best = max(coerced, key=lambda value: len(value.model_dump(exclude_defaults=True)))
        return self._accept(schema, "coerced", best)

    def _accept(self, schema: type[BaseModel], outcome: str, value: Structured) -> Structured:
        with self._usage_lock:
            self.structured_outcomes[outcome] += 1
        if outcome != "valid":
            logger.info("%s %s reply accepted after %s.", self.label, schema.__name__, outcome)
        trace_event(
            self.settings,
            f"{self.name}.structured.outcome",
            {"provider": self.name, "outcome": outcome},
        )
        return value

    def extract(self, text: str, *, categories: Sequence[str] | None = None) -> DraftValues:
        draft = self.structured(
            DraftValues, extract_prompt(categories), _wrap_untrusted_document(text)
        )
        draft = _ground_draft_currency(_enforce_supported_draft_currency(draft), text)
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
        sections = [_dump_untrusted_json(meta)]
        compacted_history = _compact_history(history, max_turns=12)
        if compacted_history:
            sections.append(
                "<conversation_history>\n"
                + _dump_untrusted_json({"history": compacted_history})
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
            _dump_untrusted_json(meta),
            "<conversation_history>\n"
            + _dump_untrusted_json({"history": _compact_history(history, max_turns=12)})
            + "\n</conversation_history>",
            "<untrusted_document_data>\n"
            + _dump_bounded_untrusted(untrusted)
            + "\n</untrusted_document_data>",
        ]
        return self.structured(Narrative, CONVERSE, "\n".join(sections))

    @abstractmethod
    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        """Return the model's reply to ``text`` validated against ``schema``."""


def _sdk_usage(response: Any) -> TokenUsage:
    usage = getattr(response, "usage", None)
    return TokenUsage.from_counts(
        getattr(usage, "input_tokens", None), getattr(usage, "output_tokens", None)
    )


class SDKProvider(LLMProvider):
    """Hosted provider whose official SDK validates structured output against the schema.

    Subclasses supply the client calls and read their responses; the request plumbing,
    budget, tracing and error mapping live here.
    """

    sdk_error: ClassVar[type[Exception]] = Exception
    structured_max_tokens: ClassVar[int] = 2048
    tools_max_tokens: ClassVar[int] = 1024

    def __init__(
        self,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
        token_limit: int | None = None,
    ) -> None:
        super().__init__(
            model,
            settings,
            circuit_breaker=_make_circuit_breaker(self.name, settings, circuit_breaker),
            token_limit=token_limit,
        )

    def _request_structured(self, schema: type[BaseModel], system: str, text: str) -> Any:
        raise NotImplementedError

    def _parsed_output(self, response: Any) -> Any:
        raise NotImplementedError

    def _request_tools(self, instructions: str, prompt: str, tools: list[Tool]) -> Any:
        raise NotImplementedError

    def _tool_uses(self, response: Any) -> list[tuple[str, object]]:
        raise NotImplementedError

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        with map_provider_errors(
            self.label,
            f"{self.label} could not return a structured response.",
            (self.sdk_error, TypeError, ValueError),
        ):
            response = self._send(
                "structured",
                lambda: self._request_structured(schema, system, text),
                usage=_sdk_usage,
                estimate=_estimate_tokens(len(system) + len(text), self.structured_max_tokens),
            )
        parsed = self._parsed_output(response)
        if parsed is None:
            raise ModelError(f"{self.label} returned an empty structured response.")
        return self._accept(schema, "valid", parsed)

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
        categories: Sequence[str] | None = None,
    ) -> list[ToolCall]:
        instructions = tool_instructions(categories)
        prompt = _tool_prompt(question, month, history=history, period_label=period_label)
        with map_provider_errors(
            self.label, f"{self.label} could not select ledger tools.", (self.sdk_error,)
        ):
            response = self._send(
                "tools",
                lambda: self._request_tools(instructions, prompt, tools),
                usage=_sdk_usage,
                estimate=_estimate_tokens(len(instructions) + len(prompt), self.tools_max_tokens),
            )
        return [
            ToolCall(name, arguments)
            for name, raw_arguments in self._tool_uses(response)
            if (arguments := _arguments(raw_arguments)) is not None
        ]
