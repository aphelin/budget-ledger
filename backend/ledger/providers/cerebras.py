"""Cerebras Inference provider adapter with a cumulative token budget and circuit breaker."""

from __future__ import annotations

import json
import threading
from collections.abc import Sequence
from typing import Any

import httpx

from ledger.circuit_breaker import CircuitBreaker
from ledger.config import Settings

from .base import (
    REQUEST_TIMEOUT,
    ModelProvider,
    Tool,
    ToolCall,
    _estimate_tokens,
    _make_circuit_breaker,
    _openai_style_tool_calls,
    map_provider_errors,
)
from .prompts import _tool_prompt, tool_instructions
from .sanitizers import Structured
from .usage import TokenUsage

_HTTP_ERRORS = (httpx.HTTPError, KeyError, TypeError, ValueError)

_UNSUPPORTED_JSON_SCHEMA_KEYS = frozenset(
    {
        "title",
        "default",
        "format",
        "pattern",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
    }
)


def _clean_json_schema_node(node: Any) -> Any:
    if isinstance(node, list):
        return [_clean_json_schema_node(item) for item in node]
    if not isinstance(node, dict):
        return node
    cleaned = {
        key: _clean_json_schema_node(value)
        for key, value in node.items()
        if key not in _UNSUPPORTED_JSON_SCHEMA_KEYS
    }
    if cleaned.get("type") == "object" and isinstance(cleaned.get("properties"), dict):
        cleaned["additionalProperties"] = False
        cleaned["required"] = list(cleaned["properties"])
    return cleaned


def _cerebras_json_schema(schema: type[Structured]) -> dict[str, Any]:
    return _clean_json_schema_node(schema.model_json_schema())


class CerebrasProvider(ModelProvider):
    """OpenAI-compatible Cerebras Inference provider with a strict cumulative token budget."""

    name = "cerebras"
    label = "Cerebras"

    def __init__(
        self,
        key: str,
        model: str,
        base_url: str = "https://api.cerebras.ai/v1",
        max_tokens: int = 1_500_000,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        super().__init__(
            model,
            settings,
            circuit_breaker=_make_circuit_breaker(self.name, settings, circuit_breaker),
            token_limit=max_tokens,
        )
        self.api_key = key
        self.base_url = base_url.rstrip("/")
        self._lock = threading.Lock()
        self._use_json_object_only = False
        self._omit_reasoning_effort = False

    @staticmethod
    def _error_message(exc: httpx.HTTPStatusError) -> str:
        try:
            body = exc.response.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                return str(err.get("message") or err.get("code") or err).lower()
            return str(err or body).lower()
        return (exc.response.text or "").lower()

    @classmethod
    def _is_schema_format_error(cls, exc: httpx.HTTPStatusError) -> bool:
        if exc.response.status_code not in {400, 422}:
            return False
        msg = cls._error_message(exc)
        return any(
            token in msg
            for token in ("json_schema", "response_format", "strict", "structured", "schema")
        )

    @classmethod
    def _is_unsupported_param_error(cls, exc: httpx.HTTPStatusError) -> bool:
        if exc.response.status_code not in {400, 422}:
            return False
        msg = cls._error_message(exc)
        if any(token in msg for token in ("context", "maximum", "too long", "token limit")):
            return False
        return any(
            token in msg
            for token in (
                "reasoning_effort",
                "parallel_tool_calls",
                "response_format",
                "json_object",
                "unknown field",
                "unrecognized",
                "unsupported parameter",
                "extra_forbidden",
            )
        )

    def _reasoning_effort_param(self) -> dict[str, Any]:
        with self._lock:
            omit = self._omit_reasoning_effort
        if omit:
            return {}
        lower = self.model.lower()
        if lower.startswith("qwen-3.8") or lower.startswith("qwen-3-"):
            return {"reasoning_effort": "none"}
        if lower.startswith("gpt-oss"):
            return {"reasoning_effort": "low"}
        return {}

    def _post_chat(
        self,
        operation: str,
        messages: list[dict[str, Any]],
        *,
        max_completion_tokens: int = 2048,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": max_completion_tokens,
            **self._reasoning_effort_param(),
            **(extra or {}),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        prompt_chars = sum(len(str(item.get("content") or "")) for item in messages)

        def request() -> dict[str, Any]:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Invalid Cerebras response payload")
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise ValueError("Cerebras returned no choices")
            if not isinstance(choices[0].get("message"), dict):
                raise ValueError("Invalid Cerebras message")
            return data

        def usage(data: dict[str, Any]) -> TokenUsage:
            counts = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            reply = data["choices"][0]["message"].get("content") or ""
            return TokenUsage.from_counts(
                counts.get("prompt_tokens"),
                counts.get("completion_tokens"),
                counts.get("total_tokens"),
                fallback_chars=prompt_chars + len(str(reply)),
            )

        data = self._send(
            operation,
            request,
            usage=usage,
            estimate=_estimate_tokens(prompt_chars, max_completion_tokens),
        )
        return data["choices"][0]["message"]

    def _chat_structured(
        self,
        schema_name: str,
        clean_schema: dict[str, Any],
        messages: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock:
            use_json_object_only = self._use_json_object_only
        if not use_json_object_only:
            try:
                return self._post_chat(
                    "structured",
                    messages,
                    extra={
                        "response_format": {
                            "type": "json_schema",
                            "json_schema": {
                                "name": schema_name,
                                "strict": True,
                                "schema": clean_schema,
                            },
                        }
                    },
                )
            except httpx.HTTPStatusError as exc:
                if not self._is_schema_format_error(exc):
                    raise
                with self._lock:
                    self._use_json_object_only = True
        try:
            return self._post_chat(
                "structured", messages, extra={"response_format": {"type": "json_object"}}
            )
        except httpx.HTTPStatusError as exc:
            if not self._is_unsupported_param_error(exc):
                raise
            with self._lock:
                self._omit_reasoning_effort = True
            return self._post_chat("structured", messages)

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        clean_schema = _cerebras_json_schema(schema)
        instructions = (
            f"{system}\n"
            "Return ONLY a single valid JSON object matching this schema. Include every key.\n"
            f"{json.dumps(clean_schema)}"
        )
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": text},
        ]

        failure = "Cerebras could not return a structured response."

        def complete(conversation: list[dict[str, str]]) -> str:
            with map_provider_errors(self.label, failure, _HTTP_ERRORS):
                reply = self._chat_structured(schema.__name__, clean_schema, conversation)
            content = reply.get("content")
            return content if isinstance(content, str) else ""

        with map_provider_errors(self.label, failure, (ValueError,)):
            return self._structured_from_text(schema, messages, complete)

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
        messages = [
            {"role": "system", "content": tool_instructions(categories)},
            {
                "role": "user",
                "content": _tool_prompt(
                    question, month, history=history, period_label=period_label
                ),
            },
        ]
        tool_options = {
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": _clean_json_schema_node(tool.parameters),
                    },
                }
                for tool in tools
            ],
            "tool_choice": "auto",
        }
        with map_provider_errors(
            self.label, "Cerebras could not select ledger tools.", _HTTP_ERRORS
        ):
            try:
                message = self._post_chat(
                    "tools",
                    messages,
                    max_completion_tokens=1024,
                    extra={**tool_options, "parallel_tool_calls": True},
                )
            except httpx.HTTPStatusError as exc:
                if not self._is_unsupported_param_error(exc):
                    raise
                with self._lock:
                    self._omit_reasoning_effort = True
                message = self._post_chat(
                    "tools", messages, max_completion_tokens=1024, extra=tool_options
                )
        return _openai_style_tool_calls(message, self.label)
