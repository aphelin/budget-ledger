"""Cerebras Inference provider adapter with cumulative token budget and circuit breaker."""

from __future__ import annotations

import json
import threading
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
from pydantic import ValidationError

from ledger.circuit_breaker import CircuitBreaker, CircuitOpenError
from ledger.config import Settings
from ledger.tracing import observe, track_usage

from .base import (
    REQUEST_TIMEOUT,
    ModelError,
    ModelProvider,
    ProviderRateLimitError,
    TokenBudgetExceededError,
    Tool,
    ToolCall,
    _is_transient_provider_error,
    _make_circuit_breaker,
    _parse_retry_after,
    _run_with_breaker,
)
from .prompts import TOOL_INSTRUCTIONS, _tool_prompt
from .sanitizers import Structured, _arguments, _parse_structured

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
    """OpenAI-compatible Cerebras Inference provider with strict cumulative token budget."""

    def __init__(
        self,
        key: str,
        model: str,
        base_url: str = "https://api.cerebras.ai/v1",
        max_tokens: int = 1_500_000,
        settings: Settings | None = None,
        counter_path: Path | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.api_key = key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.max_tokens = max_tokens
        self.settings = settings
        self.circuit_breaker = _make_circuit_breaker("cerebras", settings, circuit_breaker)
        self._counter_path = counter_path
        self._lock = threading.Lock()
        self._tokens_used = self._load_counter()
        self._use_json_object_only = False
        self._omit_reasoning_effort = False

    def _load_counter(self) -> int:
        if self._counter_path is None:
            return 0
        try:
            raw = self._counter_path.read_text(encoding="utf-8").strip()
            value = int(raw)
            return value if value >= 0 else 0
        except (OSError, ValueError):
            return 0

    def _save_counter_locked(self) -> None:
        if self._counter_path is None:
            return
        with suppress(OSError):
            self._counter_path.parent.mkdir(parents=True, exist_ok=True)
            self._counter_path.write_text(str(self._tokens_used), encoding="utf-8")

    @property
    def tokens_used(self) -> int:
        with self._lock:
            return self._tokens_used

    @property
    def token_limit(self) -> int:
        return self.max_tokens

    def _check_budget(self) -> None:
        with self._lock:
            if self._tokens_used >= self.max_tokens:
                raise TokenBudgetExceededError(
                    f"Cerebras token budget limit ({self.max_tokens:,} tokens) reached."
                )

    def _record_tokens(
        self,
        span: Any,
        usage: object,
        *,
        fallback_chars: int = 0,
    ) -> None:
        prompt_tokens = None
        completion_tokens = None
        total_tokens = None
        if isinstance(usage, dict):
            raw_prompt = usage.get("prompt_tokens")
            raw_completion = usage.get("completion_tokens")
            raw_total = usage.get("total_tokens")
            if type(raw_prompt) is int and raw_prompt >= 0:
                prompt_tokens = raw_prompt
            if type(raw_completion) is int and raw_completion >= 0:
                completion_tokens = raw_completion
            if type(raw_total) is int and raw_total >= 0:
                total_tokens = raw_total

        track_usage(span, prompt_tokens, completion_tokens)

        if prompt_tokens is not None or completion_tokens is not None:
            summed = (prompt_tokens or 0) + (completion_tokens or 0)
            spent = max(summed, total_tokens) if total_tokens is not None else summed
        elif total_tokens is not None:
            spent = total_tokens
        else:
            spent = max(1, fallback_chars // 4) if fallback_chars > 0 else 0

        if spent > 0:
            with self._lock:
                self._tokens_used += spent
                self._save_counter_locked()

    @staticmethod
    def _error_message(exc: httpx.HTTPStatusError) -> str:
        try:
            body = exc.response.json()
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict):
                    return str(err.get("message") or err.get("code") or err).lower()
                return str(err or body).lower()
        except Exception:
            pass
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
        span_name: str,
        messages: list[dict[str, Any]],
        *,
        max_completion_tokens: int = 2048,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._check_budget()
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": max_completion_tokens,
            **self._reasoning_effort_param(),
        }
        if extra:
            payload.update(extra)
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        def _do_request() -> dict[str, Any]:
            with observe(
                self.settings, span_name, {"provider": "cerebras"}, model=self.model
            ) as span:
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
                message = choices[0].get("message")
                if not isinstance(message, dict):
                    raise ValueError("Invalid Cerebras message")
                fallback_chars = sum(
                    len(str(item.get("content") or "")) for item in messages
                ) + len(str(message.get("content") or ""))
                self._record_tokens(span, data.get("usage"), fallback_chars=fallback_chars)
                return message

        return _run_with_breaker(self.circuit_breaker, _do_request)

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
                    "cerebras.structured",
                    messages,
                    max_completion_tokens=2048,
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
                "cerebras.structured",
                messages,
                max_completion_tokens=2048,
                extra={"response_format": {"type": "json_object"}},
            )
        except httpx.HTTPStatusError as exc:
            if not self._is_unsupported_param_error(exc):
                raise
            with self._lock:
                self._omit_reasoning_effort = True
            return self._post_chat(
                "cerebras.structured",
                messages,
                max_completion_tokens=2048,
            )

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
        try:
            message = self._chat_structured(schema.__name__, clean_schema, messages)
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Empty structured content")
            return _parse_structured(schema, content)
        except (CircuitOpenError, TokenBudgetExceededError):
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise ProviderRateLimitError(
                    "Cerebras rate limit reached. Try again shortly.",
                    retry_after=_parse_retry_after(exc.response),
                ) from None
            raise ModelError(
                "Cerebras could not return a structured response.",
                transient=_is_transient_provider_error(exc),
            ) from None
        except (httpx.HTTPError, KeyError, TypeError, ValidationError, ValueError) as exc:
            raise ModelError(
                "Cerebras could not return a structured response.",
                transient=_is_transient_provider_error(exc),
            ) from None

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
    ) -> list[ToolCall]:
        messages = [
            {"role": "system", "content": TOOL_INSTRUCTIONS},
            {
                "role": "user",
                "content": _tool_prompt(question, month, history=history, period_label=period_label),
            },
        ]
        tool_defs = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": _clean_json_schema_node(tool.parameters),
                },
            }
            for tool in tools
        ]
        try:
            try:
                message = self._post_chat(
                    "cerebras.tools",
                    messages,
                    max_completion_tokens=1024,
                    extra={
                        "tools": tool_defs,
                        "tool_choice": "auto",
                        "parallel_tool_calls": True,
                    },
                )
            except httpx.HTTPStatusError as exc:
                if not self._is_unsupported_param_error(exc):
                    raise
                with self._lock:
                    self._omit_reasoning_effort = True
                message = self._post_chat(
                    "cerebras.tools",
                    messages,
                    max_completion_tokens=1024,
                    extra={
                        "tools": tool_defs,
                        "tool_choice": "auto",
                    },
                )
        except (CircuitOpenError, TokenBudgetExceededError):
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise ProviderRateLimitError(
                    "Cerebras rate limit reached. Try again shortly.",
                    retry_after=_parse_retry_after(exc.response),
                ) from None
            raise ModelError(
                "Cerebras could not select ledger tools.",
                transient=_is_transient_provider_error(exc),
            ) from None
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ModelError(
                "Cerebras could not select ledger tools.",
                transient=_is_transient_provider_error(exc),
            ) from None

        calls = message.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ModelError("Cerebras returned an invalid tool response.")
        return [
            ToolCall(function["name"], arguments)
            for item in calls
            if isinstance(item, dict)
            and isinstance(function := item.get("function"), dict)
            and isinstance(function.get("name"), str)
            and (arguments := _arguments(function.get("arguments"))) is not None
        ]
