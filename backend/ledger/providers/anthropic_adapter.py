"""Anthropic Messages API adapter."""

from __future__ import annotations

from typing import Any

from anthropic import Anthropic, AnthropicError
from pydantic import BaseModel

from ledger.circuit_breaker import CircuitBreaker
from ledger.config import Settings

from .base import MODEL_TIMEOUT, SDKProvider, Tool


class AnthropicProvider(SDKProvider):
    name = "anthropic"
    label = "Anthropic"
    sdk_error = AnthropicError

    def __init__(
        self,
        key: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
        token_limit: int | None = None,
    ):
        super().__init__(model, settings, circuit_breaker=circuit_breaker, token_limit=token_limit)
        self.client = Anthropic(api_key=key, timeout=MODEL_TIMEOUT, max_retries=1)

    def _request_structured(self, schema: type[BaseModel], system: str, text: str) -> Any:
        return self.client.messages.parse(
            model=self.model,
            system=system,
            max_tokens=self.structured_max_tokens,
            messages=[{"role": "user", "content": text}],
            output_format=schema,
        )

    def _parsed_output(self, response: Any) -> Any:
        return response.parsed_output

    def _request_tools(self, instructions: str, prompt: str, tools: list[Tool]) -> Any:
        return self.client.messages.create(
            model=self.model,
            system=instructions,
            max_tokens=self.tools_max_tokens,
            messages=[{"role": "user", "content": prompt}],
            tools=[tool.anthropic() for tool in tools],
            tool_choice={"type": "auto", "disable_parallel_tool_use": False},
        )

    def _tool_uses(self, response: Any) -> list[tuple[str, object]]:
        return [(item.name, item.input) for item in response.content if item.type == "tool_use"]
