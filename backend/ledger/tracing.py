"""Optional Langfuse spans with no raw financial documents or prompts."""

import logging
from contextlib import ExitStack, contextmanager, suppress
from decimal import Decimal
from functools import lru_cache

from langfuse import Langfuse
from pydantic import SecretStr

from ledger.config import Settings

logger = logging.getLogger(__name__)
METADATA_KEYS = frozenset(
    {
        "provider",
        "model",
        "content_type",
        "byte_count",
        "page_count",
        "input_count",
        "result_count",
        "tool_count",
        "input_tokens",
        "output_tokens",
        "source_count",
        "outcome",
        "route",
    }
)


@lru_cache(maxsize=4)
def _client(public_key: str, secret_key: str, base_url: str | None) -> Langfuse:
    return Langfuse(public_key=public_key, secret_key=secret_key, base_url=base_url)


def _safe_fields(metadata: dict | None) -> dict:
    return {
        key: value
        for key, value in (metadata or {}).items()
        if key in METADATA_KEYS and type(value) in (str, int, bool, float)
    }


def secret(value: str | SecretStr | None) -> str | None:
    return value.get_secret_value() if isinstance(value, SecretStr) else value


def track_usage(
    span,
    input_count: object,
    output_count: object = None,
    *,
    cost_usd: tuple[Decimal, Decimal] | None = None,
) -> None:
    """Attach token counts and, when the model is priced, the (input, output) USD cost."""
    counts = {
        key: count
        for key, count in (("input", input_count), ("output", output_count))
        if type(count) is int and count >= 0
    }
    if span is None or not counts:
        return
    details: dict = {"usage_details": counts}
    if cost_usd is not None:
        input_cost, output_cost = (float(value) for value in cost_usd)
        details["cost_details"] = {
            "input": input_cost,
            "output": output_cost,
            "total": input_cost + output_cost,
        }
    with suppress(Exception):
        span.update(**details)


def trace_event(settings: Settings | None, name: str, metadata: dict) -> None:
    """Record a zero-length span for an outcome decided outside any open span."""
    with observe(settings, name, metadata):
        pass


@contextmanager
def observe(
    settings: Settings | None,
    name: str,
    metadata: dict | None = None,
    *,
    model: str | None = None,
):
    public_key = secret(getattr(settings, "langfuse_public_key", None))
    secret_key = secret(getattr(settings, "langfuse_secret_key", None))
    if not public_key or not secret_key:
        yield None
        return
    stack = ExitStack()
    try:
        client = _client(public_key, secret_key, settings.langfuse_base_url)
        observation_options = (
            {"as_type": "generation", "model": model} if model else {"as_type": "span"}
        )
        span = stack.enter_context(
            client.start_as_current_observation(
                name=name,
                metadata=_safe_fields(metadata),
                **observation_options,
            )
        )
    except Exception:
        logger.warning("Langfuse tracing is unavailable.")
        yield None
        return
    try:
        yield span
    except Exception as error:
        # Record the error category only. Closing the stack normally prevents
        # exporter context managers from recording the exception text.
        with suppress(Exception):
            span.update(level="ERROR", status_message=type(error).__name__)
        raise
    finally:
        with suppress(Exception):
            stack.close()
