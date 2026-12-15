"""Optional Langfuse spans with no raw financial documents or prompts."""

import logging
from contextlib import ExitStack, contextmanager, suppress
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


def track_usage(span, input_count: object, output_count: object = None) -> None:
    counts = {
        key: count
        for key, count in (("input", input_count), ("output", output_count))
        if type(count) is int and count >= 0
    }
    if span is not None and counts:
        with suppress(Exception):
            span.update(usage_details=counts)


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
