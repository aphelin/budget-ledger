"""The application state the API and its services share, and the heavy-work slots."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Protocol

from psycopg_pool import ConnectionPool

from ledger.approval import ApprovalFlow
from ledger.config import Settings
from ledger.providers import Embedder, ModelProvider
from ledger.storage import Originals

if TYPE_CHECKING:
    from ledger.routers.deps import SlidingWindowRateLimiter

HEAVY_CONCURRENCY_LIMIT = 4
HEAVY_SEMAPHORE_TIMEOUT = 30.0


class AppState(Protocol):
    """Typed view of the FastAPI ``app.state`` the routes and services use."""

    settings: Settings
    pool: ConnectionPool
    provider: ModelProvider
    embedder: Embedder
    originals: Originals
    approval: ApprovalFlow
    rate_limiter: SlidingWindowRateLimiter
    heavy_semaphore: threading.Semaphore
    heavy_semaphore_timeout: float


class HeavyWorkBusy(Exception):
    """No heavy-work slot freed up in time."""


@contextmanager
def heavy_work_slot(state: AppState, *, wait: bool = True) -> Iterator[None]:
    """Hold one of the slots that bound concurrent OCR, model and embedding calls.

    With ``wait=False`` a busy server raises ``HeavyWorkBusy`` at once instead of after the
    timeout, for work nobody waits on.
    """
    semaphore = state.heavy_semaphore
    acquired = (
        semaphore.acquire(timeout=state.heavy_semaphore_timeout)
        if wait
        else semaphore.acquire(blocking=False)
    )
    if not acquired:
        raise HeavyWorkBusy
    try:
        yield
    finally:
        semaphore.release()
