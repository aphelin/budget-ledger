"""Ollama chat and embedding adapters with circuit-breaker protection."""

from __future__ import annotations

import json
import math
from typing import Any

import httpx
from pydantic import ValidationError

from ledger.circuit_breaker import CircuitBreaker, CircuitOpenError
from ledger.config import Settings
from ledger.tracing import observe, track_usage

from .base import (
    REQUEST_TIMEOUT,
    VECTOR_DIMENSIONS,
    ModelError,
    ModelProvider,
    ProviderRateLimitError,
    Tool,
    ToolCall,
    _is_transient_provider_error,
    _make_circuit_breaker,
    _parse_retry_after,
    _run_with_breaker,
)
from .prompts import TOOL_INSTRUCTIONS, _tool_prompt
from .sanitizers import Structured, _arguments, _parse_structured


class OllamaProvider(ModelProvider):
    def __init__(
        self,
        url: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.url = url.rstrip("/")
        self.model = model
        self.settings = settings
        self.circuit_breaker = _make_circuit_breaker("ollama", settings, circuit_breaker)

    def _chat(self, system: str, text: str, **options: Any) -> dict:
        context = 4096 if len(system) + len(text) <= 7000 else 12288
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "think": False,
            "stream": False,
            "options": {"temperature": 0, "num_ctx": context, "num_predict": 1024},
            **options,
        }

        def _do_request() -> dict:
            with observe(
                self.settings, "ollama.chat", {"provider": "ollama"}, model=self.model
            ) as span:
                response = httpx.post(f"{self.url}/api/chat", json=payload, timeout=REQUEST_TIMEOUT)
                response.raise_for_status()
                data = response.json()
                if not isinstance(data, dict):
                    raise ValueError("Invalid Ollama payload")
                message = data["message"]
                if not isinstance(message, dict):
                    raise ValueError("Invalid Ollama message")
                track_usage(span, data.get("prompt_eval_count"), data.get("eval_count"))
                return message

        try:
            return _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise ProviderRateLimitError(
                    "Ollama rate limit reached. Try again shortly.",
                    retry_after=_parse_retry_after(exc.response),
                ) from None
            raise ModelError(
                "Ollama could not complete the request.",
                transient=_is_transient_provider_error(exc),
            ) from None
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise ModelError(
                "Ollama could not complete the request.",
                transient=_is_transient_provider_error(exc),
            ) from None

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        json_schema = schema.model_json_schema()
        json_schema["required"] = list(json_schema["properties"])
        instructions = f"{system}\nUse this JSON schema. Include every key.\n{json.dumps(json_schema)}"
        try:
            message = self._chat(instructions, text, format=json_schema)
            content = message.get("content")
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Empty structured content")
            return _parse_structured(schema, content)
        except (CircuitOpenError, ModelError):
            raise
        except (KeyError, TypeError, ValidationError, ValueError):
            raise ModelError("Ollama returned an invalid structured response.") from None

    def choose_tools(
        self,
        question: str,
        month: str,
        tools: list[Tool],
        *,
        history: list[dict] | None = None,
        period_label: str | None = None,
    ) -> list[ToolCall]:
        message = self._chat(
            TOOL_INSTRUCTIONS,
            _tool_prompt(question, month, history=history, period_label=period_label),
            tools=[tool.ollama() for tool in tools],
        )
        calls = message.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ModelError("Ollama returned an invalid tool response.")
        return [
            ToolCall(function["name"], arguments)
            for item in calls
            if isinstance(item, dict)
            and isinstance(function := item.get("function"), dict)
            and isinstance(function.get("name"), str)
            and (arguments := _arguments(function.get("arguments"))) is not None
        ]


class OllamaEmbedder:
    def __init__(
        self,
        url: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self.url = url.rstrip("/")
        self.model = model
        self.settings = settings
        self.circuit_breaker = _make_circuit_breaker("ollama-embed", settings, circuit_breaker)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        def _do_request() -> list[list[float]]:
            with observe(
                self.settings, "ollama.embed", {"provider": "ollama"}, model=self.model
            ) as span:
                response = httpx.post(
                    f"{self.url}/api/embed",
                    timeout=REQUEST_TIMEOUT,
                    json={"model": self.model, "input": texts, "truncate": False, "keep_alive": 0},
                )
                response.raise_for_status()
                data = response.json()
                vectors = [[float(value) for value in vector] for vector in data["embeddings"]]
                track_usage(span, data.get("prompt_eval_count"))
                return vectors

        try:
            vectors = _run_with_breaker(self.circuit_breaker, _do_request)
        except CircuitOpenError:
            raise
        except (httpx.HTTPError, KeyError, ValueError, TypeError, OverflowError) as exc:
            raise ModelError(
                "Ollama embeddings could not complete the request.",
                transient=_is_transient_provider_error(exc),
            ) from None
        if len(vectors) == len(texts) and all(
            len(vector) == VECTOR_DIMENSIONS and all(map(math.isfinite, vector)) and any(vector)
            for vector in vectors
        ):
            return vectors
        raise ModelError("Ollama embeddings have an unexpected shape or values.")
