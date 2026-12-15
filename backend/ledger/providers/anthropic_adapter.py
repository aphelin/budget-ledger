"""Anthropic Messages API adapter with circuit-breaker protection."""

from __future__ import annotations

from anthropic import Anthropic, AnthropicError
from anthropic import RateLimitError as AnthropicRateLimitError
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


class AnthropicProvider(ModelProvider):
    def __init__(
        self,
        key: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.client = Anthropic(api_key=key, timeout=MODEL_TIMEOUT, max_retries=1)
        self.model = model
        self.settings = settings
        self.circuit_breaker = _make_circuit_breaker("anthropic", settings, circuit_breaker)

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        def _do_request():
            with observe(
                self.settings, "anthropic.structured", {"provider": "anthropic"}, model=self.model
            ) as span:
                response = self.client.messages.parse(
                    model=self.model,
                    system=system,
                    max_tokens=2048,
                    messages=[{"role": "user", "content": text}],
                    output_format=schema,
                )
                _track_cloud_usage(span, response)
                return response

        try:
            response = _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except AnthropicRateLimitError as exc:
            raise ProviderRateLimitError(
                "Anthropic rate limit reached. Try again shortly.",
                retry_after=_parse_retry_after(getattr(exc, "response", None)),
            ) from None
        except (AnthropicError, TypeError, ValidationError, ValueError) as exc:
            raise ModelError(
                "Anthropic could not return a structured response.",
                transient=_is_transient_provider_error(exc),
            ) from None
        if response.parsed_output is None:
            raise ModelError("Anthropic returned an empty structured response.")
        return response.parsed_output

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
                self.settings, "anthropic.tools", {"provider": "anthropic"}, model=self.model
            ) as span:
                response = self.client.messages.create(
                    model=self.model,
                    system=TOOL_INSTRUCTIONS,
                    max_tokens=1024,
                    messages=[
                        {
                            "role": "user",
                            "content": _tool_prompt(
                                question, month, history=history, period_label=period_label
                            ),
                        }
                    ],
                    tools=[tool.anthropic() for tool in tools],
                    tool_choice={"type": "auto", "disable_parallel_tool_use": False},
                )
                _track_cloud_usage(span, response)
                return response

        try:
            response = _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except AnthropicRateLimitError as exc:
            raise ProviderRateLimitError(
                "Anthropic rate limit reached. Try again shortly.",
                retry_after=_parse_retry_after(getattr(exc, "response", None)),
            ) from None
        except AnthropicError as exc:
            raise ModelError(
                "Anthropic could not select ledger tools.",
                transient=_is_transient_provider_error(exc),
            ) from None
        return [
            ToolCall(item.name, arguments)
            for item in response.content
            if item.type == "tool_use" and (arguments := _arguments(item.input)) is not None
        ]
