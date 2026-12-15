"""Shared router dependencies, rate limiting, concurrency control, and helpers."""

from __future__ import annotations

import ipaddress
import logging
import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import ValidationError

from ledger import auth
from ledger.config import Settings
from ledger.documents import MAX_FILE_BYTES
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.schemas import DraftValues

logger = logging.getLogger(__name__)

_MAX_UPLOAD_ENVELOPE_BYTES = MAX_FILE_BYTES + 65_536
_RATE_LIMIT_AUTH_PER_MIN = 20
_RATE_LIMIT_GUEST_PER_MIN = 30
_RATE_LIMIT_ASK_PER_MIN = 30
_RATE_LIMIT_UPLOAD_PER_MIN = 20
_RATE_LIMIT_ENTRIES_PER_MIN = 60
_RATE_LIMIT_MATERIALIZE_PER_MIN = 10
_RATE_LIMIT_MAX_BUCKETS = 10_000
_RATE_LIMIT_SWEEP_INTERVAL_SECONDS = 5.0
_HEAVY_CONCURRENCY_LIMIT = 4
_HEAVY_SEMAPHORE_TIMEOUT = 30.0


class AppState(Protocol):
    """Typed view of FastAPI ``app.state`` attributes used by route handlers."""

    settings: Settings
    pool: Any
    provider: Any
    embedder: Any
    originals: Any
    approval: Any
    rate_limiter: SlidingWindowRateLimiter
    heavy_semaphore: threading.Semaphore
    heavy_semaphore_timeout: float


class SlidingWindowRateLimiter:
    """Thread-safe bounded in-memory sliding-window rate limiter with O(1) LRU eviction."""

    def __init__(
        self,
        *,
        max_buckets: int = _RATE_LIMIT_MAX_BUCKETS,
        sweep_interval_seconds: float = _RATE_LIMIT_SWEEP_INTERVAL_SECONDS,
    ) -> None:
        self._lock = threading.Lock()
        self._max_buckets = max(1, int(max_buckets))
        self._sweep_interval_seconds = max(0.0, float(sweep_interval_seconds))
        self._last_sweep = 0.0
        self._buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def check(
        self,
        bucket: str,
        key: str,
        limit: int,
        window_seconds: int = 60,
    ) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        full_key = (bucket, key)
        with self._lock:
            if (
                len(self._buckets) > self._max_buckets // 2
                and (now - self._last_sweep) >= self._sweep_interval_seconds
            ):
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._buckets[k]
                self._last_sweep = now

            hits = self._buckets.get(full_key)
            if hits is None:
                while len(self._buckets) >= self._max_buckets:
                    self._buckets.popitem(last=False)
                hits = deque()
                self._buckets[full_key] = hits
            else:
                self._buckets.move_to_end(full_key)

            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, math.ceil(window_seconds - (now - hits[0])))
                return False, retry_after
            hits.append(now)
            return True, 0


def _parse_trusted_proxies(
    raw: str | None,
) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    if not raw:
        return []
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in raw.split(","):
        cleaned = item.strip()
        if not cleaned:
            continue
        try:
            networks.append(ipaddress.ip_network(cleaned, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXY_IPS entry: %s", cleaned)
    return networks


def _is_trusted_proxy(
    host: str, networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network]
) -> bool:
    if not networks or not host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(addr in net for net in networks)


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client and request.client.host else "unknown"
    state = getattr(getattr(request, "app", None), "state", None)
    settings = getattr(state, "settings", None)
    raw_proxies = getattr(settings, "trusted_proxy_ips", "") if settings else ""
    trusted_networks = _parse_trusted_proxies(raw_proxies)
    if trusted_networks and _is_trusted_proxy(peer, trusted_networks):
        xff = request.headers.get("x-forwarded-for") or ""
        if xff:
            hops = [part.strip() for part in xff.split(",") if part.strip()]
            for hop in reversed(hops):
                try:
                    ipaddress.ip_address(hop)
                except ValueError:
                    continue
                if not _is_trusted_proxy(hop, trusted_networks):
                    return hop
        real_ip = (request.headers.get("x-real-ip") or "").strip()
        if real_ip:
            try:
                ipaddress.ip_address(real_ip)
                return real_ip
            except ValueError:
                pass
    return peer


def _parse_allowed_origins(raw: str | None) -> set[str]:
    if not raw:
        return set()
    return {item.strip().rstrip("/").lower() for item in raw.split(",") if item.strip()}


def get_state(request: Request) -> AppState:
    """Return the FastAPI application state container."""
    return request.app.state


def require_user_id(request: Request) -> UUID:
    """Resolve the effective authenticated (or auto-demo) user ID, raising 401 when required."""
    return auth.effective_user_id(request)


def resolve_user_id(request: Request) -> UUID | None:
    """Resolve the signed-in user ID if present, raising 401 only on invalid/expired cookies."""
    user = auth.resolve_session_user_strict(request)
    if user is None:
        return None
    raw_id = user["id"]
    return raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))


def _enforce_rate_limit(
    request: Request,
    bucket: str,
    limit: int,
    *,
    subject: str | None = None,
    window_seconds: int = 60,
) -> None:
    state = get_state(request)
    settings = getattr(state, "settings", None)
    if settings is not None and not settings.rate_limit_enabled:
        return
    limiter: SlidingWindowRateLimiter | None = getattr(state, "rate_limiter", None)
    if limiter is None:
        return
    key = subject or f"ip:{_client_ip(request)}"
    allowed, retry_after = limiter.check(bucket, key, limit, window_seconds=window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


def _user_or_ip_subject(request: Request, user_id: UUID) -> str:
    if auth.SESSION_COOKIE in request.cookies:
        return f"user:{user_id}"
    return f"ip:{_client_ip(request)}"


def _enforce_user_and_ip_rate_limit(
    request: Request,
    bucket: str,
    limit: int,
    user_id: UUID,
    *,
    window_seconds: int = 60,
) -> None:
    if auth.SESSION_COOKIE in request.cookies:
        _enforce_rate_limit(
            request,
            bucket,
            limit,
            subject=f"user:{user_id}",
            window_seconds=window_seconds,
        )
        _enforce_rate_limit(
            request,
            f"{bucket}:ip",
            limit * 2,
            subject=f"ip:{_client_ip(request)}",
            window_seconds=window_seconds,
        )
    else:
        _enforce_rate_limit(
            request,
            bucket,
            limit,
            subject=f"ip:{_client_ip(request)}",
            window_seconds=window_seconds,
        )


@contextmanager
def _heavy_work_slot(request: Request) -> Iterator[None]:
    state = get_state(request)
    semaphore: threading.Semaphore | None = getattr(state, "heavy_semaphore", None)
    if semaphore is None:
        yield
        return
    timeout = float(getattr(state, "heavy_semaphore_timeout", _HEAVY_SEMAPHORE_TIMEOUT))
    if not semaphore.acquire(timeout=timeout):
        raise HTTPException(
            status_code=503,
            detail="The server is busy processing other requests. Please try again shortly.",
        )
    try:
        yield
    finally:
        semaphore.release()


def _put_original(
    originals: Any, digest: str, data: bytes, media_type: str, user_id: UUID
) -> None:
    try:
        originals.put(digest, data, media_type, user_id=user_id)
    except TypeError:
        originals.put(digest, data, media_type)


def _get_original(originals: Any, digest: str, user_id: UUID) -> bytes:
    try:
        return originals.get(digest, user_id=user_id)
    except TypeError:
        return originals.get(digest)


def _delete_original(
    originals: Any, digest: str, user_id: UUID, *, delete_legacy: bool = False
) -> None:
    delete_fn = getattr(originals, "delete", None)
    if not callable(delete_fn):
        return
    try:
        try:
            if delete_legacy:
                delete_fn(digest, user_id=user_id, delete_legacy=True)
            else:
                delete_fn(digest, user_id=user_id)
        except TypeError:
            try:
                delete_fn(digest, user_id=user_id)
            except TypeError:
                delete_fn(digest)
    except Exception as exc:
        logger.warning("Could not purge original %s from storage: %s", digest, exc)


def _restart_approval_threads(state: Any, reverted_docs: list[dict]) -> None:
    approval = getattr(state, "approval", None)
    if approval is None or not reverted_docs:
        return
    restart = getattr(approval, "restart", None)
    for doc in reverted_docs:
        raw_draft = doc.get("draft")
        if isinstance(raw_draft, DraftValues):
            doc_draft = raw_draft
        elif raw_draft:
            doc_draft = DraftValues.model_validate(raw_draft)
        else:
            doc_draft = DraftValues()
        if callable(restart):
            restart(doc["id"], doc_draft)
        else:
            approval.start(doc["id"], doc_draft)


def index_document_compat(connection: Any, document_id: UUID, pages: Any, embedder: Any) -> None:
    """Invoke ``ledger.api.index_document`` dynamically so test monkeypatches apply."""
    import ledger.api as api_mod

    api_mod.index_document(connection, document_id, pages, embedder)


def provider_http_exception(
    exc: TokenBudgetExceededError | ProviderRateLimitError | ModelError | ValidationError,
    *,
    model_error_detail: str,
) -> HTTPException:
    """Translate provider/model failures into consistent HTTPException responses."""
    if isinstance(exc, TokenBudgetExceededError):
        return HTTPException(status_code=429, detail=str(exc))
    if isinstance(exc, ProviderRateLimitError):
        headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
        return HTTPException(status_code=429, detail=str(exc), headers=headers)
    return HTTPException(status_code=502, detail=model_error_detail)
