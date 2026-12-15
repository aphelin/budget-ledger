"""OpenAI Responses API adapter with circuit-breaker protection."""

from __future__ import annotations

from openai import OpenAI, OpenAIError
from openai import RateLimitError as OpenAIRateLimitError
from pydantic import ValidationError

from ledger.circuit_breaker import CircuitBreaker, CircuitOpenError
from ledger.config import Settings
from ledger.tracing import observe

from .base import (
    MODEL_TIMEOUT,
    ModelError,
    ModelProvider,
    ProviderRateLimitError,
    Tool,
    ToolCall,
    _is_transient_provider_error,
    _make_circuit_breaker,
    _parse_retry_after,
    _run_with_breaker,
    _track_cloud_usage,
)
from .prompts import TOOL_INSTRUCTIONS, _tool_prompt
from .sanitizers import Structured, _arguments


class OpenAIProvider(ModelProvider):
    def __init__(
        self,
        key: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.client = OpenAI(api_key=key, timeout=MODEL_TIMEOUT, max_retries=1)
        self.model = model
        self.settings = settings
        self.circuit_breaker = _make_circuit_breaker("openai", settings, circuit_breaker)

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        def _do_request():
            with observe(
                self.settings, "openai.structured", {"provider": "openai"}, model=self.model
            ) as span:
                response = self.client.responses.parse(
                    model=self.model,
                    instructions=system,
                    input=text,
                    text_format=schema,
                    max_output_tokens=2048,
                    store=False,
                )
                _track_cloud_usage(span, response)
                return response

        try:
            response = _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except OpenAIRateLimitError as exc:
            raise ProviderRateLimitError(
                "OpenAI rate limit reached. Try again shortly.",
                retry_after=_parse_retry_after(getattr(exc, "response", None)),
            ) from None
        except (OpenAIError, TypeError, ValidationError, ValueError) as exc:
            raise ModelError(
                "OpenAI could not return a structured response.",
                transient=_is_transient_provider_error(exc),
            ) from None
        if response.output_parsed is None:
            raise ModelError("OpenAI returned an empty structured response.")
        return response.output_parsed

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
    ) -> list[ToolCall]:
        def _do_request():
            with observe(
                self.settings, "openai.tools", {"provider": "openai"}, model=self.model
            ) as span:
                response = self.client.responses.create(
                    model=self.model,
                    instructions=TOOL_INSTRUCTIONS,
                    input=_tool_prompt(question, month, history=history, period_label=period_label),
                    tools=[
                        {"type": "function", "strict": True, **tool.openai_function()}
                        for tool in tools
                    ],
                    tool_choice="auto",
                    parallel_tool_calls=True,
                    max_output_tokens=1024,
                    store=False,
                )
                _track_cloud_usage(span, response)
                return response

        try:
            response = _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except OpenAIRateLimitError as exc:
            raise ProviderRateLimitError(
                "OpenAI rate limit reached. Try again shortly.",
                retry_after=_parse_retry_after(getattr(exc, "response", None)),
            ) from None
        except OpenAIError as exc:
            raise ModelError(
                "OpenAI could not select ledger tools.",
                transient=_is_transient_provider_error(exc),
            ) from None
        return [
            ToolCall(item.name, arguments)
            for item in response.output
            if item.type == "function_call"
            and (arguments := _arguments(item.arguments)) is not None
        ]
