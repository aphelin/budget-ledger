"""OpenAI Responses API adapter."""

from __future__ import annotations

from typing import Any

from openai import OpenAI, OpenAIError
from pydantic import BaseModel

from ledger.circuit_breaker import CircuitBreaker
from ledger.config import Settings

from .base import MODEL_TIMEOUT, SDKProvider, Tool


class OpenAIProvider(SDKProvider):
    name = "openai"
    label = "OpenAI"
    sdk_error = OpenAIError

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
        self.client = OpenAI(api_key=key, timeout=MODEL_TIMEOUT, max_retries=1)

    def _request_structured(self, schema: type[BaseModel], system: str, text: str) -> Any:
        return self.client.responses.parse(
            model=self.model,
            instructions=system,
            input=text,
            text_format=schema,
            max_output_tokens=self.structured_max_tokens,
            store=False,
        )

    def _parsed_output(self, response: Any) -> Any:
        return response.output_parsed

    def _request_tools(self, instructions: str, prompt: str, tools: list[Tool]) -> Any:
        return self.client.responses.create(
            model=self.model,
            instructions=instructions,
            input=prompt,
            tools=[
                {"type": "function", "strict": True, **tool.openai_function()} for tool in tools
            ],
            tool_choice="auto",
            parallel_tool_calls=True,
            max_output_tokens=self.tools_max_tokens,
            store=False,
        )

    def _tool_uses(self, response: Any) -> list[tuple[str, object]]:
        return [
            (item.name, item.arguments) for item in response.output if item.type == "function_call"
        ]
