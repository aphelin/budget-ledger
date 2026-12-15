"""FastAPI application factory, lifespan, middleware, and global error handlers."""

from __future__ import annotations

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.errors import CheckViolation, DataError, ForeignKeyViolation, UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ledger import auth, db, subscriptions
from ledger.approval import ApprovalFlow
from ledger.circuit_breaker import CircuitOpenError
from ledger.config import Settings
from ledger.providers import build_embedder, build_provider
from ledger.routers import ALL_ROUTERS
from ledger.routers.deps import (  # noqa: F401
    _HEAVY_CONCURRENCY_LIMIT,
    _HEAVY_SEMAPHORE_TIMEOUT,
    _MAX_UPLOAD_ENVELOPE_BYTES,
    _RATE_LIMIT_ASK_PER_MIN,
    _RATE_LIMIT_AUTH_PER_MIN,
    _RATE_LIMIT_ENTRIES_PER_MIN,
    _RATE_LIMIT_GUEST_PER_MIN,
    _RATE_LIMIT_MATERIALIZE_PER_MIN,
    _RATE_LIMIT_MAX_BUCKETS,
    _RATE_LIMIT_SWEEP_INTERVAL_SECONDS,
    _RATE_LIMIT_UPLOAD_PER_MIN,
    AppState,
    SlidingWindowRateLimiter,
    _client_ip,
    _delete_original,
    _enforce_rate_limit,
    _enforce_user_and_ip_rate_limit,
    _get_original,
    _heavy_work_slot,
    _is_trusted_proxy,
    _parse_allowed_origins,
    _parse_trusted_proxies,
    _put_original,
    _restart_approval_threads,
    _user_or_ip_subject,
)
from ledger.search import index_document  # noqa: F401
from ledger.storage import Originals

logger = logging.getLogger(__name__)


class _PayloadTooLargeError(Exception):
    """Raised internally when a streamed upload body exceeds the byte ceiling."""


class _UploadSizeLimitMiddleware:
    """Enforce the 8 MiB upload limit on POST /api/documents even without Content-Length."""

    def __init__(self, app, max_body_bytes: int = _MAX_UPLOAD_ENVELOPE_BYTES) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != "/api/documents"
        ):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or ())
        raw_length = headers.get(b"content-length", b"").decode("latin-1").strip()
        if raw_length.isdecimal() and (
            len(raw_length) > 10 or int(raw_length) > self.max_body_bytes
        ):
            response = JSONResponse(
                {"detail": "The maximum upload size is 8 MiB."}, status_code=413
            )
            await response(scope, receive, send)
            return

        total_bytes = 0
        exceeded = False

        async def limited_receive():
            nonlocal total_bytes, exceeded
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body", b"")
                total_bytes += len(chunk)
                if total_bytes > self.max_body_bytes:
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
            response = JSONResponse(
                {"detail": "The maximum upload size is 8 MiB."}, status_code=413
            )
            await response(scope, receive, send)


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        config = settings or Settings()
        provider = build_provider(config)
        embedder = build_embedder(config)
        originals = Originals(config)
        try:
            with (
                ConnectionPool(
                    config.database_url,
                    min_size=1,
                    max_size=8,
                    timeout=5,
                    open=False,
                    kwargs={"row_factory": dict_row},
                ) as pool,
                ConnectionPool(
                    config.database_url,
                    min_size=1,
                    max_size=4,
                    timeout=5,
                    open=False,
                    kwargs={"row_factory": dict_row, "autocommit": True, "prepare_threshold": 0},
                ) as checkpoint_pool,
            ):
                db.setup(pool)
                originals.ensure_bucket()
                checkpointer = PostgresSaver(checkpoint_pool)
                checkpointer.setup()

                if config.llm_provider != "fixture":
                    try:
                        with pool.connection() as connection:
                            counts = connection.execute(
                                """
                                SELECT
                                    (SELECT COUNT(*) FROM documents WHERE user_id = %s) AS demo_docs,
                                    (SELECT COUNT(*) FROM subscriptions WHERE user_id = %s) AS demo_subs
                                """,
                                (auth.DEMO_USER_ID, auth.DEMO_USER_ID),
                            ).fetchone()
                            if (
                                isinstance(counts, dict)
                                and int(counts.get("demo_docs") or 0) >= 50
                                and int(counts.get("demo_subs") or 0) == 0
                            ):
                                subscriptions.seed_demo_subscriptions(
                                    connection, user_id=auth.DEMO_USER_ID
                                )
                    except Exception as exc:
                        logger.warning("Could not seed demo subscriptions on startup: %s", exc)

                application.state.settings = config
                application.state.pool = pool
                application.state.provider = provider
                application.state.embedder = embedder
                application.state.originals = originals
                application.state.approval = ApprovalFlow(checkpointer)
                yield
        finally:
            originals.close()

    initial_settings = settings if settings is not None else Settings()
    expose_openapi = initial_settings.expose_openapi
    application = FastAPI(
        title="Budget Ledger",
        lifespan=lifespan,
        docs_url="/docs" if expose_openapi else None,
        redoc_url="/redoc" if expose_openapi else None,
        openapi_url="/openapi.json" if expose_openapi else None,
    )
    application.state.rate_limiter = SlidingWindowRateLimiter()
    application.state.heavy_semaphore = threading.Semaphore(_HEAVY_CONCURRENCY_LIMIT)
    application.state.heavy_semaphore_timeout = _HEAVY_SEMAPHORE_TIMEOUT
    application.add_middleware(_UploadSizeLimitMiddleware)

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

    @application.exception_handler(CircuitOpenError)
    async def handle_circuit_open(_request: Request, exc: CircuitOpenError) -> JSONResponse:
        return JSONResponse(
            {"detail": "Upstream AI provider is temporarily unavailable. Please retry shortly."},
            status_code=503,
            headers={"Retry-After": str(exc.retry_after)},
        )

    @application.middleware("http")
    async def guard_local_requests(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
            if sec_fetch_site in {"cross-site", "same-site"}:
                return JSONResponse(
                    {"detail": "Send requests from the Budget Ledger page."}, status_code=403
                )
            origin = (request.headers.get("origin") or "").strip()
            referer = (request.headers.get("referer") or "").strip()
            source_header = origin or referer
            if source_header:
                app_settings = getattr(request.app.state, "settings", None)
                allowed_origins = _parse_allowed_origins(
                    getattr(app_settings, "allowed_origins", "") if app_settings else ""
                )
                parsed = urlsplit(source_header)
                if not parsed.scheme or not parsed.netloc:
                    return JSONResponse({"detail": "Origin is not allowed."}, status_code=403)
                candidate_origin = f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"
                if allowed_origins:
                    if candidate_origin not in allowed_origins:
                        return JSONResponse(
                            {"detail": "Origin is not allowed."}, status_code=403
                        )
                else:
                    request_host = (
                        (request.headers.get("host") or request.url.netloc or "").strip().lower()
                    )
                    expected_scheme = "https" if auth._is_https_request(request) else "http"
                    if (
                        parsed.scheme.lower() != expected_scheme
                        or parsed.netloc.lower() != request_host
                    ):
                        return JSONResponse(
                            {"detail": "Origin is not allowed."}, status_code=403
                        )
        return await call_next(request)

    for router in ALL_ROUTERS:
        application.include_router(router)

    return application


app = create_app()
