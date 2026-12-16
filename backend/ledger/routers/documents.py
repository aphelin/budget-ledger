"""Document upload, original file streaming, and human review endpoints."""

from __future__ import annotations

from urllib.parse import quote
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from pydantic import ValidationError

from ledger import db
from ledger.documents import MAX_FILE_BYTES, DocumentError
from ledger.errors import NotFound
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.routers.deps import (
    _RATE_LIMIT_UPLOAD_PER_MIN,
    CurrentUser,
    Pool,
    State,
    limit_per_user,
    provider_http_exception,
    rate_limit_writes,
)
from ledger.schemas import Document, DocumentList, ReviewRequest
from ledger.services import documents as document_service

router = APIRouter(tags=["documents"], dependencies=[Depends(rate_limit_writes)])

_INLINE_TYPES = ("application/pdf", "image/png", "image/jpeg", "text/plain")


@router.get("/api/documents")
def list_uploads(pool: Pool, user_id: CurrentUser) -> DocumentList:
    with pool.connection() as connection:
        return DocumentList(documents=db.list_documents(connection, user_id=user_id))


@router.post(
    "/api/documents",
    status_code=201,
    dependencies=[Depends(limit_per_user("documents_upload", _RATE_LIMIT_UPLOAD_PER_MIN))],
)
def upload_file(state: State, user_id: CurrentUser, file: UploadFile) -> Document:
    try:
        data = file.file.read(MAX_FILE_BYTES + 1)
        return document_service.upload_document(state, user_id, file.filename, data)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except (
        TokenBudgetExceededError,
        ProviderRateLimitError,
        ModelError,
        ValidationError,
    ) as exc:
        raise provider_http_exception(
            exc, model_error_detail="The model could not process this document."
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The original file could not be stored."
        ) from exc
    finally:
        file.file.close()


@router.get("/api/documents/{document_id}")
def get_document(pool: Pool, user_id: CurrentUser, document_id: UUID) -> Document:
    # Unlike the list, this also returns the notes behind billed subscription charges, so an
    # entry can always name its own document.
    with pool.connection() as connection:
        row = db.find_document(connection, document_id, user_id=user_id)
    if row is None:
        raise NotFound("Document not found.")
    return db.document_from_row(row)


@router.get("/api/documents/{document_id}/file")
def original_file(
    state: State, user_id: CurrentUser, document_id: UUID, download: bool = False
) -> Response:
    try:
        row, data = document_service.original_file(state, user_id, document_id)
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The original file could not be opened."
        ) from exc
    inline = not download and row["media_type"].startswith(_INLINE_TYPES)
    return Response(
        content=data,
        media_type=row["media_type"],
        headers={
            "Content-Disposition": (
                f"{'inline' if inline else 'attachment'}; "
                f"filename*=UTF-8''{quote(row['filename'], safe='')}"
            ),
            "Content-Security-Policy": (
                "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; "
                "frame-ancestors 'self'; sandbox"
            ),
            "X-Frame-Options": "SAMEORIGIN",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/api/documents/{document_id}/review")
def review(
    state: State, user_id: CurrentUser, document_id: UUID, payload: ReviewRequest
) -> Document:
    try:
        return document_service.review_document(
            state, user_id, document_id, payload.decision, payload.draft
        )
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
