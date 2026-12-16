"""Ollama chat and embedding adapters with circuit-breaker protection."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from typing import Any

import httpx

from ledger.circuit_breaker import CircuitBreaker
from ledger.config import Settings
from ledger.tracing import observe, track_usage

from .base import (
    REQUEST_TIMEOUT,
    VECTOR_DIMENSIONS,
    ModelError,
    ModelProvider,
    Tool,
    ToolCall,
    _estimate_tokens,
    _make_circuit_breaker,
    _openai_style_tool_calls,
    _run_with_breaker,
    map_provider_errors,
)
from .prompts import _tool_prompt, tool_instructions
from .sanitizers import Structured
from .usage import TokenUsage

logger = logging.getLogger(__name__)

_HTTP_ERRORS = (httpx.HTTPError, KeyError, TypeError, ValueError)
_SMALL_CONTEXT = 4096
_LARGE_CONTEXT = 12288
_NUM_PREDICT = 1024


def _estimate_prompt_tokens(prompt: str) -> int:
    """Estimate a prompt's tokens to pick a context window; this is a heuristic, not a count.

    ASCII text (English and JSON) averages three to four characters per token and is counted
    at 2.5. Georgian, CJK and other scripts often take a token or more per character, so each
    other character counts as one token. Ollama drops the start of a prompt that does not fit,
    and the start holds the system prompt with its injection rules.
    """
    ascii_chars = len(prompt.encode("ascii", "ignore"))
    return ascii_chars * 2 // 5 + len(prompt) - ascii_chars


def _context_size(prompt: str) -> int:
    """Return the smaller window when the prompt and a full reply fit it; it is faster and
    lighter on a local model."""
    needed = _estimate_prompt_tokens(prompt) + _NUM_PREDICT
    if needed <= _SMALL_CONTEXT:
        return _SMALL_CONTEXT
    if needed > _LARGE_CONTEXT:
        logger.warning(
            "An Ollama prompt of about %d tokens may not fit the %d-token context window.",
            needed,
            _LARGE_CONTEXT,
        )
    return _LARGE_CONTEXT


def _message_text(message: dict) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else ""


class OllamaProvider(ModelProvider):
    name = "ollama"
    label = "Ollama"

    def __init__(
        self,
        url: str,
        model: str,
        settings: Settings | None = None,
        *,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        super().__init__(
            model,
            settings,
            circuit_breaker=_make_circuit_breaker(self.name, settings, circuit_breaker),
        )
        self.url = url.rstrip("/")

    def _chat(self, messages: list[dict[str, str]], **options: Any) -> dict:
        prompt = "".join(message["content"] for message in messages)
        if tools := options.get("tools"):
            # The chat template renders every tool definition into the prompt.
            prompt += json.dumps(tools)
        payload = {
            "model": self.model,
            "messages": messages,
            "think": False,
            "stream": False,
            "options": {
                "temperature": 0,
                "num_ctx": _context_size(prompt),
                "num_predict": _NUM_PREDICT,
            },
            **options,
        }

        def request() -> dict:
            response = httpx.post(f"{self.url}/api/chat", json=payload, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data["message"], dict):
                raise ValueError("Invalid Ollama payload")
            return data

        with map_provider_errors(
            self.label, "Ollama could not complete the request.", _HTTP_ERRORS
        ):
            data = self._send(
                "chat",
                request,
                usage=lambda data: TokenUsage.from_counts(
                    data.get("prompt_eval_count"), data.get("eval_count")
                ),
                estimate=_estimate_tokens(len(prompt), _NUM_PREDICT),
            )
        return data["message"]

    def structured(self, schema: type[Structured], system: str, text: str) -> Structured:
        json_schema = schema.model_json_schema()
        json_schema["required"] = list(json_schema["properties"])
        instructions = (
            f"{system}\nUse this JSON schema. Include every key.\n{json.dumps(json_schema)}"
        )
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": text},
        ]
        with map_provider_errors(
            self.label, "Ollama returned an invalid structured response.", (ValueError,)
        ):
            return self._structured_from_text(
                schema,
                messages,
                lambda conversation: _message_text(self._chat(conversation, format=json_schema)),
            )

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
        message = self._chat(
            [
                {"role": "system", "content": tool_instructions(categories)},
                {
                    "role": "user",
                    "content": _tool_prompt(
                        question, month, history=history, period_label=period_label
                    ),
                },
            ],
            tools=[tool.ollama() for tool in tools],
        )
        return _openai_style_tool_calls(message, self.label)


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

        with map_provider_errors(
            "Ollama",
            "Ollama embeddings could not complete the request.",
            (*_HTTP_ERRORS, OverflowError),
        ):
            vectors = _run_with_breaker(self.circuit_breaker, _do_request)
        if len(vectors) == len(texts) and all(
            len(vector) == VECTOR_DIMENSIONS and all(map(math.isfinite, vector)) and any(vector)
            for vector in vectors
        ):
            return vectors
        raise ModelError("Ollama embeddings have an unexpected shape or values.")
