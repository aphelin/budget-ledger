"""FastAPI application factory, lifespan, middleware, and global error handlers."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.errors import (
    CheckViolation,
    DataError,
    DeadlockDetected,
    ForeignKeyViolation,
    SerializationFailure,
    UniqueViolation,
)
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ledger import auth, db, subscriptions
from ledger.approval import ApprovalFlow
from ledger.circuit_breaker import CircuitOpenError
from ledger.config import Settings
from ledger.errors import Conflict, NotFound
from ledger.providers import PostgresUsageStore, build_embedder, build_provider
from ledger.routers import ALL_ROUTERS
from ledger.routers.deps import (
    _MAX_UPLOAD_ENVELOPE_BYTES,
    SlidingWindowRateLimiter,
    _parse_allowed_origins,
)
from ledger.schemas import configure_ledger_timezone
from ledger.services.common import document_draft
from ledger.services.recurring import bill_all_users
from ledger.state import HEAVY_CONCURRENCY_LIMIT, HEAVY_SEMAPHORE_TIMEOUT, HeavyWorkBusy
from ledger.storage import Originals

logger = logging.getLogger(__name__)

# Due subscription cycles are billed at startup and then on this timer, so they reach the
# ledger without any read having to write. The dashboard also bills a user's cycles on load.
BILLING_INTERVAL_SECONDS = 15 * 60


_MAX_BODY_BYTES = 64 * 1024
# Routes that legitimately send more than a small JSON object.
_MAX_BODY_BYTES_BY_ROUTE = {
    ("POST", "/api/documents"): _MAX_UPLOAD_ENVELOPE_BYTES,
    # Up to 12 history turns of 4,000 characters, at up to 4 bytes per character.
    ("POST", "/api/ask"): 256 * 1024,
    # Up to 32 categories with 32 subcategories each, labels at up to 4 bytes per character.
    ("PUT", "/api/categories"): 1024 * 1024,
}


class _PayloadTooLargeError(Exception):
    """Raised internally when a streamed request body exceeds the byte ceiling."""


class _BodySizeLimitMiddleware:
    """Cap every request body before a route buffers it, even without Content-Length."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        route = (scope.get("method"), scope.get("path"))
        max_body_bytes = _MAX_BODY_BYTES_BY_ROUTE.get(route, _MAX_BODY_BYTES)
        detail = (
            "The maximum upload size is 8 MiB."
            if route == ("POST", "/api/documents")
            else "The request body is too large."
        )

        headers = dict(scope.get("headers") or ())
        raw_length = headers.get(b"content-length", b"").decode("latin-1").strip()
        if raw_length.isdecimal() and (
            len(raw_length) > 10 or int(raw_length) > max_body_bytes
        ):
            await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)
            return

        total_bytes = 0
        exceeded = False

        async def limited_receive():
            nonlocal total_bytes, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                total_bytes += len(message.get("body", b""))
                if total_bytes > max_body_bytes:
                    exceeded = True
                    raise _PayloadTooLargeError()
            return message

        response_started = False

        async def tracked_send(message):
            nonlocal response_started
            if exceeded:
                return
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _PayloadTooLargeError:
            exceeded = True

        if exceeded and not response_started:
            await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)


def _reopen_pending_reviews(pool: ConnectionPool, approval: ApprovalFlow) -> None:
    """Give every pending document a review thread that waits for its decision."""
    with pool.connection() as connection:
        db.lock(connection, "ledger:setup")
        flow = approval.in_transaction(connection)
        reopened = sum(
            flow.reopen(row["id"], document_draft(row["draft"]))
            for row in db.pending_documents(connection)
        )
    if reopened:
        logger.info("Reopened %d review threads that were not waiting for a review.", reopened)


def _seed_demo_subscriptions(pool: ConnectionPool) -> None:
    """Give a seeded demo workspace its subscriptions if it has none yet."""
    with pool.connection() as connection:
        counts = connection.execute(
            """
            SELECT
                (SELECT count(*) FROM documents WHERE user_id = %(user_id)s) AS documents,
                (SELECT count(*) FROM subscriptions WHERE user_id = %(user_id)s) AS subscriptions
            """,
            {"user_id": auth.DEMO_USER_ID},
        ).fetchone()
        if counts["documents"] >= 50 and counts["subscriptions"] == 0:
            subscriptions.seed_demo_subscriptions(connection, user_id=auth.DEMO_USER_ID)


async def _bill_due_subscriptions(pool: ConnectionPool, originals: Originals) -> None:
    """Bill every user's due subscription cycles now and then every BILLING_INTERVAL_SECONDS."""
    while True:
        try:
            billed = await asyncio.to_thread(bill_all_users, pool, originals)
        except Exception:
            # The timer must outlive a failed run; the next run bills whatever is still due.
            logger.exception("Scheduled subscription billing failed.")
        else:
            if billed:
                logger.info("Billed %d due subscription cycles.", billed)
        await asyncio.sleep(BILLING_INTERVAL_SECONDS)


def _open_pool(settings: Settings) -> ConnectionPool:
    return ConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=8,
        timeout=5,
        open=False,
        kwargs={"row_factory": dict_row},
    )


def _prepare_database(pool: ConnectionPool, settings: Settings) -> ApprovalFlow:
    """Migrate the schema and the review checkpoints, and repair review threads."""
    db.setup(pool)
    # The checkpoint migrations build indexes concurrently, which needs autocommit.
    with PostgresSaver.from_conn_string(settings.database_url) as setup_saver:
        setup_saver.setup()
    approval = ApprovalFlow(PostgresSaver(pool))
    _reopen_pending_reviews(pool, approval)
    if settings.llm_provider != "fixture":
        try:
            _seed_demo_subscriptions(pool)
        except Exception as exc:
            logger.warning("Could not seed demo subscriptions on startup: %s", exc)
    return approval


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        current: Settings = application.state.settings
        configure_ledger_timezone(current.ledger_timezone)
        provider = build_provider(current)
        originals = Originals(current)
        try:
            with _open_pool(current) as pool:
                approval = _prepare_database(pool, current)
                provider.attach_usage_store(PostgresUsageStore(pool))
                originals.ensure_bucket()
                application.state.pool = pool
                application.state.provider = provider
                application.state.embedder = build_embedder(current)
                application.state.originals = originals
                application.state.approval = approval
                billing = asyncio.create_task(_bill_due_subscriptions(pool, originals))
                try:
                    yield
                finally:
                    billing.cancel()
                    with suppress(asyncio.CancelledError):
                        await billing
        finally:
            originals.close()

    application = FastAPI(
        title="Budget Ledger",
        lifespan=lifespan,
        docs_url="/docs" if config.expose_openapi else None,
        redoc_url="/redoc" if config.expose_openapi else None,
        openapi_url="/openapi.json" if config.expose_openapi else None,
    )
    application.state.settings = config
    application.state.rate_limiter = SlidingWindowRateLimiter()
    application.state.heavy_semaphore = threading.Semaphore(HEAVY_CONCURRENCY_LIMIT)
    application.state.heavy_semaphore_timeout = HEAVY_SEMAPHORE_TIMEOUT
    application.add_middleware(_BodySizeLimitMiddleware)
    _add_error_handlers(application)
    application.middleware("http")(_guard_local_requests)
    for router in ALL_ROUTERS:
        application.include_router(router)
    return application


def _add_error_handlers(application: FastAPI) -> None:
    @application.exception_handler(NotFound)
    async def handle_not_found(_request: Request, exc: NotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @application.exception_handler(Conflict)
    async def handle_conflict(_request: Request, exc: Conflict) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @application.exception_handler(HeavyWorkBusy)
    async def handle_busy(_request: Request, _exc: HeavyWorkBusy) -> JSONResponse:
        return JSONResponse(
            {"detail": "The server is busy processing other requests. Please try again shortly."},
            status_code=503,
        )

    @application.exception_handler(DataError)
    async def handle_db_data_error(_request: Request, _exc: DataError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid input value."}, status_code=422)

    @application.exception_handler(CheckViolation)
    async def handle_db_check_violation(_request: Request, _exc: CheckViolation) -> JSONResponse:
        return JSONResponse({"detail": "Input violates a data constraint."}, status_code=422)

    @application.exception_handler(ForeignKeyViolation)
    async def handle_db_fk_violation(_request: Request, _exc: ForeignKeyViolation) -> JSONResponse:
        return JSONResponse({"detail": "Referenced record does not exist."}, status_code=422)

    @application.exception_handler(UniqueViolation)
    async def handle_db_unique_violation(_request: Request, _exc: UniqueViolation) -> JSONResponse:
        return JSONResponse({"detail": "A conflicting record already exists."}, status_code=409)

    @application.exception_handler(DeadlockDetected)
    @application.exception_handler(SerializationFailure)
    async def handle_db_retryable(_request: Request, _exc: Exception) -> JSONResponse:
        return JSONResponse(
            {"detail": "Another change to the ledger got in the way. Please retry."},
            status_code=409,
        )

    @application.exception_handler(CircuitOpenError)
    async def handle_circuit_open(_request: Request, exc: CircuitOpenError) -> JSONResponse:
        return JSONResponse(
            {"detail": "Upstream AI provider is temporarily unavailable. Please retry shortly."},
            status_code=503,
            headers={"Retry-After": str(exc.retry_after)},
        )


async def _guard_local_requests(request: Request, call_next):
    """Refuse state-changing requests that another site's page sent."""
    if request.method not in auth.SAFE_METHODS:
        refusal = _cross_site_refusal(request)
        if refusal is not None:
            return JSONResponse({"detail": refusal}, status_code=403)
    return await call_next(request)


def _cross_site_refusal(request: Request) -> str | None:
    sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site in {"cross-site", "same-site"}:
        return "Send requests from the Budget Ledger page."
    source = (request.headers.get("origin") or "").strip() or (
        request.headers.get("referer") or ""
    ).strip()
    if not source:
        return None
    parsed = urlsplit(source)
    if not parsed.scheme or not parsed.netloc:
        return "Origin is not allowed."
    scheme, netloc = parsed.scheme.lower(), parsed.netloc.lower()
    allowed_origins = _parse_allowed_origins(request.app.state.settings.allowed_origins)
    if allowed_origins:
        allowed = f"{scheme}://{netloc}" in allowed_origins
    else:
        host = (request.headers.get("host") or request.url.netloc or "").strip().lower()
        expected_scheme = "https" if auth._is_https_request(request) else "http"
        allowed = (scheme, netloc) == (expected_scheme, host)
    return None if allowed else "Origin is not allowed."


app = create_app()
