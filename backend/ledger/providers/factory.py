"""Factory functions for constructing model providers and embedders from Settings."""

from __future__ import annotations

from ledger.circuit_breaker import CircuitBreaker
from ledger.config import Settings
from ledger.tracing import secret

from .anthropic_adapter import AnthropicProvider
from .base import DEFAULT_MODELS, Embedder, ModelError, ModelProvider
from .cerebras import CerebrasProvider
from .fixture import FixtureEmbedder, FixtureProvider
from .ollama import OllamaEmbedder, OllamaProvider
from .openai_adapter import OpenAIProvider


def _build_breaker(name: str, settings: Settings) -> CircuitBreaker:
    return CircuitBreaker(
        name=name,
        failure_threshold=settings.circuit_breaker_failure_threshold,
        recovery_timeout=settings.circuit_breaker_recovery_seconds,
    )


def build_provider(settings: Settings) -> ModelProvider:
    """Build the configured provider. Cerebras is capped by ``cerebras_max_tokens`` and OpenAI
    and Anthropic by ``llm_max_tokens`` (no cap when unset). Usage is counted in memory until
    the app attaches a durable store with ``provider.attach_usage_store(...)``."""
    provider = settings.llm_provider
    model = settings.llm_model or DEFAULT_MODELS.get(provider)
    if provider == "fixture":
        return FixtureProvider()
    if provider == "ollama":
        return OllamaProvider(
            str(settings.ollama_url),
            model,
            settings,
            circuit_breaker=_build_breaker("ollama", settings),
        )
    if provider == "cerebras" and (key := (secret(settings.cerebras_api_key) or "").strip()):
        return CerebrasProvider(
            key,
            model,
            base_url=settings.cerebras_base_url,
            max_tokens=settings.cerebras_max_tokens,
            settings=settings,
            circuit_breaker=_build_breaker("cerebras", settings),
        )
    if provider == "openai" and (key := (secret(settings.openai_api_key) or "").strip()):
        return OpenAIProvider(
            key,
            model,
            settings,
            circuit_breaker=_build_breaker("openai", settings),
            token_limit=settings.llm_max_tokens,
        )
    if provider == "anthropic" and (key := (secret(settings.anthropic_api_key) or "").strip()):
        return AnthropicProvider(
            key,
            model,
            settings,
            circuit_breaker=_build_breaker("anthropic", settings),
            token_limit=settings.llm_max_tokens,
        )
    raise ModelError("Configure an API key for the selected hosted model provider.")


def build_embedder(settings: Settings) -> Embedder:
    if settings.llm_provider == "fixture":
        return FixtureEmbedder()
    return OllamaEmbedder(
        str(settings.ollama_url),
        settings.embedding_model,
        settings,
        circuit_breaker=_build_breaker("ollama-embed", settings),
    )
