"""Document upload, original file streaming, and human review endpoints."""

from __future__ import annotations

from hashlib import sha256
from urllib.parse import quote
from uuid import UUID, uuid4

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from pydantic import ValidationError

from ledger import db, subscriptions
from ledger.approval import ApprovalConflict
from ledger.categorize import infer_category
from ledger.documents import (
    MAX_FILE_BYTES,
    DocumentError,
    clean_filename,
    contains_excerpt,
    read_document,
)
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.routers.deps import (
    _RATE_LIMIT_UPLOAD_PER_MIN,
    _delete_original,
    _enforce_user_and_ip_rate_limit,
    _get_original,
    _heavy_work_slot,
    _put_original,
    get_state,
    index_document_compat,
    provider_http_exception,
    require_user_id,
)
from ledger.schemas import Document, DocumentList, DraftValues, ReviewRequest
from ledger.tracing import observe

router = APIRouter(tags=["documents"])


@router.get("/api/documents")
def list_uploads(request: Request) -> DocumentList:
    user_id = require_user_id(request)
    with get_state(request).pool.connection() as connection:
        return DocumentList(documents=db.list_documents(connection, user_id=user_id))


@router.post("/api/documents", status_code=201)
def upload_file(request: Request, file: UploadFile) -> Document:
    state = get_state(request)
    user_id = require_user_id(request)
    _enforce_user_and_ip_rate_limit(
        request,
        "documents_upload",
        _RATE_LIMIT_UPLOAD_PER_MIN,
        user_id,
    )
    try:
        filename = clean_filename(file.filename)
        data = file.file.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise DocumentError("The maximum upload size is 8 MiB.", 413)
        digest = sha256(data).hexdigest()

        with state.pool.connection() as connection:
            if db.has_original(connection, digest, user_id=user_id):
                raise HTTPException(status_code=409, detail="This file has already been uploaded.")

        with _heavy_work_slot(request):
            with observe(state.settings, "document.parse", {"byte_count": len(data)}):
                media_type, pages = read_document(filename, data)
            text = "\n\n".join(f"[{page.label}]\n{page.text}" for page in pages)
            with observe(state.settings, "document.extract", {"page_count": len(pages)}):
                draft = state.provider.extract(text)
            inferred = infer_category(
                draft.counterparty, draft.description, draft.direction, draft.category
            )
            if inferred and inferred != draft.category:
                draft = draft.model_copy(update={"category": inferred})
            if not draft.is_recurring:
                detected = subscriptions.detect_recurring_from_text(
                    text, anchor_date=draft.paid_on or draft.issued_on
                )
                if detected["is_recurring"]:
                    draft = draft.model_copy(update=detected)

        source = next(
            (
                page
                for page in pages
                if draft.evidence and contains_excerpt(page, draft.evidence)
            ),
            None,
        )
        if source is None:
            source = pages[0]
            draft = draft.model_copy(update={"evidence": None})

        document_id = uuid4()
        deleted_rejected: list[UUID] = []
        with state.pool.connection() as connection:
            db.lock(connection, f"document:{user_id}:{digest}")
            if db.has_original(connection, digest, user_id=user_id):
                raise HTTPException(status_code=409, detail="This file has already been uploaded.")
            deleted_rejected = db.delete_rejected_originals(connection, digest, user_id=user_id)

            document = db.insert_document(
                connection,
                document_id,
                filename,
                media_type,
                digest,
                draft,
                source,
                user_id=user_id,
            )
            with observe(state.settings, "document.index", {"page_count": len(pages)}):
                index_document_compat(connection, document_id, pages, state.embedder)
            _put_original(state.originals, digest, data, media_type, user_id)
            state.approval.start(document_id, draft)
        reset_thread = getattr(getattr(state, "approval", None), "reset", None)
        if callable(reset_thread):
            for old_id in deleted_rejected:
                reset_thread(old_id)
        return document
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


@router.get("/api/documents/{document_id}/file")
def original_file(request: Request, document_id: UUID, download: bool = False) -> Response:
    state = get_state(request)
    user_id = require_user_id(request)
    with state.pool.connection() as connection:
        row = db.find_document(connection, document_id, user_id=user_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        data = _get_original(state.originals, row["sha256"], user_id)
    except (BotoCoreError, ClientError) as exc:
        if (
            row.get("media_type") == "text/plain"
            and row.get("source_text")
            and row.get("source_label") in ("Recurring subscription", "Manual entry")
        ):
            data = str(row["source_text"]).encode("utf-8")
        else:
            raise HTTPException(
                status_code=503, detail="The original file could not be opened."
            ) from exc
    inline_types = ("application/pdf", "image/png", "image/jpeg", "text/plain")
    disposition = (
        "inline"
        if not download and row["media_type"].startswith(inline_types)
        else "attachment"
    )
    return Response(
        content=data,
        media_type=row["media_type"],
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(row['filename'], safe='')}",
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
def review(request: Request, document_id: UUID, payload: ReviewRequest) -> Document:
    state = get_state(request)
    user_id = require_user_id(request)
    try:
        draft = payload.draft.confirmed(state.settings.currency) if payload.draft else None
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    purge_digest: str | None = None
    purge_legacy = False
    with state.pool.connection() as connection:
        row = db.find_document(connection, document_id, for_update=True, user_id=user_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Document not found.")
        document = db.document_from_row(row)
        if document.status != "pending":
            if (document.status == "approved" and draft == document.draft) or (
                document.status == "rejected" and payload.decision == "reject"
            ):
                return document
            raise HTTPException(status_code=409, detail="This document has already been reviewed.")
        if (
            draft
            and draft.evidence
            and (not document.source or not contains_excerpt(document.source, draft.evidence))
        ):
            raise HTTPException(
                status_code=422, detail="The evidence must appear in the source text."
            )

        try:
            reviewed = db.apply_review(
                connection, document_id, payload.decision, draft, user_id=user_id
            )
            ensure_pending = getattr(state.approval, "ensure_pending", None)
            if callable(ensure_pending):
                ensure_pending(document_id, document.draft or draft or DraftValues())
            state.approval.resume(document_id, payload.decision, draft)
        except (db.InvoiceConflict, ApprovalConflict) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if payload.decision == "reject" and row.get("sha256"):
            digest_str = str(row["sha256"])
            if not db.has_original(connection, digest_str, user_id=user_id):
                purge_digest = digest_str
                purge_legacy = not db.has_any_document_digest(connection, digest_str)

    if purge_digest is not None:
        _delete_original(state.originals, purge_digest, user_id, delete_legacy=purge_legacy)
    return reviewed
